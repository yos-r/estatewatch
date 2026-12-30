#!/usr/bin/env python3
"""HTTP integration checks in the queue lab, including real publish, consume and replay."""
import csv
import io
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "queue"))
import test_queue as lab

PORT = os.getenv("ESTATEWATCH_DASHBOARD_TEST_PORT", "0")
lab.ENV["DASHBOARD_PORT"] = PORT


def http(path, *, method="GET", body=None, expected=200, headers=None):
    data = None if body is None else json.dumps(body).encode()
    req = Request(f"http://127.0.0.1:{PORT}/api/{path}", data=data, method=method,
                  headers={**({"Content-Type": "application/json"} if data else {}), **(headers or {})})
    try:
        response = urlopen(req, timeout=30)
    except HTTPError as error:
        response = error
    with response:
        raw = response.read().decode()
        assert response.code == expected, (path, expected, response.code, raw[:700])
        if response.headers.get_content_type() == "application/json":
            return json.loads(raw)
        return raw


def run():
    assert http("health")["status"] == "ready"
    assert len(http("sources?hours=24")) == 6
    assert http("overview?hours=24")["total_listings"] == 0
    manual = {"max_pages": 1, "max_listings": 2}
    http("sources/vinci/jobs", method="POST", body=manual, expected=403, headers={"Origin": "http://example.invalid"})
    http("sources/vinci/jobs", method="POST", body={"max_pages": 99, "max_listings": 2}, expected=422)
    receipt = http("sources/vinci/jobs", method="POST", body=manual, expected=202)
    assert receipt["outcome"] == "confirmed_and_routed", receipt
    job_id = receipt["job_id"]
    queued = http(f"jobs/{job_id}")
    assert queued["state"] == "queued" and queued["attempts"] == 0 and queued["published_at"]
    lab.expect_state(((1, 0), (0, 0)), "Dashboard manual publication")
    php = next(row for row in http("broker")["queues"] if row["name"] == lab.PANELS[0])
    assert php["ready"] == 1 and php["unacknowledged"] == 0 and php["consumers"] == 0
    assert http("overview")["queued"] == 1
    lab.start("php", "dashboard")
    lab.ack("php", job_id)
    completed = http(f"jobs/{job_id}")
    assert completed["state"] == "succeeded" and completed["inserted"] == 2 and completed["attempts"] == 1
    assert completed["attempts_detail"][0]["outcome"] == "success"
    assert completed["queue_wait_ms"] is not None and completed["execution_ms"] > 0
    print("API distinguishes confirmed publication, ready broker message and ACKed execution", flush=True)

    first = http("listings?source=vinci&sort=price&direction=asc&limit=1")
    second = http("listings?source=vinci&sort=price&direction=asc&limit=1&offset=1")
    a, b = first["items"][0], second["items"][0]
    assert first["total"] == second["total"] == 2 and a["id"] != b["id"]
    detail = http(f"listings/{a['id']}")
    assert detail["snapshots"]["total"] == 1 and detail["record"]["source"]["code"] == "vinci"
    assert detail["amount"].split(".")[1].isdigit() and len(detail["amount"].split(".")[1]) == 3
    assert http(f"listings?source=vinci&price_max={a['amount']}")["items"]
    assert http(f"listings?source=vinci&transaction={a['transaction_type']}&q={a['external_id']}")["total"] == 1
    seen_on = a["last_seen_at"][:10]
    assert http(f"listings?source=vinci&seen_from={seen_on}&seen_to={seen_on}")["total"] == 2
    assert http("listings?source=immoland")["total"] == 0
    assert http("listings?sort=unknown", expected=422)["detail"] == "Invalid request"
    http("listings?price_min=200&price_max=100", expected=422)
    exported = http("listings/export/json?source=vinci&limit=1")
    assert len(exported) == 2 and exported[0]["record"]
    csv_data = http("listings/export/csv?source=vinci&limit=1")
    assert len(list(csv.DictReader(io.StringIO(csv_data)))) == 2
    overview = http("overview?hours=0")
    assert overview["total_listings"] == int(lab.sql("SELECT COUNT(*) FROM listings")) == overview["inserted"] == 2
    assert overview["success"] == int(lab.sql("SELECT COUNT(*) FROM scrape_runs WHERE status='success'")) == 1
    assert http(f"logs?job_id={job_id}&http_status=200")["total"] == 1
    assert http("quality")["sources"][0]["total"] == 2
    lab.fixture("vinci-price")
    changed = http("sources/vinci/jobs", method="POST", body={"max_pages": 1, "max_listings": 1}, expected=202)
    lab.ack("php", changed["job_id"])
    lab.fixture()
    changed_items = http("listings?source=vinci&price_changed=true&price_change_hours=24")
    assert changed_items["total"] == 1
    changed_item = changed_items["items"][0]
    prices = http(f"listings/{changed_item['id']}")["snapshots"]["items"]
    assert [row["amount"] for row in prices] == ["1300.625", "1200.375"]
    assert http("quality?hours=24")["sources"][0]["price_changes"] == 1
    print("MySQL totals, filters, exact prices, pagination, snapshot price change, exports and log filters verified", flush=True)

    schedule = {"enabled": False, "cron": "* * * * *", "max_pages": 1, "max_listings": 1}
    http("scheduler/vinci", method="PUT", body={**schedule, "cron": "0 25 * * *"}, expected=422)
    saved = http("scheduler/vinci", method="PUT", body=schedule)
    assert not saved["enabled"] and saved["next_slot"] is None
    production_dry_run = ("run", "--rm", "--no-deps", "-T", "-e", "ESTATEWATCH_FIXTURES=0",
                          "php", "php", "bin/estatewatch", "schedule-dry-run")
    result = json.loads(lab.compose(*production_dry_run))
    assert all(row["source_code"] != "vinci" for row in result["occurrences"])
    saved = http("scheduler/vinci", method="PUT", body={**schedule, "enabled": True})
    assert saved["overridden"] and saved["next_slot"]
    result = json.loads(lab.compose(*production_dry_run))
    assert any(row["source_code"] == "vinci" and row["outcome"] == "would_schedule" for row in result["occurrences"])
    disabled = http("scheduler/vinci", method="PATCH", body={"enabled": False})
    assert not disabled["enabled"] and disabled["cron"] == schedule["cron"] and disabled["max_listings"] == 1
    print("Valid/invalid schedule edits verified against the existing production-mode scheduler dry run", flush=True)

    lab.fixture("permanent")
    lab.start("python", "dashboard")
    terminal = http("sources/immoland/jobs", method="POST", body={"max_pages": 1, "max_listings": 1}, expected=202)
    original = terminal["job_id"]
    lab.until(lambda: lab.status(original) == "dead_lettered" and lab.queue_depth("python", "dead") == 1, "confirmed dead letter")
    failed = http(f"jobs/{original}")
    assert failed["replay_eligible"] and failed["attempts_detail"][0]["outcome"] == "failed"
    assert http("broker")["dead_messages"] == 1
    http(f"jobs/{original}/replay", method="POST", body={"fix_verified": False}, expected=422)
    http(f"jobs/{job_id}/replay", method="POST", body={"fix_verified": True}, expected=409)
    lab.fixture()
    replayed = http(f"jobs/{original}/replay", method="POST", body={"fix_verified": True}, expected=202)
    lab.ack("python", replayed["job_id"])
    result = http(f"jobs/{replayed['job_id']}")
    assert result["state"] == "succeeded" and result["parent_job_id"] == original
    assert result["correlation_id"] == failed["correlation_id"] and result["trigger"] == "replay"
    assert http(f"jobs/{original}")["state"] == "dead_lettered"
    failed_logs = http(f"logs?correlation_id={failed['correlation_id']}&language=python&severity=error")
    assert failed_logs["total"] == 1 and failed_logs["items"][0]["job_id"] == original
    run_id = failed_logs["items"][0]["id"]
    lab.sql(f"""UPDATE scrape_runs SET metrics = JSON_SET(metrics, '$.authorization', 'fixture-private-marker',
        '$.unexpected_message', 'fixture-private-marker') WHERE id = '{run_id}'""")
    assert "fixture-private-marker" not in json.dumps(http(f"logs?job_id={original}"))
    assert "fixture-private-marker" not in json.dumps(http(f"jobs/{original}"))
    print("DLQ count, replay attestation, linked replay, real ACK and diagnostics allowlist verified", flush=True)

    lab.stop("php")
    http("sources/vinci/jobs", method="POST", body=manual, expected=202)
    lab.compose("run", "--rm", "--no-deps", "-T", "-e", "ESTATEWATCH_CRON_TICK=1",
                "php", "php", "bin/estatewatch", "schedule-due")
    scheduler = http("scheduler")
    assert scheduler["mode"] == "fixture" and not scheduler["stale"]
    assert any(row["source_code"] == "vinci" and row["outcome"] == "skipped_source_pending"
               for row in scheduler["events"])
    lab.stop("python")
    lab.compose("stop", "rabbitmq")
    unavailable = http("broker")
    assert not unavailable["connected"] and unavailable["worker_consumers"] is None
    assert http("overview")["total_listings"] == 3
    print("Observed scheduler skip and independent MySQL reads during broker outage verified", flush=True)


if __name__ == "__main__":
    try:
        lab.setup()
        lab.compose("--profile", "dashboard", "up", "-d", "--build", "--wait", "dashboard", timeout=420)
        PORT = lab.compose("--profile", "dashboard", "port", "dashboard", "8080").rsplit(":", 1)[1]
        run()
    finally:
        lab.compose("--profile", "dashboard", "down", "-v", "--remove-orphans", timeout=60)
