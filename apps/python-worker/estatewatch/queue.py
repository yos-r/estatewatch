"""RabbitMQ delivery supervision. The parent is the sole owner of the consuming channel."""

import base64
import hashlib
import json
import logging
import os
import random
import signal
import socket
import subprocess
import sys
from datetime import UTC, datetime
from tempfile import TemporaryFile
from time import monotonic, sleep, time

import pika
from jsonschema import Draft202012Validator

from estatewatch.config import SHARED, Source, load_source
from estatewatch.job_proxies import LIVE_SOURCES
from estatewatch.lifecycle import InvalidJob, Lifecycle, Policy, fixture_pause
from estatewatch.persistence import connect

MAX_BYTES = 4096


class Jobs:
    def __init__(self) -> None:
        schema = json.loads((SHARED / "schemas/scrape-job.schema.json").read_text())
        self.validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)

    def decode(self, body: bytes, *, check_source=True) -> tuple[dict, Source | None]:
        if len(body) > MAX_BYTES:
            raise InvalidJob("message_too_large")
        try:
            job = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            raise InvalidJob("invalid_json") from None
        if (
            not self.validator.is_valid(job)
            or type(job["attempt"]) is not int
            or any(type(value) is not int for value in job["limits"].values())
        ):
            raise InvalidJob("invalid_job_contract")
        try:
            datetime.fromisoformat(job["requested_at"])
            if "scheduled_at" in job:
                datetime.fromisoformat(job["scheduled_at"])
        except ValueError:
            raise InvalidJob("invalid_job_contract") from None
        return job, self.validate_source(job) if check_source else None

    @staticmethod
    def validate_source(job):
        try:
            source = load_source(job["source_code"])
        except ValueError:
            raise InvalidJob("unsupported_source") from None
        if not source.enabled or source.implementation_status != "verified":
            raise InvalidJob("unsupported_source")
        if job["worker_language"] != source.worker_language:
            raise InvalidJob("source_worker_mismatch")
        if job["limits"]["max_pages"] > source.max_pages or job["limits"]["max_listings"] > source.max_listings:
            raise InvalidJob("limits_exceed_source_scope")
        if "proxy_pool" in job and os.getenv("ESTATEWATCH_FIXTURES") != "1":
            if source.code not in LIVE_SOURCES:
                raise InvalidJob("source_proxy_pool_unsupported")
            if job["proxy_pool"] == "local-lab":
                raise InvalidJob("fixture_proxy_pool_requires_fixture_mode")
        if os.getenv("ESTATEWATCH_FIXTURES") == "1" and source.code not in {"vinci", "immoland", "mubawab"}:
            raise InvalidJob("no_local_fixture_for_source")
        return source


def setting(name, default, minimum, maximum):
    value = int(os.getenv(name) or default)
    if not minimum <= value <= maximum:
        raise ValueError(f"invalid_{name.lower()}")
    return value


def parameters() -> pika.ConnectionParameters:
    return pika.ConnectionParameters(
        host=os.getenv("RABBITMQ_HOST") or "rabbitmq", port=setting("RABBITMQ_PORT", 5672, 1, 65535),
        virtual_host=os.getenv("RABBITMQ_VHOST") or "estatewatch",
        credentials=pika.PlainCredentials(os.getenv("RABBITMQ_USER") or "estatewatch",
                                          os.getenv("RABBITMQ_PASSWORD") or "estatewatch-queue-local"),
        heartbeat=setting("RABBITMQ_HEARTBEAT", 30, 2, 3600),
        socket_timeout=5, stack_timeout=10, blocked_connection_timeout=10,
    )


def declare(channel, policy: Policy) -> None:
    topology = policy.topology
    for name in ("exchange", "retry_exchange", "dead_exchange"):
        channel.exchange_declare(exchange=topology[name], exchange_type="direct", durable=True)
    for route in topology["queues"].values():
        name, key = route["name"], route["routing_key"]
        channel.queue_declare(queue=name, durable=True)
        channel.queue_bind(queue=name, exchange=topology["exchange"], routing_key=key)
        channel.queue_declare(queue=f"{name}.dead", durable=True)
        channel.queue_bind(queue=f"{name}.dead", exchange=topology["dead_exchange"], routing_key=key)
        for tier in policy.tiers:
            retry = f"{name}.retry.{tier}"
            channel.queue_declare(queue=retry, durable=True, arguments={
                "x-message-ttl": tier, "x-dead-letter-exchange": topology["exchange"], "x-dead-letter-routing-key": key,
            })
            channel.queue_bind(queue=retry, exchange=topology["retry_exchange"], routing_key=f"{key}.{tier}")


