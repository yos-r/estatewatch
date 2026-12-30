import json
import logging
import os
import ssl
from decimal import Decimal
from random import randrange
from time import monotonic
from urllib.parse import quote
from uuid import uuid4

import httpx
import pytest
import requests

from estatewatch.cli import collect
from estatewatch.config import RetryPolicy, load_source
from estatewatch.http import HttpClient
from estatewatch.httpx_client import HttpxClient, JsonResponseError, decode_json
from estatewatch.logging import JsonFormatter
from estatewatch.persistence import Repository, connect
from estatewatch.proxy_pool import Proxy, ProxyPool
from estatewatch.reliability import FetchError, proxy_environment

ORIGIN = "http://playground:8000"
TLS = "https://tls-origin:8443"
CA = "/lab/ca.pem"
TOXI = "http://toxiproxy:8474"
FAULT = "http://toxiproxy:8666"
LAB_RETRY = RetryPolicy(max_attempts=3, max_wait_seconds=2, initial_delay_seconds=0.025, jitter_seconds=0)


def requires(key):
    return pytest.mark.skipif(os.getenv(key) != "1", reason="requires the controlled Compose lab")


def credentials(password=None):
    return f"{quote(os.environ['ESTATEWATCH_PROXY_USER'], safe='')}:{quote(password or os.environ['ESTATEWATCH_PROXY_PASSWORD'], safe='')}"


def requests_client(session, *, proxy=None, proxy_id=None, seconds=2, retry=LAB_RETRY, trust=None):
    return HttpClient(session, "EstateWatchLab/1", timeout=(seconds, seconds),
                      delay=0, retry=retry, proxy=proxy, proxy_id=proxy_id, ca_bundle=trust)


@pytest.mark.http_lab
@requires("ESTATEWATCH_TEST_HTTP_LAB")
def test_direct_retries_rate_denial_and_malformed_content():
    key = uuid4().hex
    with requests.Session() as session:
        http = requests_client(session)
        http.html(f"{ORIGIN}/reliability/reset?case={key}")
        assert "Fictional success" in http.html(f"{ORIGIN}/reliability/transient?case={key}")
        assert http.metrics()["statuses"] == {200: 2, 500: 2}
        assert http.metrics()["retries"] == 2
        print("Python A", json.dumps(http.metrics()))
    with httpx.Client(trust_env=False, timeout=2) as client:
        http = HttpxClient(client, delay=0, retry=LAB_RETRY)
        start = monotonic()
        assert http.request("GET", f"{ORIGIN}/reliability/rate?case={key}").status_code == 200
        elapsed = monotonic() - start
        assert elapsed >= 1
        assert http.metrics()["retries"] == 1
        with pytest.raises(FetchError, match="access_denied"):
            http.request("GET", f"{ORIGIN}/reliability/403")
        assert http.metrics()["requests"] == 3
        print("Python B/J", json.dumps({**http.metrics(), "elapsed_ms": round(elapsed * 1000)}))
        for route, error in [("invalid-json", "invalid_json_body"), ("html-instead", "unexpected_json_content_type")]:
            with pytest.raises(JsonResponseError, match=error):
                decode_json(http.request("GET", f"{ORIGIN}/reliability/{route}"))


