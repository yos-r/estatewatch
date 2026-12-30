#!/usr/bin/env python3
"""Bounded integration scenarios in a disposable, fixture-only Compose project."""

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
PROJECT = f"estatewatch-queue-test-{uuid4().hex[:8]}"
PANELS = ("estatewatch.scrape.php", "estatewatch.scrape.python")
PORT = os.getenv("ESTATEWATCH_QUEUE_TEST_PORT", "15673")
ENV = {
    **os.environ,
    "COMPOSE_FILE": "compose.yaml:infrastructure/queue/compose.test.yaml",
    "COMPOSE_PROJECT_NAME": PROJECT,
    "DB_PASSWORD": "queue-db-local", "DB_ROOT_PASSWORD": "queue-root-local",
    "RABBITMQ_HOST": "rabbitmq", "RABBITMQ_PORT": "5672",
    "RABBITMQ_USER": "queue-lab", "RABBITMQ_PASSWORD": "queue-lab-local",
    "RABBITMQ_VHOST": "queue-lab", "RABBITMQ_MANAGEMENT_PORT": PORT, "RABBITMQ_HEARTBEAT": "4",
    "ESTATEWATCH_RETRY_MS": "1200,2000,3000",
}
WORKERS = {}


def command(*args, timeout=35, stdin=None):
    result = subprocess.run(args, cwd=ROOT, env=ENV, capture_output=True, text=True, timeout=timeout, input=stdin)
    if result.returncode:
        raise RuntimeError(f"{' '.join(args[:5])} exited {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout.strip()


def compose(*args, **kwargs):
    return command("docker", "compose", "--profile", "queue", "--profile", "scheduler", *args, **kwargs)


def sql(query):
    return compose("exec", "-T", "mysql", "sh", "-c",
                   'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE" -Nse "$1"', "mysql", query)


def api(path):
    token = base64.b64encode(b"queue-lab:queue-lab-local").decode()
    request = Request(f"http://127.0.0.1:{PORT}/api/{path}", headers={"Authorization": f"Basic {token}"})
    with urlopen(request, timeout=2) as response:
        return json.load(response)


def state():
    queues = {row["name"]: row for row in api("queues/queue-lab")}
    return tuple((queues[name]["messages_ready"], queues[name]["messages_unacknowledged"]) for name in PANELS)


def until(predicate, label, timeout=25):
    deadline = time.monotonic() + timeout
    observed = None
    while time.monotonic() < deadline:
        try:
            observed = predicate()
        except HTTPError as failure:
            if failure.code == 401:
                raise
        except (URLError, TimeoutError, KeyError):
            pass
        if observed:
            return observed
        time.sleep(0.2)
    raise AssertionError(f"Timed out waiting for {label}")


def expect_state(expected, label):
    until(lambda: state() == expected, label)
    print(f"{label} PHP={expected[0]} Python={expected[1]} (ready, unacknowledged)", flush=True)


def publish(source, listings=1, pages=1):
    output = command("make", "publish", f"SOURCE={source}", f"MAX_PAGES={pages}", f"MAX_LISTINGS={listings}")
    result = json.loads(output.splitlines()[-1])
    assert result["outcome"] == "confirmed_and_routed", result
    return result["job_id"]


def start(language, suffix, *env, slot=None, expect_ready=True):
    name = f"{PROJECT}-{language}-{suffix}"
    executable = ("php", "bin/estatewatch") if language == "php" else ("python", "-m", "estatewatch")
    compose("run", "--no-deps", "-T", "-d", "--name", name, *env, language, *executable, "consume")
    WORKERS[slot or language] = name
    if expect_ready:
        until(lambda: event(slot or language, "worker_ready"), f"{language} subscription")
    return name


def stop(language, crash=False):
    name = WORKERS.pop(language)
    if crash:
        command("docker", "kill", "--signal", "KILL", name)
    else:
        command("docker", "kill", "--signal", "INT", name)
        until(lambda: command("docker", "inspect", "--format", "{{.State.Running}}", name) == "false",
              f"{language} exit")
        assert command("docker", "inspect", "--format", "{{.State.ExitCode}}", name) == "0"


def events(language):
    name = WORKERS[language]
    result = subprocess.run(("docker", "logs", name), capture_output=True, text=True, timeout=5, check=True)
    return [json.loads(line) for line in (result.stdout + result.stderr).splitlines() if line.startswith("{")]


def event(language, message, job_id=None):
    return next((entry["context"] for entry in events(language)
                 if entry["message"] == message and (job_id is None or entry["context"].get("job_id") == job_id)), None)


def ack(language, job_id):
    result = until(lambda: next((row["context"] for row in events(language)
                                if row["message"] == "job_ack_sent" and row["context"].get("job_id") == job_id
                                and row["context"].get("outcome") == "success"), None), f"{language} ACK {job_id}")
    assert result["outcome"] == "success", result
    metrics = sql(f"SELECT JSON_UNQUOTE(JSON_EXTRACT(metrics, '$.job_id')) FROM scrape_runs WHERE id='{result['run_id']}'")
    assert metrics == job_id
    return result


def listing_counts():
    return sql("""SELECT l.source_code, COUNT(DISTINCT l.id), COUNT(s.id)
                  FROM listings l JOIN listing_snapshots s ON s.listing_id=l.id
                  GROUP BY l.source_code ORDER BY l.source_code""")


def republish(job_id, *, conflict=False):
    body = sql(f"SELECT command FROM scrape_jobs WHERE id='{job_id}'")
    if conflict:
        job = json.loads(body)
        job["limits"]["max_listings"] += 1
        body = json.dumps(job)
    code = """
import pika
import sys
from estatewatch.queue import parameters
with pika.BlockingConnection(parameters()) as connection:
    channel = connection.channel()
    channel.confirm_delivery()
    channel.basic_publish('estatewatch.jobs', 'scrape.python', sys.stdin.buffer.read(), mandatory=True,
                          properties=pika.BasicProperties(delivery_mode=2))
"""
    compose("run", "--rm", "--no-deps", "-T", "python", "python", "-c", code, stdin=body)


def publish_control_messages():
    code = """
import json
import pika
from estatewatch.queue import parameters
from estatewatch.config import SHARED
with pika.BlockingConnection(parameters()) as connection:
    channel = connection.channel()
    channel.confirm_delivery()
    try:
        channel.basic_publish('estatewatch.jobs', 'scrape.bad-key', b'{}', mandatory=True)
    except pika.exceptions.UnroutableError:
        print('mandatory publish returned')
    else:
        raise AssertionError('wrong routing key was accepted')
    channel.basic_publish('estatewatch.jobs', 'scrape.php', b'{', mandatory=True)
    job = json.loads((SHARED / 'fixtures/queue/job.json').read_text())
    job.update(source_code='vinci', worker_language='php')
    channel.basic_publish('estatewatch.jobs', 'scrape.python', json.dumps(job).encode(), mandatory=True)
"""
    output = compose("run", "--rm", "--no-deps", "-T", "python", "python", "-c", code)
    assert "mandatory publish returned" in output


def setup():
    print(f"Fixture project {PROJECT}, management http://127.0.0.1:{PORT}", flush=True)
    compose("build", "php", "python", timeout=420)
    compose("up", "-d", "--wait", "--wait-timeout", "90", "mysql", "rabbitmq", "queue-fixtures", timeout=100)
    print(compose("exec", "-T", "rabbitmq", "uname", "-m"), api("overview")["rabbitmq_version"], flush=True)
    compose("run", "--rm", "--no-deps", "-T", "php", "php", "bin/estatewatch", "migrate")



def queue_regression():
    php = publish("vinci")
    python = publish("immoland")
    expect_state(((1, 0), (1, 0)), "A/B queued without workers")
    start("python", "routing")
    python_ack = ack("python", python)
    expect_state(((1, 0), (0, 0)), "A/B Python handled only Immoland")
    assert event("python", "job_ack_sent", php) is None
    start("php", "routing")
    php_ack = ack("php", php)
    assert event("php", "job_ack_sent", python) is None
    print(f"A/B run IDs PHP={php_ack['run_id']} Python={python_ack['run_id']}", flush=True)
    assert listing_counts() == "immoland\t1\t1\nvinci\t1\t1"

    stop("php")
    crash_job = publish("vinci", listings=2)
    next_job = publish("vinci")
    expect_state(((2, 0), (0, 0)), "C/D ready before consumer starts")
    before = sql("SELECT last_seen_at FROM listings WHERE source_code='vinci' AND external_id='900001'")
    start("php", "crash")
    expect_state(((1, 1), (0, 0)), "C prefetch keeps the next PHP delivery ready")
    until(lambda: sql("SELECT last_seen_at FROM listings WHERE source_code='vinci' AND external_id='900001'") > before,
          "first listing committed before ACK")
    assert event("php", "job_ack_sent", crash_job) is None
    stop("php", crash=True)
    expect_state(((2, 0), (0, 0)), "D killed worker, outstanding delivery returned to ready")
    start("php", "redelivery")
    until(lambda: event("php", "job_recovered", crash_job), "interrupted execution recovery")
    retried = ack("php", crash_job)
    assert any(record["message"] == "job_ack_sent" and record["context"].get("job_id") == crash_job
               and record["context"].get("redelivered") for record in events("php"))
    assert sql(f"SELECT GROUP_CONCAT(outcome ORDER BY attempt) FROM scrape_job_attempts WHERE job_id='{crash_job}'") == "interrupted,success"
    assert ack("php", next_job)["redelivered"] is False
    expect_state(((0, 0), (0, 0)), "C/D queue drained following manual settlement")
    assert listing_counts() == "immoland\t1\t1\nvinci\t2\t2"
    assert sql(f"SELECT COUNT(*) FROM scrape_jobs WHERE id='{crash_job}'") == "1"
    timings = sql(f"SELECT JSON_EXTRACT(metrics, '$.inserted'), JSON_EXTRACT(metrics, '$.unchanged') "
                  f"FROM scrape_runs WHERE id='{retried['run_id']}'")
    assert timings == "1\t1"
    print(f"C/D redelivery=true, execution={retried['execution_ms']} ms, one existing listing reused, one inserted", flush=True)

    stop("php")
    stop("python")
    php, python = publish("vinci"), publish("immoland")
    expect_state(((1, 0), (1, 0)), "E persistent jobs before restart")
    compose("stop", "rabbitmq")
    compose("up", "-d", "--wait", "--wait-timeout", "60", "rabbitmq", timeout=70)
    expect_state(((1, 0), (1, 0)), "E confirmed both persistent jobs survived restart")
    start("php", "restart")
    start("python", "restart")
    ack("php", php)
    ack("python", python)
    republish(python)
    until(lambda: any(entry["message"] == "job_ack_sent" and entry["context"].get("job_id") == python
                      and entry["context"]["action"] == "duplicate" for entry in events("python")), "duplicate acknowledged")
    assert sql(f"SELECT COUNT(*) FROM scrape_runs WHERE JSON_UNQUOTE(JSON_EXTRACT(metrics, '$.job_id'))='{python}'") == "1"
    assert sql(f"SELECT COUNT(*) FROM scrape_jobs WHERE id='{python}'") == "1"
    print("Duplicate publication produced one job, one run and a duplicate ACK", flush=True)
    republish(python, conflict=True)
    assert until(lambda: event("python", "job_rejected", python), "conflicting job ID rejected")["reason"] == "job_id_conflict"
    assert listing_counts() == "immoland\t1\t1\nvinci\t2\t2"

    publish_control_messages()
    php_bad = until(lambda: event("php", "job_rejected"), "PHP rejecting malformed JSON")
    python_bad = until(lambda: next((entry["context"] for entry in events("python")
                                    if entry["message"] == "job_rejected"
                                    and entry["context"]["reason"] == "delivery_route_mismatch"), None),
                       "Python rejecting misrouted command")
    assert php_bad["reason"] == "invalid_json" and python_bad["reason"] == "delivery_route_mismatch"
    expect_state(((0, 0), (0, 0)), "F malformed and misrouted work rejected without requeue")
    print("F wrong routing key returned to mandatory publisher", flush=True)

    assert until(lambda: queue_depth("php", "dead"), "PHP malformed DLQ") == 1
    assert until(lambda: queue_depth("python", "dead") >= 2, "Python conflict and misroute DLQ")
    stop("python")
    start("python", "db-failure", "-e", "DB_HOST=queue-fixtures")
    failed = publish("immoland")
    until(lambda: event("python", "broker_reconnecting"), "DB outage leaves original unsettled")
    assert event("python", "job_ack_sent", failed) is None
    stop("python")
    start("python", "db-restored")
    ack("python", failed)
    stop("php")
    stop("python")

    compose("stop", "rabbitmq")
    try:
        publish("vinci")
    except RuntimeError as failure:
        assert "broker_operation_failed" in str(failure)
        assert "confirmed_and_routed" not in str(failure)
    else:
        raise AssertionError("publisher reported success with RabbitMQ stopped")
    for source in ("vinci", "immoland"):
        command("make", "scrape", f"SOURCE={source}", "MAX_PAGES=1", "MAX_LISTINGS=1")
    assert listing_counts() == "immoland\t1\t1\nvinci\t2\t2"
    count = sql("SELECT COUNT(*) FROM scrape_runs WHERE JSON_EXTRACT(metrics, '$.job_id') IS NULL AND status='success'")
    assert count == "2"
    print("G PHP-produced commands were validated and executed by both workers. H both direct CLI runs succeeded with RabbitMQ stopped.", flush=True)
    print("Final listing/snapshot counts\n" + listing_counts(), flush=True)


def queue_depth(language, suffix):
    name = f"estatewatch.scrape.{language}.{suffix}"
    rows = {item["name"]: item for item in api("queues/queue-lab")}
    return rows[name]["messages_ready"]


def cli(*args):
    return compose("run", "--rm", "--no-deps", "-T", "php", "php", "bin/estatewatch", *args)


def fixture(mode=""):
    compose("exec", "-T", "queue-fixtures", "php", "-r",
            "file_put_contents('/tmp/fixture-mode', $argv[1]);", mode)


def info(job_id):
    return json.loads(cli("inspect-job", job_id))


def status(job_id):
    return sql(f"SELECT state FROM scrape_job_state WHERE job_id='{job_id}'")


def history(job_id):
    return sql(
        f"SELECT GROUP_CONCAT(outcome ORDER BY attempt SEPARATOR ',') FROM scrape_job_attempts WHERE job_id='{job_id}'")


def scheduler():
    start("php", "cron")
    compose("up", "-d", "--no-deps", "scheduler")
    until(lambda: sql("""SELECT s.job_id FROM scrape_job_state s WHERE s.occurrence IS NOT NULL
                        AND state='succeeded' ORDER BY s.scheduled_at DESC LIMIT 1"""), "autonomous cron execution", 80)
    first = sql("SELECT job_id FROM scrape_job_state WHERE occurrence IS NOT NULL ORDER BY scheduled_at DESC LIMIT 1")
    job = info(first)
    assert job["command"]["trigger"] == "schedule" and job["attempts"][0]["outcome"] == "success"
    print(f"A cron scheduled={job['scheduled_at']} published={job['published_at']} finished={job['finished_at']}", flush=True)
    compose("stop", "scheduler")
    # Wait for a fresh slot with cron stopped, then issue two scheduler invocations in that same slot.
    latest = job["scheduled_at"][:16]
    until(lambda: sql("SELECT DATE_FORMAT(UTC_TIMESTAMP(), '%Y-%m-%d %H:%i')") != latest, "next schedule slot", 65)
    stop("php")
    first, second = [json.loads(cli("schedule-due"))["occurrences"][0] for _ in range(2)]
    assert first["job_id"] == second["job_id"] and second["outcome"] == "duplicate_occurrence"
    assert sql(f"SELECT COUNT(*) FROM scrape_job_state WHERE occurrence='{first['occurrence']}'") == "1"
    print("B duplicate invocations returned one job ID for one UTC occurrence", flush=True)


def recovery():
    # Overlap and a scrape lasting longer than the negotiated heartbeat interval.
    a = publish("vinci", listings=2)
    start("php", "overlap-a")
    until(lambda: status(a) == "running", "first source claim")
    b = publish("vinci")
    start("php", "overlap-b", slot="peer")
    until(lambda: event("peer", "job_deferred", b), "second source deferred")
    try:
        sql(f"CALL ew_finish('{a}', REPEAT('0',32), 'success', NULL, NULL, NULL)")
    except RuntimeError as failure:
        assert "source_lock_required" in str(failure)
    else:
        raise AssertionError("a second session finalized an owned attempt")
    stopped = WORKERS["php"]
    command("docker", "kill", "--signal", "TERM", stopped)
    until(lambda: status(a) == status(b) == "succeeded", "serialized successful jobs")
    until(lambda: event("php", "worker_shutdown") is not None, "graceful worker stopped")
    assert command("docker", "inspect", "--format", "{{.State.ExitCode}}", stopped) == "0"
    assert sql(f"""SELECT x.finished_at <= y.started_at FROM scrape_job_attempts x CROSS JOIN scrape_job_attempts y
                WHERE x.job_id='{a}' AND y.job_id='{b}'""") == "1"
    assert event("php", "broker_reconnecting") is None
    try:
        sql(f"""SELECT GET_LOCK('estatewatch:source:vinci',0);
                CALL ew_finish('{a}', REPEAT('0',32), 'success', NULL, NULL, NULL)""")
    except RuntimeError as failure:
        assert "invalid_attempt_transition" in str(failure)
    else:
        raise AssertionError("terminal job accepted an invalid transition")
    print("C/J busy source deferred; jobs serialized; SIGTERM drained the active job through ACK", flush=True)
    stop("peer")

    # Retry-After can exceed every tier. The original is held until its persisted retry intent is safe.
    fixture("defer")
    start("python", "retry-after")
    deferred = publish("immoland")
    until(lambda: status(deferred) == "retry_scheduled", "long Retry-After persisted")
    initial = info(deferred)
    assert initial["dispatch"] == "main" and initial["category"] == "rate_limit"
    fixture()
    cli("recover-stale-jobs")
    assert history(deferred) == "failed"
    until(lambda: sql(f"SELECT UTC_TIMESTAMP(6) >= next_at FROM scrape_job_state WHERE job_id='{deferred}'") == "1",
          "Retry-After eligibility")
    cli("recover-stale-jobs")
    until(lambda: status(deferred) == "succeeded", "long Retry-After job success")
    assert history(deferred) == "failed,success"

    fixture("retry")
    short = publish("immoland")
    until(lambda: status(short) == "retry_scheduled", "short tier eligibility")
    retry = until(lambda: event("python", "job_retry_published", short), "confirmed TTL publication")
    assert retry["attempt"] == 2 and retry["routing_key"] == "scrape.python.1200"
    fixture()
    until(lambda: status(short) == "succeeded", "TTL retry success")
    assert history(short) == "failed,success"
    assert ack("python", short)["x_death"][0]["reason"] == "expired"
    assert sql(f"""SELECT TIMESTAMPDIFF(MICROSECOND, a.finished_at, b.started_at) >= 1200000
                  FROM scrape_job_attempts a JOIN scrape_job_attempts b USING(job_id)
                  WHERE a.job_id='{short}' AND a.attempt=1 AND b.attempt=2""") == "1"
    print("D confirmed 1.2 s TTL retry and scheduler-deferred 8 s Retry-After each preserved identity and succeeded", flush=True)

    fixture("retry")
    exhausted = publish("immoland")
    until(lambda: status(exhausted) == "dead_lettered" and queue_depth("python", "dead") == 1,
          "four attempts then DLQ", 70)
    assert history(exhausted) == "failed,failed,failed,failed"
    assert event("python", "job_retry_exhausted", exhausted)["attempt"] == 4
    print("E four attempts ended in DLQ", flush=True)
    fixture("permanent")
    permanent = publish("immoland")
    until(lambda: status(permanent) == "dead_lettered" and queue_depth("python", "dead") == 2, "permanent DLQ")
    assert history(permanent) == "failed"
    fixture()
    try:
        cli("replay-job", permanent)
    except RuntimeError:
        pass
    else:
        raise AssertionError("replay accepted without attestation")
    replay = json.loads(cli("replay-job", permanent, "--fix-verified"))["job_id"]
    until(lambda: status(replay) == "succeeded", "manual replay success")
    assert info(replay)["parent_job_id"] == permanent and status(permanent) == "dead_lettered"
    print("F/K permanent failure isolated once; explicit replay succeeded and retained the original", flush=True)

    fixture("blocked")
    blocked = publish("immoland")
    until(lambda: status(blocked) == "blocked", "explicit denial terminal")
    assert history(blocked) == "blocked" and queue_depth("python", "dead") == 2
    assert listing_counts() == "immoland\t1\t1\nvinci\t2\t2"
    fixture()

    # Crashes at multiple points, using the fixture-only timing hooks on the real pipeline.
    stop("python")
    for hook in ("before_claim", "after_claim", "after_run", "after_finish"):
        start("php", hook, "-e", f"ESTATEWATCH_FIXTURE_PAUSE={hook}")
        job_id = publish("vinci")
        expected = {"before_claim": "queued", "after_claim": "running", "after_run": "running", "after_finish": "succeeded"}[hook]
        until(lambda: status(job_id) == expected and state()[0] == (0, 1), hook)
        if hook == "after_claim":
            until(lambda: event("php", "job_claimed", job_id), hook)
        if hook == "after_run":
            until(lambda: event("php", "collection_finished", job_id), hook)
        stop("php", crash=True)
        if hook in {"after_claim", "after_run"}:
            result = json.loads(cli("recover-stale-jobs"))
            assert job_id in result["recovered"]
            assert job_id not in json.loads(cli("recover-stale-jobs"))["recovered"]
        start("php", "restored-" + hook)
        until(lambda: status(job_id) == "succeeded" and state()[0] == (0, 0), f"recover {hook}")
        assert history(job_id) == ("interrupted,success" if hook == "after_claim" else "success")
        stop("php")
    print("G/H crash before claim, after claim, after run and after terminal commit verified", flush=True)

    fixture("defer")
    lost = publish("immoland")
    start("python", "retry-floor", "-e", "ESTATEWATCH_FIXTURE_PAUSE=after_retry_after")
    floor = until(lambda: sql(f"SELECT IFNULL(retry_not_before, '') FROM scrape_job_attempts WHERE job_id='{lost}'"),
                  "persisted Retry-After before run")
    stop("python", crash=True)
    fixture()
    assert lost in json.loads(cli("recover-stale-jobs"))["recovered"]
    assert status(lost) == "retry_scheduled" and info(lost)["next_at"] >= floor
    until(lambda: sql(f"SELECT UTC_TIMESTAMP(6) >= next_at FROM scrape_job_state WHERE job_id='{lost}'") == "1",
          "interrupted response Retry-After eligibility")
    cli("recover-stale-jobs")
    start("python", "retry-floor-restored")
    until(lambda: status(lost) == "succeeded", "retry after interrupted rate limit")
    assert history(lost) == "interrupted,success"
    print("G interrupted rate limit preserved its previously recorded Retry-After floor", flush=True)
    stop("python")

    start("python", "ambiguous", "-e", "ESTATEWATCH_FIXTURE_PAUSE=after_dispatch")
    fixture("retry")
    ambiguous = publish("immoland")
    until(lambda: event("python", "job_retry_published", ambiguous), "retry confirmed before marker")
    assert info(ambiguous)["dispatch"] == "retry"
    stop("python", crash=True)
    fixture()
    start("python", "reconnect")
    until(lambda: status(ambiguous) == "succeeded", "ambiguous retry reconciled")
    assert history(ambiguous) == "failed,success"
    print("G retry-confirmation crash retained one failed and one successful execution attempt", flush=True)

    compose("stop", "rabbitmq")
    until(lambda: event("python", "broker_reconnecting"), "transient reconnection attempt")
    compose("up", "-d", "--wait", "--wait-timeout", "60", "rabbitmq", timeout=70)
    until(lambda: sum(e["message"] == "worker_ready" for e in events("python")) >= 2, "consumer restored")
    job = publish("immoland")
    ack("python", job)
    print("I running worker reconnected after broker restart and ACKed a new job", flush=True)
    stop("python")


def playwright():
    def snapshots():
        return sql("""SELECT l.external_id, COUNT(s.id), l.amount FROM listings l
                      JOIN listing_snapshots s ON s.listing_id=l.id WHERE l.source_code='mubawab'
                      GROUP BY l.id ORDER BY l.external_id""")

    def schedule(day):
        result = compose("run", "--rm", "--no-deps", "-T", "php", "php",
                         "tests/schedule_playwright_fixture.php", f"2026-12-{day}T17:00:00Z")
        return json.loads(result)["occurrences"][0]

    scheduled = schedule(29)
    assert scheduled["outcome"] == "created"
    assert schedule(29) == {**scheduled, "outcome": "duplicate_occurrence"}
    assert schedule(30)["outcome"] == "skipped_source_pending"
    expect_state(((0, 0), (1, 0)), "fixture schedule routes to Python")
    start("python", "playwright")
    ack("python", scheduled["job_id"])
    first = snapshots()
    assert first == "fixture-101\t1\t385500.125\nfixture-102\t1\tNULL\nfixture-103\t1\tNULL"
    first_seen = sql("SELECT first_seen_at FROM listings WHERE external_id='fixture-101'")
    replay = publish("mubawab", listings=2)
    metrics = ack("python", replay)
    assert snapshots() == first
    assert sql(f"SELECT metrics->>'$.unchanged' FROM scrape_runs WHERE id='{metrics['run_id']}'") == "2"
    republish(replay)
    until(lambda: any(row["message"] == "job_ack_sent" and row["context"].get("job_id") == replay
                      and row["context"].get("action") == "duplicate" for row in events("python")), "duplicate ACK")
    assert history(replay) == "success"
    fixture("mubawab-price")
    changed = publish("mubawab")
    ack("python", changed)
    assert "fixture-101\t2\t386500.125" in snapshots()
    assert sql("SELECT first_seen_at FROM listings WHERE external_id='fixture-101'") == first_seen
    fixture("mubawab-partial")
    partial = publish("mubawab", listings=2)
    until(lambda: status(partial) == "partial", "removed detail yields partial run")
    assert "fixture-102\t1\tNULL" in snapshots()
    assert sql("SELECT COUNT(*) FROM listings WHERE source_code='mubawab' AND record->>'$.lifecycle.status'='active'") == "3"
    assert event("python", "broker_reconnecting") is None
    fixture("mubawab-repeat")
    repeat = publish("mubawab", pages=2, listings=20)
    until(lambda: status(repeat) == "partial", "repeated page yields partial run")
    assert info(repeat)["attempts"][0]["category"] == "parsing_failure"
    fixture("mubawab-empty")
    empty = publish("mubawab")
    until(lambda: status(empty) == "dead_lettered", "existing inventory and empty results yield terminal failure")
    assert info(empty)["attempts"][0]["category"] == "unexpected_empty"
    fixture("mubawab-price")
    command("make", "scrape", "SOURCE=mubawab", "MAX_PAGES=2", "MAX_LISTINGS=20")
    assert "mubawab" in command("make", "logs", "SOURCE=mubawab")
    assert "fixture-101" in command("make", "listings")
    stop("python")

    start("python", "playwright-timeout", "-e", "PLAYWRIGHT_NAVIGATION_MS=2800")
    fixture("mubawab-timeout")
    timed = publish("mubawab")
    until(lambda: history(timed) == "failed", "browser timeout persisted")
    assert info(timed)["attempts"][0]["category"] == "connect_timeout"
    fixture("mubawab-price")
    timeout_ack = ack("python", timed)
    assert history(timed).endswith(",success")
    assert event("python", "broker_reconnecting") is None
    assert timeout_ack["x_death"][0]["reason"] == "expired"
    until(lambda: "chrome-headless" not in command("docker", "top", WORKERS["python"]),
          "Chromium process released")
    print("Playwright fixture: three inserts, replay unchanged, price snapshot, partial preserved all active rows,"
          " repeated and empty pages handled, direct CLI and scheduled Python routing verified, timeout retried via TTL and ACKed", flush=True)
    final = snapshots()
    assert final == first.replace("fixture-101\t1\t385500.125", "fixture-101\t2\t386500.125")
    print(final, flush=True)
    stop("python")


def connection_policy():
    for language in ("php", "python"):
        for suffix, expected, setting in (
            ("startup-down", 2, "RABBITMQ_PORT=1"),
            ("auth-denied", 0, "RABBITMQ_PASSWORD=incorrect-fixture-secret"),
        ):
            name = start(language, suffix, "-e", "ESTATEWATCH_BROKER_RECONNECTS=2", "-e", setting, expect_ready=False)
            until(lambda: command("docker", "inspect", "--format", "{{.State.Running}}", name) == "false",
                  f"{language} {suffix} exit")
            assert command("docker", "inspect", "--format", "{{.State.ExitCode}}", name) == "1"
            assert sum(item["message"] == "broker_reconnecting" for item in events(language)) == expected
        print(f"I {language} startup outage stopped after two reconnects and authentication refused without retry", flush=True)

    name = start("python", "grace-expired", "-e", "ESTATEWATCH_SHUTDOWN_SECONDS=1",
                 "-e", "ESTATEWATCH_FIXTURE_PAUSE=after_claim")
    job = publish("immoland")
    until(lambda: event("python", "job_claimed", job), "claim before stop deadline test")
    command("docker", "kill", "--signal", "TERM", name)
    until(lambda: command("docker", "inspect", "--format", "{{.State.Running}}", name) == "false", "grace expired")
    assert command("docker", "inspect", "--format", "{{.State.ExitCode}}", name) == "0"
    assert event("python", "job_ack_sent", job) is None and status(job) == "running"
    start("python", "grace-restored")
    until(lambda: status(job) == "succeeded", "shutdown interruption recovered")
    assert history(job) == "interrupted,success"
    stop("python")
    print("J Python grace expiry left work unacknowledged; a replacement recovered it", flush=True)


if __name__ == "__main__":
    try:
        setup()
        mode = sys.argv[1] if len(sys.argv) > 1 else "queue"
        {"queue": queue_regression, "scheduler": scheduler, "recovery": recovery, "connection": connection_policy, "playwright": playwright}[mode]()
        if mode == "recovery":
            connection_policy()
    except BaseException:
        for language in WORKERS:
            print(language, [(event["message"], event["context"].get("job_id"), event["context"].get("state"),
                              event["context"].get("type"), event["context"].get("reason"))
                             for event in events(language)[-16:]], flush=True)
        raise
    finally:
        compose("down", "-v", "--remove-orphans", timeout=60)
