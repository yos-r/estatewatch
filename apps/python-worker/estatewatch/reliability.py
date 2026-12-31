"""Run-scoped policy shared by the Requests and HTTPX transports."""
import errno
import logging
import os
import re
import socket
import ssl
from collections import Counter
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from random import random
from time import monotonic, sleep
from urllib.parse import quote, urlsplit, urlunsplit

BLOCKED = {"authentication_failure", "access_denied"}
HALT = BLOCKED | {"rate_limit", "proxy_authentication_failure", "job_deadline"}
TRANSIENT = {
    "connection_refused", "connection_failure", "connect_timeout", "read_timeout",
    "timeout", "transient_server", "rate_limit", "proxy_connection_failure", "request_timeout",
}
STATUS = {
    400: "bad_request", 404: "not_found", 401: "authentication_failure", 403: "access_denied", 407: "proxy_authentication_failure",
    408: "request_timeout", 451: "access_denied", 429: "rate_limit",
    **dict.fromkeys((500, 502, 503, 504), "transient_server"),
}


class FetchError(RuntimeError):
    def __init__(self, category: str, status: int | None = None) -> None:
        super().__init__(category)
        self.category = category
        self.status = status


def status_failure(status: int) -> FetchError:
    fallback = "redirect" if 300 <= status < 400 else "http_error"
    return FetchError(STATUS.get(status, fallback), status)