@pytest.mark.http_lab
@requires("ESTATEWATCH_TEST_HTTP_LAB")
def test_collection_change_partial_broken_empty_and_denial(caplog):
    namespace = f"8{randrange(10**11):011d}"
    identity = namespace + "1"
    root = f"{ORIGIN}/reliability/collection/{namespace}"
    source = load_source("immoland")
    caplog.set_level(logging.INFO)
    logger = logging.getLogger(__name__)
    run_ids = []
    with connect() as database, database.cursor() as cursor:
        repository = Repository(database)
        try:
            def run(scenario):
                entry = f"{root}/{scenario}" if scenario != "denied" else f"{ORIGIN}/reliability/403"
                spec = source.model_copy(update={"base_url": ORIGIN, "entry_point": entry})
                with requests.Session() as session:
                    collect(spec, repository, requests_client(session), logger, 1, 3)
                result = [entry.event_context for entry in caplog.records if entry.message == "collection_finished"][-1]
                run_ids.append(result["run_id"])
                print(scenario, json.dumps({name: result[name] for name in (
                    "status", "failure_category", "requests", "retries", "discovered", "inserted", "updated",
                    "unchanged", "rejected", "duplicates", "snapshots", "quality_warnings",
                )}))
                return result

            inserted = run("transient")
            assert inserted["inserted"] == inserted["snapshots"] == 1
            assert inserted["statuses"] == {500: 2, 200: 2}
            assert inserted["retries"] == 2
            duplicate = run("duplicate")
            assert duplicate["unchanged"] == duplicate["duplicates"] == 1
            assert duplicate["snapshots"] == 0
            changed = run("changed")
            assert changed["updated"] == changed["snapshots"] == 1
            cursor.execute("SELECT id, amount, content_hash, record FROM listings WHERE source_code = %s AND external_id = %s",
                           (source.code, identity))
            row = cursor.fetchone()
            assert row["amount"] == Decimal("280000.000")
            cursor.execute("SELECT amount, content_hash FROM listing_snapshots WHERE listing_id = %s ORDER BY id", (row["id"],))
            snapshots = cursor.fetchall()
            assert [snapshot["amount"] for snapshot in snapshots] == [Decimal("300000.000"), Decimal("280000.000")]
            assert snapshots[0]["content_hash"] != snapshots[1]["content_hash"] == row["content_hash"]
            assert run("redesign")["failure_category"] == "parsing_failure"
            assert run("empty")["quality_warnings"] == ["unexpected_empty"]
            assert run("denied")["status"] == "blocked"
            cursor.execute("SELECT amount, content_hash FROM listings WHERE id = %s", (row["id"],))
            assert cursor.fetchone() == {"amount": row["amount"], "content_hash": row["content_hash"]}
            partial = run("partial")
            assert partial["status"] == "partial"
            assert partial["unchanged"] == partial["rejected"] == 1
            missing = run("missing")
            assert missing["status"] == "partial"
            assert missing["unchanged"] == missing["rejected"] == 1
            assert run("no-price")["quality_warnings"] == ["high_missing_price_rate"]
            cursor.execute("SELECT external_id FROM listings WHERE source_code = %s AND external_id IN (%s,%s)",
                           (source.code, identity, namespace + "2"))
            assert cursor.fetchall() == [{"external_id": identity}]
        finally:
            cursor.execute("""DELETE s FROM listing_snapshots s JOIN listings l ON l.id=s.listing_id
                              WHERE l.source_code=%s AND l.external_id IN (%s,%s)""",
                           (source.code, identity, namespace + "2"))
            cursor.execute("DELETE FROM listings WHERE source_code=%s AND external_id IN (%s,%s)",
                           (source.code, identity, namespace + "2"))
            if run_ids:
                cursor.executemany("DELETE FROM scrape_runs WHERE id=%s", [(run_id,) for run_id in run_ids])


