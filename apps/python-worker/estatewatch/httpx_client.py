from decimal import Decimal

import httpx

from estatewatch.config import RetryPolicy
from estatewatch.reliability import FetchError, RequestPolicy, network_category, proxy_failure, status_failure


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
    def __init__(self, client: httpx.Client, *, delay: float, retry: RetryPolicy,
                 proxy_id=None, **timing) -> None:
        self.client = client
        self.proxy_id = proxy_id
        self.policy = RequestPolicy(retry, delay, proxy_id=proxy_id, **timing)

    def metrics(self) -> dict:
        return self.policy.metrics()

    def _attempt(self, method, url, remaining, kwargs):
        limits = kwargs.get("timeout", self.client.timeout)
        limits = limits if isinstance(limits, httpx.Timeout) else httpx.Timeout(limits)
        timeout = httpx.Timeout(**{
            name: min(value, remaining) if value is not None else remaining
            for name, value in limits.as_dict().items()
        })
        try:
            response = self.client.request(method, url, **{**kwargs, "follow_redirects": False, "timeout": timeout})
            status = response.status_code
            self.policy.received(status, len(response.content))
            if response.is_success:
                return response, None, status, None
            return None, status_failure(status), status, response.headers.get("Retry-After")
        except httpx.ProxyError as error:
            failure = proxy_failure(error)
        except httpx.TimeoutException as error:
            categories = {
                httpx.ConnectTimeout: "proxy_connection_failure" if self.proxy_id else "connect_timeout",
                httpx.ReadTimeout: "read_timeout", httpx.WriteTimeout: "write_timeout", httpx.PoolTimeout: "pool_timeout",
            }
            failure = FetchError(categories.get(type(error), "timeout"))
        except httpx.NetworkError as error:
            failure = FetchError(network_category(error, proxied=bool(self.proxy_id) and isinstance(error, httpx.ConnectError)))
        except httpx.RemoteProtocolError:
            failure = FetchError("connection_failure")
        except httpx.RequestError:
            failure = FetchError("invalid_response")
        if failure.status:
            self.policy.received(failure.status, 0)
        return None, failure, failure.status, None

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        method = method.upper()
        absolute = str(self.client.base_url.join(url))
        return self.policy.run(absolute, lambda remaining: self._attempt(method, url, remaining, kwargs),
                               replayable=method in {"GET", "HEAD"}, method=method)
