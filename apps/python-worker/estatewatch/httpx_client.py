from collections import Counter
from decimal import Decimal
from time import monotonic, sleep

import httpx

from estatewatch.config import RetryPolicy
from estatewatch.http import FetchError, retry_after_seconds

_STATUS_CATEGORIES = {
    400: "bad_request", 401: "authentication_failure", 403: "access_denied",
    404: "not_found", 429: "rate_limit", 451: "access_denied",
    500: "transient_server", 502: "transient_server",
    503: "transient_server", 504: "transient_server",
}


class JsonResponseError(ValueError):
    def __init__(self, category: str, status: int) -> None:
        super().__init__(category)
        self.status = status


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid_json_constant:{value}")


def decode_json(response: httpx.Response) -> object:
    content_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
    if content_type != "application/json" and not content_type.endswith("+json"):
        raise JsonResponseError("unexpected_json_content_type", response.status_code)
    if not response.content.strip():
        raise JsonResponseError("empty_json_body", response.status_code)
    try:
        return response.json(parse_float=Decimal, parse_constant=_reject_constant)
    except ValueError as failure:
        raise JsonResponseError("invalid_json_body", response.status_code) from failure


class HttpxClient:
    def __init__(self, client: httpx.Client, *, delay: float, retry: RetryPolicy) -> None:
        self.client = client
        self.delay = delay
        self.retry = retry
        self.next_request = 0.0
        self.statuses: Counter[int] = Counter()
        self.requests = self.retries = self.decoded_bytes = self.request_ms = 0

    def metrics(self) -> dict:
        return {
            "requests": self.requests, "retries": self.retries, "statuses": dict(self.statuses),
            "decoded_bytes": self.decoded_bytes, "request_ms": self.request_ms,
        }

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        # POST can be safe at the application level, but an ambiguous failure is never replayed here.
        attempts = self.retry.max_attempts if method == "GET" else 1
        for attempt in range(attempts):
            sleep(max(0, self.next_request - monotonic()))
            started = monotonic()
            self.requests += 1
            retry_after = 0
            try:
                response = self.client.request(method, url, follow_redirects=False, **kwargs)
                self.statuses[response.status_code] += 1
                self.decoded_bytes += len(response.content)
                response.raise_for_status()
                return response
            except httpx.HTTPStatusError as error:
                status = error.response.status_code
                category = _STATUS_CATEGORIES.get(status, "redirect" if 300 <= status < 400 else "http_error")
                failure = FetchError(category, status)
                retry_after = retry_after_seconds(error.response.headers.get("Retry-After", ""))
            except httpx.TimeoutException as error:
                categories = {
                    httpx.ConnectTimeout: "connect_timeout", httpx.ReadTimeout: "read_timeout",
                    httpx.WriteTimeout: "write_timeout", httpx.PoolTimeout: "pool_timeout",
                }
                failure = FetchError(categories.get(type(error), "timeout"))
            except httpx.NetworkError:
                failure = FetchError("connection_failure")
            except httpx.RequestError:
                failure = FetchError("invalid_response")
            finally:
                finished = monotonic()
                self.request_ms += round((finished - started) * 1000)
                self.next_request = max(finished + self.delay, finished + retry_after)

            if (
                attempt + 1 == attempts or retry_after > self.retry.max_wait_seconds
                or failure.category not in {"connect_timeout", "read_timeout", "connection_failure", "transient_server"}
            ):
                raise failure
            self.retries += 1
        raise AssertionError("retry policy requires at least one attempt")