@pytest.mark.proxy_lab
@requires("ESTATEWATCH_TEST_PROXY")
@pytest.mark.parametrize("library", ["requests", "httpx"])
def test_squid_auth_tls_and_persistent_connections(library, caplog):
    caplog.set_level(logging.WARNING, logger=__name__)
    proxy, identifier = proxy_environment()
    assert identifier == "proxy-a"
    wrong = f"http://{credentials('fixture-secret')}@proxy-a:3128"
    # Use each native client path through the actual production wrapper.
    with requests.Session() as direct_session:
        assert requests_client(direct_session).html(f"{ORIGIN}/health") in ("ok", b"ok")
    with requests.Session() as session, httpx.Client(
        proxy=proxy, verify=ssl.create_default_context(cafile=CA), trust_env=False, timeout=2
    ) as client:
        if library == "requests":
            transport = requests_client(session, proxy=proxy, proxy_id="proxy-a", trust=CA)
            assert transport.html(f"{ORIGIN}/health") == "ok"
            assert b"verified TLS" in transport.html(f"{TLS}/")
            first, second = (session.get(f"{TLS}/", timeout=2) for _ in range(2))
        else:
            transport = HttpxClient(client, delay=0, retry=LAB_RETRY, proxy_id="proxy-a")
            assert transport.request("GET", f"{ORIGIN}/health").text == "ok"
            first, second = (transport.request("GET", f"{TLS}/") for _ in range(2))
        assert first.headers["X-Lab-Connection"] == second.headers["X-Lab-Connection"]
        assert first.headers["X-Lab-Proxy-Auth-Received"] == "false"
        with pytest.raises(FetchError, match="access_denied") as denied:
            if library == "requests":
                transport.html("https://playground:8443/")
            else:
                transport.request("GET", "https://playground:8443/")
        assert denied.value.status == 403

    with requests.Session() as session, httpx.Client(
        proxy=wrong, verify=ssl.create_default_context(cafile=CA), trust_env=False, timeout=2,
    ) as client:
        if library == "requests":
            transport = requests_client(session, proxy=wrong, proxy_id="proxy-a", trust=CA)
            get = transport.html
        else:
            transport = HttpxClient(client, delay=0, retry=LAB_RETRY, proxy_id="proxy-a")
            get = lambda url: transport.request("GET", url)
        transport.policy.observe({"run_id": "local-test"}, logging.getLogger(__name__))
        for url in [f"{ORIGIN}/health?token=private-token", f"{TLS}/secret-segment"]:
            with pytest.raises(FetchError) as failure:
                get(url)
            assert failure.value.category == "proxy_authentication_failure"
            assert failure.value.status == 407
        assert transport.metrics()["proxy_authentication_failures"] == 2
        assert transport.metrics()["retries"] == 0
        event = JsonFormatter().format(caplog.records[-1])
        assert all(secret not in event for secret in ("private-token", "fixture-secret", "secret-segment"))
        print(library, "C safe event", event)

    with requests.Session() as session, httpx.Client(proxy=proxy, trust_env=False, timeout=2) as client:
        untrusted = requests_client(session, proxy=proxy, proxy_id="proxy-a")
        get = untrusted.html if library == "requests" else lambda url: HttpxClient(
            client, delay=0, retry=LAB_RETRY, proxy_id="proxy-a").request("GET", url)
        with pytest.raises(FetchError, match="tls_failure"):
            get(f"{TLS}/")


@pytest.mark.fault_lab
@requires("ESTATEWATCH_TEST_FAULT")
def test_latency_bandwidth_interruption_and_upstream_recovery():
    with httpx.Client(trust_env=False, timeout=3) as control:
        def toggle(enabled):
            control.patch(f"{TOXI}/proxies/origin", json={"enabled": enabled}).raise_for_status()

        def add(name, kind, attributes):
            control.post(f"{TOXI}/proxies/origin/toxics", json={
                "name": name, "type": kind, "stream": "downstream", "attributes": attributes,
            }).raise_for_status()

        def remove(name):
            control.delete(f"{TOXI}/proxies/origin/toxics/{name}").raise_for_status()

        add("python-latency", "latency", {"latency": 800})
        try:
            retry = LAB_RETRY.model_copy(update={"max_elapsed_seconds": 0.35})
            with requests.Session() as session:
                http = requests_client(session, seconds=0.16, retry=retry)
                started = monotonic()
                with pytest.raises(FetchError, match="read_timeout"):
                    http.html(f"{FAULT}/health")
                elapsed = monotonic() - started
                assert elapsed < 0.5
                assert http.metrics()["requests"] == 2
                assert http.metrics()["retries"] == 1
                print("Python E", json.dumps({**http.metrics(), "elapsed_ms": round(elapsed * 1000)}))
        finally:
            remove("python-latency")

        add("python-bandwidth", "bandwidth", {"rate": 16})
        try:
            bandwidth_start = monotonic()
            assert len(control.get(f"{FAULT}/reliability/payload").content) > 32000
            bandwidth_elapsed = monotonic() - bandwidth_start
            assert bandwidth_elapsed >= 0.8
            print(f"bandwidth elapsed_ms={round(bandwidth_elapsed * 1000)}")
        finally:
            remove("python-bandwidth")

        add("python-reset", "reset_peer", {"timeout": 0})
        try:
            with requests.Session() as session, pytest.raises(FetchError, match="connection_failure"):
                requests_client(session, retry=LAB_RETRY.model_copy(update={"max_attempts": 1})).html(f"{FAULT}/health")
        finally:
            remove("python-reset")

        toggle(False)
        try:
            with requests.Session() as session, pytest.raises(FetchError, match="connection_refused"):
                requests_client(session, retry=LAB_RETRY.model_copy(update={"max_attempts": 1})).html(f"{FAULT}/health")
        finally:
            toggle(True)
        assert control.get(f"{FAULT}/health").text == "ok"


