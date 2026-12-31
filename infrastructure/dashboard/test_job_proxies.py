#!/usr/bin/env python3
"""Verify dashboard publication and worker proxy rotation in disposable Compose services."""

import json
import secrets

import test_dashboard as dashboard

lab = dashboard.lab
POOL = "fixture-rotation"
DEPLOYMENT_POOL = "deployment-pool"
LIVE_POOL = "live-abc"
ROUTES = {f"proxy-{key}": f"http://proxy-{key}:3128" for key in "abc"}


def submit(source, pool=POOL, expected=202, *, fault=None):
    return dashboard.http(f"sources/{source}/jobs", method="POST", expected=expected,
                          body={"max_pages": 1, "max_listings": 1, "proxy_pool": pool, "proxy_fault": fault})


def in_state(job_id, state):
    job = dashboard.http(f"jobs/{job_id}")
    return job if job["state"] == state else None


def configure_pool():
    def save(route_ids, revision=None, *, name=POOL, expected=200):
        return dashboard.http(f"proxy-pools/{name}", method="PUT", expected=expected,
                              body={"route_ids": route_ids, "revision": revision})

    assert dashboard.http("proxy-pools") == [
        {"id": DEPLOYMENT_POOL, "route_ids": list(ROUTES), "fixture_only": False, "revision": None},
        {"id": LIVE_POOL, "route_ids": list(ROUTES), "fixture_only": False, "revision": 1},
    ]
    save(["proxy-a", "proxy-a"], expected=422)
    save(["proxy-a", "http://unconfigured.invalid:3128"], expected=422)
    save(list(ROUTES), name=DEPLOYMENT_POOL, expected=409)
    created = save(["proxy-c", "proxy-b"])
    assert created == {"id": POOL, "route_ids": ["proxy-c", "proxy-b"], "fixture_only": True, "revision": 1}
    updated = save(list(ROUTES), revision=1)
    assert updated["revision"] == 2 and updated["route_ids"] == list(ROUTES)
    save(["proxy-a", "proxy-c"], revision=1, expected=409)
    save(list(ROUTES), expected=409)
    lab.compose("restart", "dashboard")
    lab.compose("start", "--wait", "dashboard")
    dashboard.PORT = lab.compose("port", "dashboard", "8080").rsplit(":", 1)[1]
    pool = next(row for row in dashboard.http("proxy-pools") if row["id"] == POOL)
    assert pool == updated
    print("Dashboard pool creation, ordered edits, validation, revision conflicts and restart persistence verified", flush=True)


def verify_live_policy():
    code = """
from proxy_pools import list_pools, source_pool_options
from store import SOURCES, db
with db() as conn:
    pools = list_pools(conn)
eligible = {code for code in SOURCES if 'live-abc' in source_pool_options(pools, code)['proxy_pools']}
assert eligible == set(SOURCES), eligible
"""
    lab.compose("exec", "-T", "-e", "ESTATEWATCH_FIXTURES=0", "dashboard", "/opt/dashboard/bin/python", "-c", code)
    print("Live pool options verified for all six configured sources", flush=True)


def verify_selenium_listener():
    lab.compose("up", "-d", "--wait", "selenium", timeout=100)
    script = r"""<?php
require 'vendor/autoload.php';
$session = new EstateWatch\Browser\BrowserSession(EstateWatch\Browser\BrowserConfig::environment(proxyOverride: 'proxy-a:3129'));
try {
    $session->start();
    $session->navigate('http://playground:8000/reliability/browser');
    if (!str_contains($session->driver()->getPageSource(), '/reliability/pixel')) {
        throw new RuntimeException('Browser fixture did not load');
    }
} finally {
    $session->quit();
}
"""
    lab.compose("run", "--rm", "--no-deps", "-T", "php", "php", stdin=script)
    access = lab.compose("exec", "-T", "proxy-a", "grep", "-F", "GET http://playground:8000/reliability/browser",
                         "/var/log/squid/access.log")
    assert "TCP_MISS/200" in access, access
    print("Selenium reached the local fixture through the Docker-only port on proxy A", flush=True)


