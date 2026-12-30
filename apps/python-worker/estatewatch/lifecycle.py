"""MySQL session ownership and the shared job state transitions."""

import json
import logging
import os
import re
from datetime import datetime
from math import ceil
from time import monotonic, sleep
from uuid import uuid4

from estatewatch.config import SHARED
from estatewatch.persistence import PersistenceError

TRANSIENT_DB = {1040, 1042, 1053, 1205, 1213, 2002, 2003, 2006, 2013}


class InvalidJob(ValueError):
    pass


class Policy:
    def __init__(self):
        self.topology = json.loads((SHARED / "source-configs/queue-topology.json").read_text())
        custom = os.getenv("ESTATEWATCH_RETRY_MS")
        self.tiers = [int(value) if value.isascii() and value.isdigit() else 0
                      for value in custom.split(",")] if custom else self.topology["retry_ms"]
        if len(self.tiers) != 3 or not 100 <= self.tiers[0] < self.tiers[1] < self.tiers[2] <= 86_400_000:
            raise ValueError("invalid_retry_tiers")

    def delay(self, result, attempt):
        retry_after = result.get("retry_after_seconds", 0)
        if (result["status"] not in {"failed", "interrupted"}
                or result.get("failure_category") not in self.topology["retryable"]
                or attempt > len(self.tiers) or retry_after >= 1_000_000_000):
            return None, None
        minimum = max(self.tiers[attempt - 1], ceil(1000 * retry_after))
        tier = next((tier for tier in self.tiers if tier >= minimum), None)
        return tier or minimum, tier


def safe_category(value):
    if value in {"selenium_unavailable", "webdriver_transport_failure"}:
        return "browser_unavailable"
    if value is None or re.fullmatch(r"[a-z_]{1,64}", value):
        return value
    return "unexpected_failure"


def db_category(code):
    return "database_unavailable" if code in TRANSIENT_DB else "database_failure"


def fixture_pause(point):
    if os.getenv("ESTATEWATCH_FIXTURES") == "1" and os.getenv("ESTATEWATCH_FIXTURE_PAUSE") == point:
        sleep(30)


