from collections import Counter
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic, sleep

import requests
from urllib3.exceptions import ReadTimeoutError

from estatewatch.config import RetryPolicy

BLOCKED = {"authentication_failure", "access_denied", "rate_limit"}
_TRANSIENT = {"timeout", "connection_failure", "transient_server"}
_CATEGORIES = {
    401: "authentication_failure", 403: "access_denied", 451: "access_denied",
    429: "rate_limit", 500: "transient_server", 502: "transient_server",
    503: "transient_server", 504: "transient_server",
}


class FetchError(RuntimeError):
    def __init__(self, category: str, status: int | None = None) -> None:
        super().__init__(category)
        self.category = category
        self.status = status


def retry_after_seconds(header: str) -> float:
    if header.isascii() and header.isdecimal():
        return min(int(header[:10]), 1_000_000_000)
    try:
        deadline = parsedate_to_datetime(header)
        return max(0, (deadline - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 0


class HttpClient:
    def __init__(
        self, session: requests.Session, user_agent: str, *, timeout: tuple[float, float],
        delay: float, retry: RetryPolicy,
    ) -> None:
        self.session = session
        self.session.headers.update({"User-Agent": user_agent, "Accept": "text/html"})
        self.timeout = timeout
        self.delay = delay
        self.retry = retry
        self.next_request = 0.0
        self.requests = 0
        self.retries = 0
        self.statuses: Counter[int] = Counter()
        self.decoded_bytes = 0
        self.request_ms = 0

    def metrics(self) -> dict:
        return {
            "requests": self.requests, "retries": self.retries, "statuses": dict(self.statuses),
            "decoded_bytes": self.decoded_bytes, "request_ms": self.request_ms,
        }

    def _attempt(self, url: str, headers: dict[str, str] | None) -> tuple[FetchError, float] | str | bytes:
        sleep(max(0, self.next_request - monotonic()))
        started = monotonic()
        self.requests += 1
        try:
            with self.session.get(url, headers=headers, timeout=self.timeout, allow_redirects=False) as response:
                status = response.status_code
                self.statuses[status] += 1
                self.decoded_bytes += len(response.content)
                response_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                if status == 200 and response_type == "text/html" and response.content.strip():
                    # Explicit HTTP charset wins. Otherwise lxml/Beautiful Soup can sniff the document.
                    if "charset=" in response.headers.get("Content-Type", "").lower():
                        return response.text
                    return response.content
                category = _CATEGORIES.get(status, "redirect" if 300 <= status < 400 else "invalid_response")
                return FetchError(category, status), retry_after_seconds(response.headers.get("Retry-After", ""))
        except requests.exceptions.SSLError:
            return FetchError("tls_failure"), 0
        except requests.Timeout:
            return FetchError("timeout"), 0
        except requests.ConnectionError as error:
            # Requests wraps a socket timeout during response-body consumption.
            timed_out = bool(error.args and isinstance(error.args[0], ReadTimeoutError))
            return FetchError("timeout" if timed_out else "connection_failure"), 0
        except requests.RequestException:
            return FetchError("invalid_response"), 0
        finally:
            finished = monotonic()
            self.request_ms += round((finished - started) * 1000)
            self.next_request = finished + self.delay

    def html(self, url: str, *, headers: dict[str, str] | None = None) -> str | bytes:
        for attempt in range(1, self.retry.max_attempts + 1):
            result = self._attempt(url, headers)
            if isinstance(result, (str, bytes)):
                return result
            failure, retry_after = result
            if (
                attempt == self.retry.max_attempts or failure.category not in _TRANSIENT
                or retry_after > self.retry.max_wait_seconds
            ):
                raise failure
            self.retries += 1
            backoff = min(self.retry.max_wait_seconds, 0.5 * 2 ** (attempt - 1))
            self.next_request = max(self.next_request, monotonic() + max(retry_after, backoff))
        raise AssertionError("retry policy requires at least one attempt")