def completed(source, language, route, job_id=None):
    job_id = job_id or submit(source)["job_id"]
    lab.ack(language, job_id)
    job = dashboard.http(f"jobs/{job_id}")
    assert job["proxy_pool"] == POOL and job["state"] == "succeeded", job
    assert len(job["attempts_detail"]) == 1, job
    metrics = job["attempts_detail"][0]["metrics"]
    assert metrics["proxy_id"] == route and metrics["proxy_pool"] == POOL, metrics
    print(f"{source} succeeded via {route}", flush=True)
    return job_id


def fault_listeners():
    return lab.compose("exec", "-T", "toxiproxy", "/toxiproxy-cli", "list")


def fault_jobs():
    submit("vinci", pool=None, fault="latency", expected=422)
    submit("vinci", fault="unknown", expected=422)
    submit("vinci", fault="latency", expected=503)
    lab.compose("up", "-d", "--wait", "toxiproxy", timeout=60)
    options = next(source for source in dashboard.http("sources") if source["code"] == "vinci")
    assert options["toxiproxy_ready"]
    assert {preset["id"] for preset in options["proxy_faults"]} == {"latency", "bandwidth", "reset"}
    baseline = fault_listeners()

    # Both jobs traverse their rotating Squid route, with separate temporary listeners.
    jobs = [(source, language, submit(source, fault="latency")["job_id"])
            for source, language in (("vinci", "php"), ("immoland", "python"))]
    for source, language, job_id in jobs:
        lab.ack(language, job_id)
        job = dashboard.http(f"jobs/{job_id}")
        metrics = job["attempts_detail"][0]["metrics"]
        assert job["proxy_fault"] == "latency" and job["proxy_pool"] == POOL, job
        assert metrics["proxy_fault"] == "latency" and metrics["proxy_id"] in ROUTES, metrics
        delay = int(lab.sql(f"""SELECT JSON_VALUE(metrics, '$.max_request_ms')
            FROM scrape_runs WHERE JSON_VALUE(metrics, '$.job_id') = '{job_id}'"""))
        assert delay >= 750, (source, delay, metrics)
        print(f"{source} traversed Toxiproxy and {metrics['proxy_id']} with a {delay} ms request", flush=True)

    bandwidth = submit("immoland", fault="bandwidth")["job_id"]
    lab.ack("python", bandwidth)
    assert dashboard.http(f"jobs/{bandwidth}")["proxy_fault"] == "bandwidth"

    reset = submit("vinci", fault="reset")["job_id"]
    failed = lab.until(lambda: in_state(reset, "dead_lettered"), "reset moved job to dead letter", timeout=45)
    assert failed["proxy_fault"] == "reset" and failed["category"] in {
        "proxy_connection_failure", "connection_failure", "connection_refused",
    }, failed
    lab.until(lambda: dashboard.http(f"jobs/{reset}")["replay_eligible"], "reset dead letter confirmed")
    replay = dashboard.http(f"jobs/{reset}/replay", method="POST", expected=202, body={"fix_verified": True})
    lab.ack("php", replay["job_id"])
    assert dashboard.http(f"jobs/{replay['job_id']}")["proxy_fault"] is None
    assert fault_listeners() == baseline
    print("Bandwidth and reset presets executed, replay succeeded without a fault, and listeners were cleaned up",
          flush=True)


