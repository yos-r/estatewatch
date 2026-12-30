"""Small, process-local pool for the controlled Compose network exercise."""
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic

from estatewatch.reliability import FetchError


@dataclass
class Proxy:
    identifier: str
    host: str
    port: int
    credential_ref: str
    protocol: str = "http"
    enabled: bool = True
    health: str = "unknown"
    consecutive_failures: int = 0
    last_success: datetime | None = None
    last_failure: datetime | None = None
    cooldown_until: float = 0

    @property
    def endpoint(self):
        return f"{self.protocol}://{self.host}:{self.port}"


class ProxyPool:
    def __init__(self, proxies, *, failures=1, cooldown=2, sticky_seconds=20, clock=monotonic):
        self.proxies = {proxy.identifier: proxy for proxy in proxies}
        self.failure_threshold = failures
        self.cooldown = cooldown
        self.sticky_seconds = sticky_seconds
        self.clock = clock
        self.cursor = 0
        self.sticky = {}

    def select(self, *, explicit=None, session=None, strategy="round_robin", exclude=()):
        if strategy not in {"round_robin", "healthy"}:
            raise ValueError("unknown_proxy_selection")
        now = self.clock()
        eligible = {
            proxy.identifier: proxy for proxy in self.proxies.values()
            if proxy.enabled and proxy.health == "healthy" and proxy.identifier not in exclude
        }
        self.sticky = {key: item for key, item in self.sticky.items() if item[1] > now}
        assigned = self.sticky.get(session)
        if explicit is not None:
            selected = eligible.get(explicit)
        elif assigned and assigned[0] in eligible:
            return eligible[assigned[0]]
        elif eligible and strategy == "round_robin":
            ordered = list(self.proxies)
            selected = None
            for offset in range(len(ordered)):
                index = (self.cursor + offset) % len(ordered)
                if ordered[index] in eligible:
                    selected = eligible[ordered[index]]
                    self.cursor = (index + 1) % len(ordered)
                    break
        else:
            selected = next(iter(eligible.values()), None)
        if selected is None:
            raise FetchError("no_healthy_proxy")
        if session is not None:
            if len(self.sticky) >= 128 and session not in self.sticky:
                del self.sticky[next(iter(self.sticky))]
            self.sticky[session] = (selected.identifier, now + self.sticky_seconds)
        return selected

    def _success(self, proxy):
        proxy.health = "healthy"
        proxy.last_success = datetime.now(UTC)
        proxy.consecutive_failures = 0
        proxy.cooldown_until = 0

    def _failure(self, proxy, category):
        proxy.last_failure = datetime.now(UTC)
        proxy.consecutive_failures += 1
        if category == "proxy_authentication_failure":
            proxy.health = "authentication_failed"
        elif proxy.consecutive_failures >= self.failure_threshold:
            proxy.health = "cooldown"
        if proxy.health != "healthy":
            proxy.cooldown_until = self.clock() + self.cooldown

    def probe(self, proxy, check):
        if not proxy.enabled or self.clock() < proxy.cooldown_until:
            return False
        try:
            check(proxy)
        except FetchError as failure:
            # The controlled probe can detect stalls. Ordinary origin request timeouts
            # cannot determine which hop stalled and do not affect the pool.
            if failure.category in {"proxy_connection_failure", "proxy_authentication_failure",
                                    "read_timeout", "connect_timeout"}:
                self._failure(proxy, failure.category)
            return False
        self._success(proxy)
        return True

    def request(self, operation, *, session=None, explicit=None):
        """At most one failover on confirmed route failure for a permitted replayable lab operation."""
        selected = self.select(explicit=explicit, session=session)
        try:
            result = operation(selected)
        except FetchError as failure:
            if failure.category not in {"proxy_connection_failure", "proxy_authentication_failure"}:
                raise
            self._failure(selected, failure.category)
            if failure.category == "proxy_authentication_failure":
                raise
            try:
                fallback = self.select(session=session, exclude=(selected.identifier,))
            except FetchError:
                raise failure from None
            try:
                result = operation(fallback)
            except FetchError as fallback_failure:
                if fallback_failure.category in {"proxy_connection_failure", "proxy_authentication_failure"}:
                    self._failure(fallback, fallback_failure.category)
                raise
            self._success(fallback)
            return result
        self._success(selected)
        return result