def retry_after_seconds(header: str, now=None) -> float | None:
    header = header.strip()
    if header.isascii() and header.isdecimal():
        # Oversized valid delays must exceed the budget, including on Python's digit limit.
        return min(int(header.lstrip("0")[:10] or "0"), 1_000_000_000)
    try:
        deadline = parsedate_to_datetime(header)
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        return max(0, (deadline - (now or datetime.now(UTC))).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def exception_chain(error):
    pending = [error]
    visited = set()
    while pending:
        detail = pending.pop()
        if id(detail) in visited:
            continue
        visited.add(id(detail))
        yield detail
        pending.extend(item for item in (
            detail.__cause__, detail.__context__, getattr(detail, "reason", None), *detail.args,
        ) if isinstance(item, BaseException))


def network_category(error, *, proxied=False):
    for detail in exception_chain(error):
        if isinstance(detail, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(detail):
            return "tls_failure"
        if isinstance(detail, socket.gaierror):
            return "proxy_connection_failure" if proxied else "dns_failure"
        if isinstance(detail, ConnectionRefusedError) or getattr(detail, "errno", None) == errno.ECONNREFUSED:
            return "proxy_connection_failure" if proxied else "connection_refused"
    return "connection_failure"


def proxy_failure(error):
    for detail in exception_chain(error):
        status = re.search(r"(?:tunnel connection failed:\s*|^)([45][0-9]{2})\b", str(detail), re.I)
        if status:
            return status_failure(int(status[1]))
    return FetchError("proxy_connection_failure")


def proxy_environment():
    endpoint = os.getenv("ESTATEWATCH_PROXY_URL", "")
    if not endpoint:
        return None, None
    return proxy_config(endpoint, os.getenv("ESTATEWATCH_PROXY_ID") or "configured")


def proxy_config(endpoint: str, identifier: str) -> tuple[str, str]:
    user = os.getenv("ESTATEWATCH_PROXY_USER", "")
    password = os.getenv("ESTATEWATCH_PROXY_PASSWORD", "")
    try:
        parts = urlsplit(endpoint)
        if (parts.scheme != "http" or not parts.hostname or not parts.port or parts.username is not None
                or parts.path not in ("", "/") or parts.query or parts.fragment
                or bool(user) != bool(password) or re.search(r"\s", endpoint)):
            raise ValueError
    except ValueError:
        raise ValueError("invalid_proxy_configuration") from None
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", identifier):
        raise ValueError("invalid_proxy_id")
    authority = parts.netloc
    if user:
        authority = f"{quote(user, safe='')}:{quote(password, safe='')}@{authority}"
    return urlunsplit(("http", authority, "", "", "")), identifier


def safe_url(url: str) -> str:
    parts = urlsplit(url)
    if not parts.hostname:
        return parts.path if parts.path.startswith("/") else ""
    # Keep the origin only. Path segments can contain capability tokens too.
    return f"{parts.scheme}://{parts.netloc.rsplit('@', 1)[-1]}"


class RequestPolicy:
    def __init__(self, retry, delay, *, clock=monotonic, wait=sleep, rng=random, wall=None, proxy_id=None):
        self.retry = retry
        self.delay = delay
        self.clock, self.wait, self.rng = clock, wait, rng
        self.wall = wall or (lambda: datetime.now(UTC))
        self.deadline = clock() + retry.max_elapsed_seconds
        self.next_request = {}
        self.counts = Counter()
        self.statuses = Counter()
        self.error_categories = Counter()
        self.context = {}
        self.logger = None
        self.on_retry_after = None
        self.proxy_id = proxy_id

    def observe(self, context, logger, on_retry_after=None):
        self.context, self.logger = context, logger
        self.on_retry_after = on_retry_after

    def metrics(self):
        keys = ("requests", "retries", "successful_requests", "failed_requests", "decoded_bytes",
                "request_ms", "max_request_ms", "timeouts", "proxy_failures", "proxy_authentication_failures", "retry_after_seconds")
        return {**{key: self.counts[key] for key in keys}, "statuses": dict(self.statuses),
                "error_categories": dict(self.error_categories)}

    def received(self, status, size):
        self.statuses[status] += 1
        self.counts["decoded_bytes"] += size

    def run(self, url, operation, *, replayable=True, method="GET"):
        host = urlsplit(url).hostname or ""
        earliest = self.next_request.get(host, 0)
        previous = None
        for attempt in range(1, (self.retry.max_attempts if replayable else 1) + 1):
            if max(earliest, self.clock()) >= self.deadline:
                raise previous or FetchError("job_deadline")
            pause = earliest - self.clock()
            if pause > 0:
                self.wait(pause)
            started = self.clock()
            if started >= self.deadline:
                raise previous or FetchError("job_deadline")
            self.counts["requests"] += 1
            self.counts["retries"] += attempt > 1
            result, failure, status, header = operation(self.deadline - started)
            finished = self.clock()
            duration = round((finished - started) * 1000)
            self.counts["request_ms"] += duration
            self.counts["max_request_ms"] = max(self.counts["max_request_ms"], duration)
            self.counts["successful_requests" if failure is None else "failed_requests"] += 1
            if failure:
                self.error_categories[failure.category] += 1
                self.counts["timeouts"] += "timeout" in failure.category
                self.counts["proxy_failures"] += failure.category == "proxy_connection_failure"
                self.counts["proxy_authentication_failures"] += failure.category == "proxy_authentication_failure"
            retry_after = retry_after_seconds(header, self.wall()) if header else None
            if failure and failure.category == "rate_limit" and retry_after is None:
                retry_after = 1.0
            if retry_after and failure and failure.category in TRANSIENT and self.on_retry_after:
                self.on_retry_after(retry_after)
            self.counts["retry_after_seconds"] = max(self.counts["retry_after_seconds"], retry_after or 0)
            earliest = finished + max(self.delay, retry_after or 0)
            self.next_request[host] = earliest
            if failure is None:
                event = "http_success"
            else:
                event = "http_failure"
            if self.logger:
                self.logger.log(logging.DEBUG if failure is None else logging.WARNING, event, extra={"event_context": {
                    **self.context, "operation": method, "url": safe_url(url), "status": status,
                    "attempt": attempt, "proxy_id": self.proxy_id, "category": failure.category if failure else None,
                    "duration_ms": duration, "retry_after_seconds": retry_after,
                }})
            if failure is None:
                if finished >= self.deadline:
                    raise FetchError("job_deadline")
                return result
            if not replayable or attempt >= self.retry.max_attempts or failure.category not in TRANSIENT:
                raise failure
            if retry_after is not None and retry_after > self.retry.max_wait_seconds:
                raise failure
            backoff = min(self.retry.max_wait_seconds,
                          self.retry.initial_delay_seconds * self.retry.backoff_multiplier ** (attempt - 1)
                          + self.rng() * self.retry.jitter_seconds)
            earliest = max(earliest, finished + backoff)
            previous = failure
        raise AssertionError("empty retry policy")