class Lifecycle:
    def __init__(self, db, policy, logger):
        self.db = db
        self.policy = policy
        self.logger = logger

    def query(self, sql, arguments=()):
        with self.db.cursor() as cursor:
            cursor.execute(sql, arguments)
            return cursor.fetchone() if cursor.description else None

    def emit(self, event, **context):
        self.logger.info(event, extra={"event_context": context})

    def lock(self, name):
        return self.query("SELECT GET_LOCK(%s, 0) AS acquired", (name,))["acquired"] == 1

    def unlock(self, name):
        self.query("SELECT RELEASE_LOCK(%s)", (name,))

    def register(self, job):
        self.db.begin()
        try:
            jid = job["job_id"]
            existing = self.query("SELECT command FROM scrape_jobs WHERE id = %s FOR UPDATE", (jid,))
            if existing is None:
                if job["attempt"] != 1:
                    raise InvalidJob("unknown_retry_job")
                self.query(
                    """INSERT INTO scrape_jobs (id, correlation_id, source_code, worker_language, requested_at, command)
                    VALUES (%s, %s, %s, %s, %s, %s)""",
                    (jid, job["correlation_id"], job["source_code"], job["worker_language"],
                     self.sql_time(job["requested_at"]), json.dumps(job)),
                )
            else:
                original = json.loads(existing["command"])
                ignored = {"attempt", "schema_version"}
                if ({k: v for k, v in original.items() if k not in ignored}
                        != {k: v for k, v in job.items() if k not in ignored}):
                    raise InvalidJob("job_id_conflict")
            if not self.query("SELECT 1 FROM scrape_job_state WHERE job_id = %s", (jid,)):
                state = "queued"
                if existing:
                    latest = self.query(
                        """SELECT status FROM scrape_runs WHERE source_code = %s AND metrics->>'$.job_id' = %s
                           ORDER BY finished_at DESC LIMIT 1""", (job["source_code"], jid),
                    )
                    if latest:
                        state = {"success": "succeeded", "failed": "dead_lettered"}.get(latest["status"], latest["status"])
                self.query(
                    """INSERT INTO scrape_job_state (job_id, state, parent_job_id, scheduled_at)
                       VALUES (%s, %s, %s, %s)""",
                    (jid, state, job.get("replay_of"), self.sql_time(job["scheduled_at"]) if "scheduled_at" in job else None),
                )
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def work(self, job, context, execute, invalid_source=None):
        source_lock = f"estatewatch:source:{job['source_code']}"
        if not self.lock(source_lock):
            return {"action": "wait", "reason": "source_busy"}
        try:
            self.register(job)
            token = uuid4().hex
            jid = job["job_id"]
            claim = self.query("CALL ew_claim(%s, %s, %s, %s)", (jid, job["attempt"], token, context["consumer_id"]))
            if claim["action"] == "recover":
                metrics = self.query("SELECT metrics FROM scrape_runs WHERE id = %s", (claim["run_id"],))
                result = (json.loads(metrics["metrics"]) if metrics else
                          {"status": "interrupted", "failure_category": "interrupted"})
                state = self.finish(jid, claim["attempt"], claim["run_id"], result)
                self.emit("job_recovered", job_id=jid, state=state, outcome=result["status"], run_id=claim["run_id"])
                return {"action": "duplicate"}
            if claim["action"] != "execute":
                return claim
            attempt = claim["attempt"]
            context = {**context, "run_id": token, "attempt": attempt}
            self.emit("job_claimed", **context)
            fixture_pause("after_claim")
            clock = monotonic()
            try:
                result = ({"status": "failed", "failure_category": invalid_source} if invalid_source
                          else execute(context, self.db, lambda delay: self.record_retry_after(token, delay)))
            except PersistenceError as failure:
                result = {"status": "failed", "failure_category": db_category(failure.code)}
            except ValueError:
                result = {"status": "failed", "failure_category": "invalid_configuration"}
            except Exception as failure:
                self.logger.error("job_execution_exception", extra={"event_context": {**context, "type": type(failure).__name__}})
                result = {"status": "failed", "failure_category": "unexpected_failure"}
            fixture_pause("after_run")
            state = self.finish(jid, attempt, token, result)
            fixture_pause("after_finish")
            return {"action": "complete", "state": state, "run_id": token, "outcome": result["status"],
                    "execution_ms": round((monotonic() - clock) * 1000)}
        finally:
            self.unlock(source_lock)

    def finish(self, jid, attempt, token, result):
        category = safe_category(result.get("failure_category"))
        recorded = self.query(
            """SELECT TIMESTAMPDIFF(MICROSECOND, UTC_TIMESTAMP(6), retry_not_before) AS remaining
               FROM scrape_job_attempts WHERE run_id = %s""", (token,),
        )
        retry_after = max(result.get("retry_after_seconds", 0), (recorded["remaining"] or 0) / 1_000_000)
        delay, tier = self.policy.delay({**result, "failure_category": category, "retry_after_seconds": retry_after}, attempt)
        row = self.query("CALL ew_finish(%s, %s, %s, %s, %s, %s)",
                         (jid, token, result["status"], category, delay, tier))
        self.emit("job_attempt_finished", job_id=jid, attempt=attempt, run_id=token,
                  status=result["status"], category=category, state=row["state"])
        if (row["state"] == "dead_lettered" and attempt > len(self.policy.tiers)
                and category in self.policy.topology["retryable"]):
            self.emit("job_retry_exhausted", job_id=jid, attempt=attempt, run_id=token, category=category)
        return row["state"]

    def record_retry_after(self, token, seconds):
        self.query(
            """UPDATE scrape_job_attempts SET retry_not_before =
               GREATEST(COALESCE(retry_not_before, UTC_TIMESTAMP(6)), TIMESTAMPADD(MICROSECOND, %s, UTC_TIMESTAMP(6)))
               WHERE run_id = %s AND outcome = 'running'""", (ceil(seconds * 1_000_000), token),
        )
        fixture_pause("after_retry_after")

    def dispatch(self, jid, send):
        lock = f"estatewatch:dispatch:{jid}"
        if not self.lock(lock):
            return "dispatch_busy"
        try:
            row = self.query(
                """SELECT j.command, s.*, UTC_TIMESTAMP(6) >= s.next_at AS due
                   FROM scrape_job_state s JOIN scrape_jobs j ON j.id = s.job_id WHERE s.job_id = %s""", (jid,),
            )
            if not row or row["dispatch"] is None:
                return "already_dispatched"
            if row["dispatch"] == "main" and row["next_at"] is not None and not row["due"]:
                return "deferred_until_due"
            job = json.loads(row["command"])
            job["attempt"] = row["attempt"]
            if job["attempt"] > 1:
                job["schema_version"] = "1.1"
            fixture_pause("before_dispatch")
            send(job, row)
            fixture_pause("after_dispatch")
            self.query(
                """UPDATE scrape_job_state SET dispatch = NULL, tier_ms = NULL, published_at = UTC_TIMESTAMP(6),
                   state = IF(state = 'created', 'queued', state)
                   WHERE job_id = %s AND attempt = %s AND (dispatch = %s OR dispatch IS NULL)""",
                (jid, row["attempt"], row["dispatch"]),
            )
            return "confirmed_and_routed"
        finally:
            self.unlock(lock)

    @staticmethod
    def sql_time(value):
        return datetime.fromisoformat(value).replace(tzinfo=None)