def timestamp(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def log(logger, event, level=logging.INFO, **context):
    logger.log(level, event, extra={"event_context": context})


def confirmed(policy, logger, kind, body, context, tier=None):
    topology = policy.topology
    key = topology["queues"]["python"]["routing_key"]
    exchange = topology[{"main": "exchange", "retry": "retry_exchange", "dead": "dead_exchange"}[kind]]
    if kind == "retry":
        key = f"{key}.{tier}"
    with pika.BlockingConnection(parameters()) as connection:
        channel = connection.channel()
        declare(channel, policy)
        channel.confirm_delivery()
        published = int(time())
        channel.basic_publish(exchange, key, json.dumps(body, default=str).encode(), mandatory=True,
                              properties=pika.BasicProperties(content_type="application/json", delivery_mode=2,
                                  message_id=context.get("job_id"), correlation_id=context.get("correlation_id"),
                                  timestamp=published))
    event = {"main": "job_published", "retry": "job_retry_published", "dead": "job_dead_lettered"}[kind]
    log(logger, event, **context, routing_key=key, dispatched_at=timestamp(datetime.fromtimestamp(published, UTC)))


def work_delivery(payload, logger, execute):
    check_queue_enabled()
    context = payload["context"]
    body = base64.b64decode(payload["body"], validate=True)
    policy = Policy()
    jobs = Jobs()
    fixture_pause("before_claim")
    try:
        if payload["size"] > MAX_BYTES:
            raise InvalidJob("message_too_large")
        job, _ = jobs.decode(body, check_source=False)
        context.update({key: job[key] for key in ("job_id", "correlation_id", "source_code", "requested_at", "attempt")})
        context.update({key: job[key] for key in ("proxy_pool", "proxy_fault") if key in job})
        if job["worker_language"] != "python" or context["routing_key"] != "scrape.python":
            raise InvalidJob("delivery_route_mismatch")
        if "scheduled_at" in job and context["published_at"] is not None:
            context["schedule_delay_ms"] = max(0, round(
                (datetime.fromisoformat(context["published_at"]) - datetime.fromisoformat(job["scheduled_at"])).total_seconds() * 1000))
        with connect() as db:
            store = Lifecycle(db, policy, logger)
            invalid = None
            source = None
            try:
                source = jobs.validate_source(job)
            except InvalidJob as failure:
                if not store.query("SELECT 1 FROM sources WHERE code = %s", (job["source_code"],)):
                    raise
                invalid = str(failure)
            result = store.work(job, context, lambda execution, owned, retry_after:
                                execute(source, job["limits"]["max_pages"], job["limits"]["max_listings"], execution, owned, retry_after),
                                invalid_source=invalid)
            if result["action"] != "wait":
                def send(command, row):
                    kind = row["dispatch"]
                    outgoing = ({"failure_category": row["category"], "failure_details": row["category"],
                                 "failed_at": row["finished_at"], "attempt_count": command["attempt"],
                                 "job_id": command["job_id"], "source_code": command["source_code"],
                                 "correlation_id": command["correlation_id"], "original_message": json.loads(row["command"])}
                                if kind == "dead" else command)
                    confirmed(policy, logger, kind, outgoing,
                              {key: command[key] for key in ("job_id", "correlation_id", "source_code", "attempt")},
                              row["tier_ms"])

                if store.dispatch(job["job_id"], send) == "dispatch_busy":
                    result = {"action": "wait", "reason": "dispatch_busy"}
        result["end_to_end_ms"] = max(0, round(
            (datetime.now(UTC) - datetime.fromisoformat(job["requested_at"])).total_seconds() * 1000))
        return {**context, **result}
    except InvalidJob as failure:
        reason = str(failure)
        confirmed(policy, logger, "dead", {
            "failure_category": "invalid_message", "failure_details": reason,
            "failed_at": timestamp(datetime.now(UTC)), "body_sha256": hashlib.sha256(body).hexdigest(),
            "x_death": context["x_death"],
        }, {key: context[key] for key in ("job_id", "correlation_id", "source_code") if key in context})
        log(logger, "job_rejected", logging.WARNING, **context, reason=reason)
        return {**context, "action": "quarantined"}


def envelope(route, consumer, method, properties, body):
    now = datetime.now(UTC)
    value = properties.timestamp
    published = datetime.fromtimestamp(value, UTC) if type(value) is int and 0 <= value <= 253402300799 else None
    deaths = (properties.headers or {}).get("x-death", [])
    deaths = [
        {"count": int(entry["count"]), "reason": entry["reason"]}
        for entry in (deaths[:8] if isinstance(deaths, list) else [])
        if isinstance(entry, dict) and isinstance(entry.get("count"), int) and not isinstance(entry["count"], bool) and entry["count"] > 0
        and entry.get("reason") in ("expired", "rejected", "maxlen", "delivery_limit")
    ]
    return {
        "body": base64.b64encode(body[:MAX_BYTES]).decode(), "size": len(body),
        "context": {"routing_key": method.routing_key, "queue": route["name"], "consumer_id": consumer,
                    "redelivered": method.redelivered, "consumed_at": timestamp(now),
                    "published_at": timestamp(published) if published else None, "x_death": deaths,
                    "queue_wait_ms": max(0, round((now - published).total_seconds() * 1000)) if published else None},
    }


class DeliveryUnsettled(RuntimeError):
    pass


def serve(connection, policy, logger, stopping):
    channel = connection.channel()
    declare(channel, policy)
    route = policy.topology["queues"]["python"]
    consumer = f"python-{socket.gethostname()}-{os.getpid()}"
    channel.basic_qos(prefetch_count=1)
    pending = child = output = None
    wake = 0.0

    def receive(_channel, method, properties, body):
        nonlocal pending
        pending = method.delivery_tag, envelope(route, consumer, method, properties, body)

    channel.basic_consume(queue=route["name"], auto_ack=False, consumer_tag=consumer, on_message_callback=receive)
    log(logger, "worker_ready", queue=route["name"], consumer_id=consumer, prefetch=1)
    try:
        while channel.is_open:
            deadline = stopping()
            if deadline is not None and (child is None or monotonic() >= deadline):
                return
            if child is not None and child.poll() is not None:
                code = child.returncode
                child = None
                output.seek(0)
                if code:
                    raise DeliveryUnsettled(f"delivery_process_exit_{code}")
                result = json.load(output)
                output.close()
                output = None
                if result["action"] == "wait":
                    wake = monotonic() + 1
                    log(logger, "job_deferred", **result)
                else:
                    channel.basic_ack(pending[0])
                    log(logger, "job_ack_sent", **result)
                    pending = None
                    if stopping() is not None:
                        return
            if pending is not None and child is None and stopping() is None and monotonic() >= wake:
                output = TemporaryFile()
                child = subprocess.Popen([sys.executable, "-m", "estatewatch", "work-delivery"],
                                         stdin=subprocess.PIPE, stdout=output)
                with child.stdin:
                    child.stdin.write(json.dumps(pending[1]).encode())
            connection.process_data_events(time_limit=0.2 if child is not None or pending is not None else 1)
            if not channel.consumer_tags:
                raise DeliveryUnsettled("consumer_cancelled")
    finally:
        if child is not None and child.poll() is None:
            log(logger, "worker_left_unsettled_delivery", logging.WARNING)
            child.terminate()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if output is not None:
            output.close()


def check_queue_enabled():
    if os.getenv("ESTATEWATCH_FIXTURES") != "1" and os.getenv("ESTATEWATCH_QUEUE_LIVE") != "1":
        raise ValueError("set ESTATEWATCH_QUEUE_LIVE=1 to allow reviewed live queue work")


def reconnect_delay(failures, jitter):
    return min(8, 0.25 * 2 ** (failures - 1)) + jitter


def consume(logger: logging.Logger) -> int:
    check_queue_enabled()
    policy = Policy()
    params = parameters()
    grace = setting("ESTATEWATCH_SHUTDOWN_SECONDS", 45, 1, 300)
    limit = setting("ESTATEWATCH_BROKER_RECONNECTS", 8, 0, 30)
    deadline = None

    def stop(_signal, _frame):
        nonlocal deadline
        if deadline is None:
            deadline = monotonic() + grace

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    failures = 0
    while deadline is None:
        opened = monotonic()
        try:
            with pika.BlockingConnection(params) as connection:
                serve(connection, policy, logger, lambda: deadline)
            if deadline is not None:
                break
            raise DeliveryUnsettled("consumer_session_ended")
        except (pika.exceptions.AMQPError, OSError, DeliveryUnsettled) as failure:
            if deadline is not None:
                break
            permanent = isinstance(failure, (
                pika.exceptions.ProbableAuthenticationError, pika.exceptions.ProbableAccessDeniedError,
                pika.exceptions.ChannelClosedByBroker,
            )) or (isinstance(failure, pika.exceptions.ConnectionClosedByBroker)
                   and failure.reply_code not in {320, 541})
            if monotonic() - opened > 30:
                failures = 0
            failures += 1
            if permanent or failures > limit:
                log(logger, "broker_operation_failed", logging.ERROR, type=type(failure).__name__, attempts=failures)
                return 1
            delay = reconnect_delay(failures, random.uniform(0, 0.25))
            log(logger, "broker_reconnecting", logging.WARNING, attempt=failures, delay_ms=round(delay * 1000), type=type(failure).__name__)
            wait_until = monotonic() + delay
            while deadline is None and monotonic() < wait_until:
                sleep(min(0.2, max(0, wait_until - monotonic())))
    log(logger, "worker_shutdown")
    return 0
