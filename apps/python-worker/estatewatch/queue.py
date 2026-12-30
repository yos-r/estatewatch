"""A blocking AMQP consumer for validated EstateWatch scrape commands."""

import json
import logging
import os
import socket
from collections.abc import Callable
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

import pika
from jsonschema import Draft202012Validator

from estatewatch.config import SHARED, Source, load_source
from estatewatch.persistence import connect

MAX_BYTES = 4096


class InvalidJob(ValueError):
    pass


class Jobs:
    def __init__(self) -> None:
        schema = json.loads((SHARED / "schemas/scrape-job.schema.json").read_text())
        self.validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)

    def decode(self, body: bytes) -> tuple[dict, Source]:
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
            # Enforce a real calendar date as well as the schema's UTC shape.
            datetime.fromisoformat(job["requested_at"])
        except ValueError:
            raise InvalidJob("invalid_job_contract") from None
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
        if os.getenv("ESTATEWATCH_FIXTURES") == "1" and source.code not in {"vinci", "immoland"}:
            raise InvalidJob("no_local_fixture_for_source")
        return job, source

    @staticmethod
    def record(job: dict) -> None:
        requested = datetime.fromisoformat(job["requested_at"]).replace(tzinfo=None)
        with connect() as db, db.cursor() as cursor:
            cursor.execute(
                """INSERT INTO scrape_jobs (id, correlation_id, source_code, worker_language, requested_at, command)
                   VALUES (%s, %s, %s, %s, %s, %s) ON DUPLICATE KEY UPDATE id = id""",
                (job["job_id"], job["correlation_id"], job["source_code"], job["worker_language"], requested, json.dumps(job)),
            )
            cursor.execute("SELECT command FROM scrape_jobs WHERE id = %s", (job["job_id"],))
            if json.loads(cursor.fetchone()["command"]) != job:
                raise InvalidJob("job_id_conflict")


def parameters() -> pika.ConnectionParameters:
    port = int(os.getenv("RABBITMQ_PORT") or 5672)
    heartbeat = int(os.getenv("RABBITMQ_HEARTBEAT") or 900)
    if not 1 <= port <= 65535 or not 1 <= heartbeat <= 3600:
        raise ValueError("invalid_broker_settings")
    return pika.ConnectionParameters(
        host=os.getenv("RABBITMQ_HOST") or "rabbitmq", port=port,
        virtual_host=os.getenv("RABBITMQ_VHOST") or "estatewatch",
        credentials=pika.PlainCredentials(os.getenv("RABBITMQ_USER") or "estatewatch",
                                          os.getenv("RABBITMQ_PASSWORD") or "estatewatch-queue-local"),
        heartbeat=heartbeat, socket_timeout=5, stack_timeout=10, blocked_connection_timeout=10,
    )


def declare(channel, topology: dict) -> None:
    channel.exchange_declare(exchange=topology["exchange"], exchange_type="direct", durable=True)
    for route in topology["queues"].values():
        channel.queue_declare(queue=route["name"], durable=True)
        channel.queue_bind(queue=route["name"], exchange=topology["exchange"], routing_key=route["routing_key"])


def timestamp(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def delivery_handler(jobs: Jobs, route: dict, consumer: str, execute: Callable, logger: logging.Logger) -> Callable:
    def delivery(channel, method, properties, body: bytes) -> None:
        consumed = datetime.now(UTC)
        context = {
            "queue": route["name"], "routing_key": route["routing_key"], "consumer_id": consumer,
            "redelivered": method.redelivered,
        }

        def log(level: int, event: str, **fields: object) -> None:
            logger.log(level, event, extra={"event_context": {**context, **fields}})

        try:
            job, source = jobs.decode(body)
            if job["worker_language"] != "python" or method.routing_key != route["routing_key"]:
                raise InvalidJob("delivery_route_mismatch")
            published = None
            if type(properties.timestamp) is int and 0 <= properties.timestamp <= 253402300799:
                published = datetime.fromtimestamp(properties.timestamp, UTC)
            context.update(
                job_id=job["job_id"], correlation_id=job["correlation_id"], source_code=job["source_code"],
                run_id=uuid4().hex, attempt=job["attempt"], requested_at=job["requested_at"],
                consumed_at=timestamp(consumed), published_at=timestamp(published) if published else None,
                queue_wait_ms=max(0, round((consumed - published).total_seconds() * 1000)) if published else None,
            )
            jobs.record(job)
            clock = monotonic()
            result = execute(source, job["limits"]["max_pages"], job["limits"]["max_listings"], context)
        except InvalidJob as failure:
            log(logging.WARNING, "job_rejected", reason=str(failure))
            channel.basic_reject(method.delivery_tag, requeue=False)
            return
        except Exception as failure:
            log(logging.ERROR, "job_processing_failed", type=type(failure).__name__, outcome="nack_without_requeue")
            channel.basic_nack(method.delivery_tag, requeue=False)
            return

        timings = {
            "outcome": result["status"], "failure_category": result["failure_category"],
            "execution_ms": round((monotonic() - clock) * 1000),
            "end_to_end_ms": max(0, round((datetime.now(UTC) - datetime.fromisoformat(job["requested_at"])).total_seconds() * 1000)),
        }
        if result["failure_category"] in {"database_failure", "unexpected_failure"}:
            log(logging.ERROR, "job_processing_failed", **timings, settlement="nack_without_requeue")
            channel.basic_nack(method.delivery_tag, requeue=False)
            return
        channel.basic_ack(method.delivery_tag)
        log(logging.INFO, "job_ack_sent", **timings)

    return delivery


def consume(logger: logging.Logger, execute: Callable) -> int:
    if os.getenv("ESTATEWATCH_FIXTURES") != "1" and os.getenv("ESTATEWATCH_QUEUE_LIVE") != "1":
        raise ValueError("set ESTATEWATCH_QUEUE_LIVE=1 to allow reviewed live queue work")
    topology = json.loads((SHARED / "source-configs/queue-topology.json").read_text())
    route = topology["queues"]["python"]
    consumer = f"python-{socket.gethostname()}-{os.getpid()}"
    jobs = Jobs()
    connection = None
    try:
        connection = pika.BlockingConnection(parameters())
        channel = connection.channel()
        declare(channel, topology)
        channel.basic_qos(prefetch_count=1)
        channel.basic_consume(
            queue=route["name"], auto_ack=False, consumer_tag=consumer,
            on_message_callback=delivery_handler(jobs, route, consumer, execute, logger),
        )
        logger.info("worker_ready", extra={"event_context": {"queue": route["name"], "consumer_id": consumer, "prefetch": 1}})
        channel.start_consuming()
    except KeyboardInterrupt:
        return 0
    except (pika.exceptions.AMQPError, OSError) as failure:
        logger.error("broker_operation_failed", extra={"event_context": {
            "type": type(failure).__name__, "connected": connection is not None,
        }})
        return 1
    finally:
        if connection is not None and connection.is_open:
            try:
                connection.close()
            except (pika.exceptions.AMQPError, OSError) as failure:
                logger.warning("broker_cleanup_failed", extra={"event_context": {"type": type(failure).__name__}})
    return 0
