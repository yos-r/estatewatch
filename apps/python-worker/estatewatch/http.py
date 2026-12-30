import requests
from urllib3.exceptions import ReadTimeoutError

from estatewatch.config import RetryPolicy
from estatewatch.reliability import (
    BLOCKED as BLOCKED,
    FetchError as FetchError,
    RequestPolicy,
    network_category,
    proxy_failure,
    retry_after_seconds as retry_after_seconds,
    status_failure,
)


class HttpClient:
    def __init__(
        self, session: requests.Session, user_agent: str, *, timeout: tuple[float, float],
        delay: float, retry: RetryPolicy, proxy=None, proxy_id=None, ca_bundle=None, **timing,
    ) -> None:
        self.session = session
        self.session.trust_env = False
        self.session.proxies = {"http": proxy, "https": proxy} if proxy else {}
        self.session.verify = ca_bundle or True
        self.session.headers.update({"User-Agent": user_agent, "Accept": "text/html"})
        self.timeout = timeout
        self.proxy = proxy
        self.policy = RequestPolicy(retry, delay, proxy_id=proxy_id, **timing)

    def metrics(self) -> dict:
        return self.policy.metrics()

    def _attempt(self, url, headers, remaining):
        try:
            timeout = tuple(min(value, remaining) for value in self.timeout)
            with self.session.get(url, headers=headers, timeout=timeout, allow_redirects=False) as response:
                status = response.status_code
                self.policy.received(status, len(response.content))
                content_type = response.headers.get("Content-Type", "")
                if status != 200:
                    return None, status_failure(status), status, response.headers.get("Retry-After")
                if content_type.partition(";")[0].strip().lower() != "text/html":
                    return None, FetchError("unexpected_content_type", status), status, None
                if not response.content.strip():
                    return None, FetchError("invalid_response", status), status, None
                # Without an HTTP charset the parser can sniff the encoding.
                body = response.text if "charset=" in content_type.lower() else response.content
                return body, None, status, None
        except requests.exceptions.ProxyError as error:
            failure = proxy_failure(error)
        except requests.exceptions.SSLError:
            failure = FetchError("tls_failure")
        except requests.ConnectTimeout:
            failure = FetchError("proxy_connection_failure" if self.proxy else "connect_timeout")
        except requests.Timeout:
            failure = FetchError("read_timeout")
        except requests.ConnectionError as error:
            wrapped = error.args and isinstance(error.args[0], ReadTimeoutError)
            failure = FetchError("read_timeout" if wrapped else network_category(error, proxied=bool(self.proxy)))
        except requests.RequestException:
            failure = FetchError("invalid_response")
        if failure.status:
            self.policy.received(failure.status, 0)
        return None, failure, failure.status, None

    def html(self, url: str, *, headers: dict[str, str] | None = None) -> str | bytes:
        return self.policy.run(url, lambda remaining: self._attempt(url, headers, remaining))