@pytest.mark.fault_lab
@requires("ESTATEWATCH_TEST_FAULT")
def test_real_proxy_pool_fails_over_and_health_probe_recovers():
    a = Proxy("proxy-a", "toxiproxy", 8667, "lab")
    b = Proxy("proxy-b", "proxy-b", 3128, "lab")
    c = Proxy("proxy-c", "proxy-c", 3128, "lab")
    now = [10]
    pool = ProxyPool([a, b, c], cooldown=2, clock=lambda: now[0])
    tried = []
    auth = credentials()

    def check(proxy):
        tried.append(proxy.identifier)
        with requests.Session() as session:
            endpoint = proxy.endpoint.replace("http://", f"http://{auth}@")
            http = requests_client(session, proxy=endpoint, proxy_id=proxy.identifier, seconds=0.4,
                                   retry=LAB_RETRY.model_copy(update={"max_attempts": 1}))
            assert http.html(f"{ORIGIN}/health") == "ok"
            return proxy.identifier

    with httpx.Client(trust_env=False, timeout=3) as control:
        def toggle(enabled):
            control.patch(f"{TOXI}/proxies/squid-a", json={"enabled": enabled}).raise_for_status()
        for proxy in (a, b, c):
            assert pool.probe(proxy, check)
        assert pool.request(check, explicit="proxy-a", session="bounded") == "proxy-a"
        toggle(False)
        try:
            tried.clear()
            assert pool.request(check, session="bounded") == "proxy-b"
            assert tried == ["proxy-a", "proxy-b"]
            assert a.health == "cooldown"
            assert not pool.probe(a, check)
            print("Python D", json.dumps({"attempted": tried, "failed_proxy_health": a.health, "failures": a.consecutive_failures}))
        finally:
            toggle(True)
        now[0] += 2
        assert pool.probe(a, check)
        assert pool.select(explicit="proxy-a").health == "healthy"
        print("proxy-a recovered to healthy")
        # Use a short-lived listener so cleanup closes the route and its toxic together.
        control.post(f"{TOXI}/proxies", json={
            "name": "slow-probe", "listen": "0.0.0.0:8668", "upstream": "proxy-c:3128", "enabled": True,
        }).raise_for_status()
        try:
            control.post(f"{TOXI}/proxies/slow-probe/toxics", json={
                "name": "proxy-slow", "type": "latency", "stream": "downstream", "attributes": {"latency": 800},
            }).raise_for_status()
            slow = Proxy("slow-probe", "toxiproxy", 8668, "lab")
            assert not pool.probe(slow, check)
            assert slow.health == "cooldown"
        finally:
            control.delete(f"{TOXI}/proxies/slow-probe").raise_for_status()

        def wrong_credentials(proxy):
            endpoint = proxy.endpoint.replace("http://", f"http://{credentials('fixture-secret')}@")
            with requests.Session() as session:
                requests_client(session, proxy=endpoint, proxy_id=proxy.identifier).html(f"{ORIGIN}/health")

        assert not pool.probe(c, wrong_credentials)
        assert c.health == "authentication_failed"
        now[0] += 2
        assert pool.probe(c, check)
