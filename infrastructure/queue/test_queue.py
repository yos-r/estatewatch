#!/usr/bin/env python3
"""Bounded integration scenarios in a disposable, fixture-only Compose project."""

import base64
import json
import os
from pathlib import Path
import subprocess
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
    "RABBITMQ_VHOST": "queue-lab", "RABBITMQ_MANAGEMENT_PORT": PORT, "RABBITMQ_HEARTBEAT": "900",
}
WORKERS = {}


def command(*args, timeout=35, stdin=None):
    result = subprocess.run(args, cwd=ROOT, env=ENV, capture_output=True, text=True, timeout=timeout, input=stdin)
    if result.returncode:
        raise RuntimeError(f"{' '.join(args[:5])} exited {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout.strip()


def compose(*args, **kwargs):
    return command("docker", "compose", "--profile", "queue", *args, **kwargs)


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


def publish(source, listings=1):
    output = command("make", "publish", f"SOURCE={source}", "MAX_PAGES=1", f"MAX_LISTINGS={listings}")
    result = json.loads(output.splitlines()[-1])
    assert result["outcome"] == "confirmed_and_routed", result
    return result["job_id"]


def start(language, suffix, *env):
    name = f"{PROJECT}-{language}-{suffix}"
    executable = ("php", "bin/estatewatch") if language == "php" else ("python", "-m", "estatewatch")
    compose("run", "--no-deps", "-T", "-d", "--name", name, *env, language, *executable, "consume")
    WORKERS[language] = name
    until(lambda: any(row.get("queue", {}).get("name") == f"estatewatch.scrape.{language}"
                      for row in api("consumers")), f"{language} subscription")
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
    result = until(lambda: event(language, "job_ack_sent", job_id), f"{language} ACK {job_id}")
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


def run():
    print(f"Fixture project {PROJECT}, management http://127.0.0.1:{PORT}", flush=True)
    compose("build", "php", "python", timeout=420)
    compose("up", "-d", "--wait", "--wait-timeout", "90", "mysql", "rabbitmq", "queue-fixtures", timeout=100)
    print(compose("exec", "-T", "rabbitmq", "uname", "-m"), api("overview")["rabbitmq_version"], flush=True)
    compose("run", "--rm", "--no-deps", "-T", "php", "php", "bin/estatewatch", "migrate")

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
    retried = ack("php", crash_job)
    assert retried["redelivered"] is True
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
    until(lambda: sum(entry["message"] == "job_ack_sent" and entry["context"]["job_id"] == python
                      for entry in events("python")) == 2, "repeated job executed and acknowledged")
    assert sql(f"SELECT COUNT(*) FROM scrape_runs WHERE JSON_UNQUOTE(JSON_EXTRACT(metrics, '$.job_id'))='{python}'") == "2"
    assert sql(f"SELECT COUNT(*) FROM scrape_jobs WHERE id='{python}'") == "1"
    print("Duplicate publication kept one job row and two run rows for the same job ID", flush=True)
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

    stop("python")
    start("python", "db-failure", "-e", "DB_HOST=queue-fixtures")
    failed = publish("immoland")
    negative = until(lambda: event("python", "job_processing_failed", failed), "NACK following database connection failure")
    assert negative["outcome"] == "nack_without_requeue"
    assert event("python", "job_ack_sent", failed) is None
    expect_state(((0, 0), (0, 0)), "F database failure NACKed without requeue")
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


if __name__ == "__main__":
    try:
        run()
    except BaseException:
        for language in WORKERS:
            print(language, events(language)[-12:], flush=True)
        raise
    finally:
        compose("down", "-v", "--remove-orphans", timeout=60)
