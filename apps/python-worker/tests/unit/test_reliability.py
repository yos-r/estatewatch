from datetime import UTC, datetime

import pytest

from estatewatch.config import RetryPolicy
from estatewatch.contracts import ContractError, ListingContract
from estatewatch.proxy_pool import Proxy, ProxyPool
from estatewatch.quality import Quality
from estatewatch.reliability import FetchError, RequestPolicy, retry_after_seconds


class Time:
    now = 0.0

    def __init__(self):
        self.pauses = []

    def clock(self):
        return self.now

    def wait(self, delay):
        self.pauses.append(delay)
        self.now += delay


@pytest.mark.parametrize(("rng", "delays"), [(0, [0.5, 1.0, 1.4]), (1, [0.75, 1.25, 1.4])])
def test_backoff_with_jitter_and_cap(rng, delays):
    time = Time()
    retry = RetryPolicy(max_attempts=4, max_wait_seconds=1.4, jitter_seconds=0.25)
    policy = RequestPolicy(retry, 0, clock=time.clock, wait=time.wait, rng=lambda: rng)
    failure = FetchError("transient_server", 500)
    with pytest.raises(FetchError) as raised:
        policy.run("http://lab", lambda remaining: (None, failure, 500, None))
    assert raised.value is failure
    assert time.pauses == pytest.approx(delays)
    assert policy.metrics()["requests"] == 4
    assert policy.metrics()["retries"] == 3


@pytest.mark.parametrize(("header", "expected"), [
    ("2", 2), ("Thu, 01 Jan 2026 00:00:02 GMT", 2), ("nonsense", None), ("", None),
])
def test_retry_after(header, expected):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert retry_after_seconds(header, now) == expected


def test_retry_after_beyond_job_deadline_is_not_ignored():
    time = Time()
    retry = RetryPolicy(max_attempts=3, max_wait_seconds=30, max_elapsed_seconds=4)
    policy = RequestPolicy(retry, 0, clock=time.clock, wait=time.wait)
    failure = FetchError("rate_limit", 429)
    with pytest.raises(FetchError, match="rate_limit"):
        policy.run("http://lab", lambda remaining: (None, failure, 429, "10"))
    assert time.pauses == []
    assert policy.metrics()["requests"] == 1
    assert policy.metrics()["retries"] == 0


def test_pacing_is_per_host_and_success_does_not_reset_deadline():
    time = Time()
    retry = RetryPolicy(max_attempts=1, max_wait_seconds=3, max_elapsed_seconds=3)
    policy = RequestPolicy(retry, 2, clock=time.clock, wait=time.wait)
    def operation(remaining):
        return remaining, None, 200, None

    assert policy.run("http://first.lab/a", operation) == 3
    assert policy.run("http://second.lab/a", operation) == 3
    assert policy.run("http://first.lab/b", operation) == 1
    with pytest.raises(FetchError, match="job_deadline"):
        policy.run("http://first.lab/c", operation)
    assert time.pauses == [2]


def test_pool_selection_affinity_cooldown_and_recovery():
    time = Time()
    a, b, c = (Proxy(name, name, 3128, "lab") for name in ("a", "b", "c"))
    pool = ProxyPool([a, b, c], cooldown=5, sticky_seconds=10, clock=time.clock)
    for proxy in (a, b, c):
        assert pool.probe(proxy, lambda _: None)
    assert pool.select(strategy="healthy") is a
    assert pool.select(session="batch") is a
    assert pool.select() is b
    assert pool.select(session="batch") is a

    def request(proxy):
        if proxy is a:
            raise FetchError("proxy_connection_failure")
        return proxy.identifier

    assert pool.request(request, session="batch") == "c"
    assert a.health == "cooldown"
    assert a.consecutive_failures == 1
    assert a.last_failure and a.last_success
    assert not pool.probe(a, lambda _: pytest.fail("cooldown must suppress probe"))
    time.wait(5)
    assert pool.probe(a, lambda _: None)
    assert pool.select(explicit="a") is a
    assert a.consecutive_failures == 0
    time.wait(10)
    assert pool.select(session="batch", strategy="healthy") is a


@pytest.mark.parametrize("category", ["access_denied", "rate_limit", "transient_server", "proxy_authentication_failure"])
def test_pool_does_not_fail_over_on_denial_or_origin_errors(category):
    a, b = (Proxy(name, name, 3128, "lab") for name in ("a", "b"))
    pool = ProxyPool([a, b])
    for proxy in (a, b):
        pool.probe(proxy, lambda _: None)
    attempted = []

    def request(proxy):
        attempted.append(proxy.identifier)
        raise FetchError(category)

    with pytest.raises(FetchError, match=category):
        pool.request(request, explicit="a")
    assert attempted == ["a"]
    assert a.health == ("authentication_failed" if category == "proxy_authentication_failure" else "healthy")


@pytest.mark.parametrize(("section", "field", "value"), [
    ("source", "url", "https://user:pass@fixture.test/"),
    ("source", "external_id", "   "),
    ("pricing", "amount", "-1.000"),
    ("pricing", "currency", "USD"),
    ("dimensions", "total_area_m2", -1),
    ("dimensions", "total_area_m2", "100"),
])
def test_contract_rejects_invalid_semantics(section, field, value):
    contract = ListingContract()
    record = contract.blank()
    record["title"] = "Fictional"
    record["source"].update(code="test", url="https://fixture.test/")
    contract.validate(record)
    record[section][field] = value
    with pytest.raises(ContractError):
        contract.validate(record)


def test_quality_counts_unknowns_and_reports_low_count_and_duplicates():
    quality = Quality(min_listings=2, max_missing_price_rate=0.5, max_duplicate_rate=0.4)
    quality.observe(ListingContract().blank())
    metrics = quality.metrics({"discovered": 2, "validated": 1, "duplicates": 1})
    assert metrics["quality_warnings"] == ["low_listing_count", "high_missing_price_rate", "high_duplicate_rate"]
    assert metrics["missing_fields"]["price"] == 1
    assert quality.metrics({"discovered": 0, "validated": 0, "duplicates": 0}, had_inventory=True)[
        "quality_warnings"][0] == "unexpected_empty"