def run():
    configure_pool()
    verify_live_policy()
    sources = {row["code"]: row for row in dashboard.http("sources")}
    assert sources["vinci"]["proxy_pools"] == [DEPLOYMENT_POOL, POOL, LIVE_POOL] and sources["tecnocasa"]["proxy_pools"] == []
    submit("vinci", "missing-pool", expected=422)
    submit("vinci", "http://proxy-a:3128", expected=422)
    submit("tecnocasa", expected=422)
    assert lab.sql("SELECT COUNT(*) FROM scrape_jobs") == "0"

    verify_selenium_listener()
    lab.start("php", "proxy-rotation")
    lab.start("python", "proxy-rotation")
    first = completed("vinci", "php", "proxy-a")
    second = completed("immoland", "python", "proxy-b")
    completed("vinci", "php", "proxy-c")
    lab.republish(second)
    lab.until(lambda: lab.event("python", "job_ack_sent", second)
              and sum(entry["message"] == "job_ack_sent" and entry["context"].get("job_id") == second
                      for entry in lab.events("python")) == 2, "duplicate settled")
    assert lab.sql(f"SELECT route_position FROM job_proxy_positions WHERE job_id = '{first}'") == "0"
    assert lab.sql(f"SELECT next_position FROM proxy_pool_cursors WHERE pool_id = '{POOL}'") == "3"

    lab.compose("stop", "proxy-a")
    output = lab.command("make", "publish", "SOURCE=immoland", "MAX_PAGES=1", "MAX_LISTINGS=1", f"PROXY_POOL={POOL}")
    receipt = json.loads(output.splitlines()[-1])
    assert receipt["outcome"] == "confirmed_and_routed", receipt
    completed("immoland", "python", "proxy-b", receipt["job_id"])
    print("Unavailable primary used one backup before the session started", flush=True)

    lab.compose("exec", "-T", "queue-fixtures", "sh", "-c", "echo blocked > /tmp/fixture-mode")
    job_id = submit("vinci")["job_id"]
    job = lab.until(lambda: in_state(job_id, "blocked"), "source denial")
    assert len(job["attempts_detail"]) == 1 and job["category"] == "access_denied", job
    assert job["attempts_detail"][0]["metrics"]["proxy_id"] == "proxy-b", job
    assert not lab.compose("exec", "-T", "proxy-c", "awk",
                           "/queue-fixtures-vinci/ && /403/ {print}", "/var/log/squid/access.log")
    print("HTTP 403 ended the job after one attempt on its assigned route", flush=True)

    lab.compose("exec", "-T", "queue-fixtures", "rm", "/tmp/fixture-mode")
    completed("mubawab", "python", "proxy-c")

    lab.compose("exec", "-T", "queue-fixtures", "sh", "-c", "echo permanent > /tmp/fixture-mode")
    job_id = submit("vinci")["job_id"]
    lab.until(lambda: in_state(job_id, "dead_lettered") and
              dashboard.http(f"jobs/{job_id}")["replay_eligible"], "confirmed dead letter")
    lab.compose("exec", "-T", "queue-fixtures", "rm", "/tmp/fixture-mode")
    replay = dashboard.http(f"jobs/{job_id}/replay", method="POST", expected=202, body={"fix_verified": True})
    replay_id = completed("vinci", "php", "proxy-b", replay["job_id"])
    assert dashboard.http(f"jobs/{replay_id}")["parent_job_id"] == job_id
    assert lab.sql(f"SELECT route_position FROM job_proxy_positions WHERE job_id = '{replay_id}'") == "7"
    print("Manual replay kept its pool and received a fresh job position", flush=True)
    fault_jobs()


if __name__ == "__main__":
    lab.ENV.update(
        COMPOSE_FILE=lab.ENV["COMPOSE_FILE"] + ":infrastructure/queue/compose.proxy.test.yaml",
        ESTATEWATCH_PROXY_POOLS=json.dumps({DEPLOYMENT_POOL: ROUTES}),
        ESTATEWATCH_PROXY_USER="queue-proxy",
        ESTATEWATCH_PROXY_PASSWORD=secrets.token_hex(16),
        DASHBOARD_PORT="0",
    )
    try:
        lab.setup()
        lab.compose("build", "proxy-a", timeout=420)
        lab.compose("up", "-d", "--wait", "--wait-timeout", "60", "proxy-a", "proxy-b", "proxy-c", timeout=70)
        lab.compose("up", "-d", "--build", "--wait", "dashboard", timeout=420)
        dashboard.PORT = lab.compose("port", "dashboard", "8080").rsplit(":", 1)[1]
        run()
    finally:
        lab.compose("--profile", "dashboard", "--profile", "proxy", "--profile", "browser", "--profile", "fault",
                    "down", "-v", "--remove-orphans", timeout=60)
