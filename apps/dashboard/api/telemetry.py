from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

from listings import MISSING, PRICE_CHANGES, PRICE_DIFF
from operations import schedule_rows
from store import (COUNT_KEYS, RUN_CATEGORY, RUN_CORRELATION, RUN_JOB, RUN_SELECT, SOURCES, TECHNOLOGY,
                   artifact_names, category, clean_metrics, clean_run, metric, page, rows)


def window(hours, column):
    if hours == 0:
        return [], []
    return [f"{column} >= %s"], [datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=hours)]


def event(row):
    clean_run(row)
    row["worker_language"] = SOURCES[row["source_code"]]["worker_language"]
    code = row["category"]
    suffix = f" ({code.replace('_', ' ')})" if code else ""
    row["message"] = f"Collection {row['status']}{suffix}."
    return row


# Attempts without a persisted scrape run still provide useful interruption/failure events.
ATTEMPT_EVENT_TABLE = """(
    SELECT id, source_code, started_at, finished_at, status, metrics FROM scrape_runs
    UNION ALL
    SELECT a.run_id, j.source_code, a.started_at, a.finished_at, a.outcome, JSON_OBJECT()
    FROM scrape_job_attempts a JOIN scrape_jobs j ON j.id = a.job_id
    LEFT JOIN scrape_runs completed ON completed.id = a.run_id
    WHERE completed.id IS NULL AND a.outcome <> 'running'
) r LEFT JOIN scrape_job_attempts a ON a.run_id = r.id LEFT JOIN scrape_jobs j ON j.id = a.job_id"""


def logs(conn, filters):
    clauses, args = window(filters.hours, "r.started_at")
    for column, value in [("r.source_code", filters.source), (RUN_JOB, filters.job_id),
                          (RUN_CORRELATION, filters.correlation_id), (RUN_CATEGORY, filters.category)]:
        if value is not None:
            clauses.append(f"{column} = %s")
            args.append(value)
    if filters.language:
        codes = [code for code, source in SOURCES.items() if source["worker_language"] == filters.language]
        clauses.append("r.source_code IN (" + ",".join(["%s"] * len(codes)) + ")")
        args.extend(codes)
    if filters.severity:
        clauses.append({"info": "r.status = 'success'", "warning": "r.status = 'partial'",
                        "error": "r.status NOT IN ('success', 'partial')"}[filters.severity])
    if filters.http_status:
        clauses.append("JSON_CONTAINS_PATH(r.metrics, 'one', %s)")
        args.append(f'$.statuses."{filters.http_status}"')
    if filters.quality == "unexpected_empty":
        clauses.append("JSON_CONTAINS(r.metrics, JSON_QUOTE('unexpected_empty'), '$.quality_warnings')")
    elif filters.quality:
        clauses.append(metric(filters.quality) + " > 0")
    result = page(conn, select=RUN_SELECT, table=ATTEMPT_EVENT_TABLE, filters=clauses, args=args,
                  order="r.started_at DESC, r.id DESC", limit=filters.limit, offset=filters.offset)
    result["items"] = [event(row) for row in result["items"]]
    return result


def sources(conn, hours):
    scope, args = window(hours, "r.started_at")
    where = " WHERE " + " AND ".join(scope) if scope else ""
    grouped = rows(conn, """
        SELECT r.source_code, AVG(r.status = 'success') * 100 AS success_rate,
        AVG(TIMESTAMPDIFF(MICROSECOND, r.started_at, r.finished_at) / 1000) AS average_duration_ms
        FROM scrape_runs r""" + where + " GROUP BY r.source_code", args)
    aggregates = {row["source_code"]: row for row in grouped}
    totals = {row["source_code"]: row["total"] for row in rows(conn,
              "SELECT source_code, COUNT(*) AS total FROM listings GROUP BY source_code")}
    last_success = {row["source_code"]: row["at"] for row in rows(conn, """SELECT source_code,
        MAX(finished_at) AS at FROM scrape_runs WHERE status = 'success' GROUP BY source_code""")}
    durations = {code: [] for code in SOURCES}
    latest = {}
    for row in rows(conn, """
        SELECT source_code, started_at, status, duration_ms, position FROM (
            SELECT source_code, started_at, status, TIMESTAMPDIFF(MICROSECOND, started_at, finished_at) DIV 1000 AS duration_ms,
            ROW_NUMBER() OVER (PARTITION BY source_code ORDER BY started_at DESC, id DESC) AS position
            FROM scrape_runs
        ) ranked WHERE position <= 8 ORDER BY source_code, position DESC"""):
        durations[row["source_code"]].append(row["duration_ms"])
        latest[row["source_code"]] = row
    failures = rows(conn, f"""SELECT ranked.* FROM (
        SELECT {RUN_SELECT}, ROW_NUMBER() OVER (PARTITION BY r.source_code ORDER BY r.started_at DESC, r.id DESC) AS position
        FROM {ATTEMPT_EVENT_TABLE} WHERE r.status IN ('failed', 'blocked', 'partial', 'interrupted')
        {" AND " + " AND ".join(scope) if scope else ""}
        ) ranked WHERE position <= 3 ORDER BY started_at DESC""", args)
    errors = {code: [] for code in SOURCES}
    for row in failures:
        errors[row["source_code"]].append(event(row))
    schedules = schedule_rows(conn)
    return [{**source, "technology": TECHNOLOGY[code], "listing_count": totals.get(code, 0),
             "last_success_at": last_success.get(code), "last_run_at": latest.get(code, {}).get("started_at"),
             "last_status": latest.get(code, {}).get("status"), "last_duration_ms": latest.get(code, {}).get("duration_ms"),
             "success_rate": aggregates.get(code, {}).get("success_rate"),
             "average_duration_ms": aggregates.get(code, {}).get("average_duration_ms"),
             "recent_durations_ms": durations[code], "schedule": schedules[code], "recent_errors": errors[code]} for code, source in SOURCES.items()]


def overview(conn, hours):
    scope, args = window(hours, "r.started_at")
    where = " WHERE " + " AND ".join(scope) if scope else ""
    stats = rows(conn, f"""SELECT COALESCE(SUM(r.status = 'success'), 0) AS success,
        COALESCE(SUM(r.status = 'partial'), 0) AS partial, COALESCE(SUM(r.status = 'failed'), 0) AS failed,
        COALESCE(SUM(r.status = 'blocked'), 0) AS blocked,
        SUM({metric('inserted')}) AS inserted, SUM({metric('updated')}) AS updated,
        AVG(TIMESTAMPDIFF(MICROSECOND, r.started_at, r.finished_at) / 1000) AS avg_duration_ms
        FROM scrape_runs r{where}""", args)[0]
    jobs = {row["state"]: row["total"] for row in rows(conn, """SELECT state, COUNT(*) AS total
        FROM scrape_job_state GROUP BY state""")}
    bucket = ("TIMESTAMP(DATE(r.started_at), MAKETIME(HOUR(r.started_at), 0, 0))" if hours == 24
              else "TIMESTAMP(DATE(r.started_at))" if hours else
              "TIMESTAMP(DATE_SUB(DATE(r.started_at), INTERVAL WEEKDAY(r.started_at) DAY))")
    activity = rows(conn, f"""SELECT {bucket} AS bucket, COUNT(*) AS runs,
        SUM({metric('inserted')}) AS inserted, SUM({metric('updated')}) AS updated
        FROM scrape_runs r{where} GROUP BY bucket ORDER BY bucket DESC LIMIT 180""", args)
    failures = rows(conn, f"""SELECT {RUN_SELECT} FROM {ATTEMPT_EVENT_TABLE}
        WHERE r.status NOT IN ('success', 'running') {" AND " + " AND ".join(scope) if scope else ""}
        ORDER BY r.started_at DESC, r.id DESC LIMIT 8""", args)
    return {**stats, "observed_at": datetime.now(UTC), "total_listings": rows(conn, "SELECT COUNT(*) AS total FROM listings")[0]["total"],
            "queued": jobs.get("queued", 0), "running": jobs.get("running", 0),
            "retry_scheduled": jobs.get("retry_scheduled", 0), "dead_lettered": jobs.get("dead_lettered", 0),
            "activity": list(reversed(activity)), "failures": [event(row) for row in failures], "sources": sources(conn, hours)}


JOB_TABLE = "scrape_jobs j LEFT JOIN scrape_job_state s ON s.job_id = j.id"
JOB_SELECT = """j.id, j.source_code, j.worker_language, j.correlation_id, j.requested_at,
    COALESCE(s.state, 'legacy') AS state, s.attempt, s.max_attempts, s.category, s.scheduled_at, s.published_at,
    s.consumed_at, s.started_at, s.finished_at, s.next_at, s.dispatch, s.parent_job_id,
    JSON_VALUE(j.command, '$.trigger') AS `trigger`, JSON_VALUE(j.command, '$.proxy_pool') AS proxy_pool,
    JSON_VALUE(j.command, '$.proxy_fault') AS proxy_fault"""
ATTEMPT_STATS = ", ".join(f"SUM({metric(key)}) AS {key}" for key in COUNT_KEYS)


def decorate_jobs(conn, jobs):
    if not jobs:
        return jobs
    placeholders = ",".join(["%s"] * len(jobs))
    ids = tuple(row["id"] for row in jobs)
    attempts = rows(conn, f"""SELECT a.job_id, COUNT(*) AS attempts,
        SUM(TIMESTAMPDIFF(MICROSECOND, a.started_at,
            COALESCE(a.finished_at, UTC_TIMESTAMP(6)))) DIV 1000 AS execution_ms,
        MAX(IF(a.attempt = 1, {metric('queue_wait_ms')}, NULL)) AS queue_wait_ms,
        {ATTEMPT_STATS} FROM scrape_job_attempts a LEFT JOIN scrape_runs r ON r.id = a.run_id
        WHERE a.job_id IN ({placeholders}) GROUP BY a.job_id""", ids)
    by_job = {row["job_id"]: row for row in attempts}
    for job in jobs:
        stats = by_job.get(job["id"], {})
        job["attempts"] = stats.get("attempts", 0)
        job["execution_ms"] = stats.get("execution_ms")
        job["queue_wait_ms"] = stats.get("queue_wait_ms")
        if job["queue_wait_ms"] is None and job["attempt"] == 1 and job["consumed_at"] and job["published_at"]:
            delta = (job["consumed_at"] - job["published_at"]).total_seconds()
            if delta >= 0:
                job["queue_wait_ms"] = round(delta * 1000)
        for key in COUNT_KEYS:
            job[key] = stats.get(key)
        job["category"] = category(job["category"])
        job["retry_scheduled"] = job["state"] == "retry_scheduled"
        job["publication_pending"] = job["dispatch"] is not None
        job["replay_eligible"] = job["state"] == "dead_lettered" and not job["publication_pending"]
    return jobs


def jobs(conn, filters):
    clauses, args = window(filters.hours, "j.requested_at")
    if filters.source is not None:
        clauses.append("j.source_code = %s")
        args.append(filters.source)
    if filters.state == "legacy":
        clauses.append("s.state IS NULL")
    elif filters.state:
        clauses.append("s.state = %s")
        args.append(filters.state)
    result = page(conn, select=JOB_SELECT, table=JOB_TABLE, filters=clauses, args=args,
                  order="j.requested_at DESC, j.id DESC", limit=filters.limit, offset=filters.offset)
    decorate_jobs(conn, result["items"])
    return result


def job(conn, job_id):
    result = rows(conn, f"SELECT {JOB_SELECT} FROM {JOB_TABLE} WHERE j.id = %s", (job_id,))
    if not result:
        raise HTTPException(404, "Job not found")
    selected = decorate_jobs(conn, result)[0]
    attempts = rows(conn, """SELECT a.attempt, a.run_id, a.started_at, a.finished_at, a.outcome, a.category,
        a.retry_not_before, r.metrics FROM scrape_job_attempts a LEFT JOIN scrape_runs r ON r.id = a.run_id
        WHERE a.job_id = %s ORDER BY a.attempt""", (job_id,))
    for item in attempts:
        item["category"] = category(item["category"])
        item["metrics"] = clean_metrics(item["metrics"])
        item["artifacts"] = artifact_names(selected["source_code"], item["run_id"])
    return {**selected, "attempts_detail": attempts}


def quality(conn, hours):
    missing = ", ".join(f"SUM({field} IS NULL) * 100.0 / COUNT(*) AS {key}" for key, field in MISSING.items())
    inventory = {row["source_code"]: row for row in rows(conn, f"""SELECT l.source_code, COUNT(*) AS total,
        MAX(l.last_seen_at) AS last_seen_at, {missing} FROM listings l GROUP BY l.source_code""")}
    scope, args = window(hours, "r.started_at")
    where = " WHERE " + " AND ".join(scope) if scope else ""
    stats = {row["source_code"]: row for row in rows(conn, f"""SELECT r.source_code, SUM({metric('rejected')}) AS rejected,
        SUM({metric('duplicates')}) AS duplicates, SUM({metric('validation_failures')}) AS validation_failures,
        SUM({metric('validation_failures')}) * 100.0 /
            NULLIF(SUM(IF({metric('validation_failures')} IS NOT NULL, {metric('parsed')}, NULL)), 0) AS validation_failure_rate,
        SUM(JSON_CONTAINS(r.metrics, JSON_QUOTE('unexpected_empty'), '$.quality_warnings')) AS unexpected_empty
        FROM scrape_runs r{where} GROUP BY r.source_code""", args)}
    snapshot_scope, snapshot_args = window(hours, "changes.seen_at")
    changes = {row["source_code"]: row["total"] for row in rows(conn, f"""SELECT l.source_code, COUNT(*) AS total
        FROM ({PRICE_CHANGES}) changes JOIN listings l ON l.id = changes.listing_id WHERE {PRICE_DIFF}
        {" AND " + " AND ".join(snapshot_scope) if snapshot_scope else ""}
        GROUP BY l.source_code""", snapshot_args)}
    return {"sources": [{"source_code": code, "total": inventory.get(code, {}).get("total", 0),
                         "last_seen_at": inventory.get(code, {}).get("last_seen_at"),
                         "missing_percent": {key: inventory.get(code, {}).get(key) for key in MISSING},
                         "rejected": None, "duplicates": None, "validation_failures": None,
                         "validation_failure_rate": None, "unexpected_empty": None,
                         **stats.get(code, {}), "price_changes": changes.get(code, 0)} for code in SOURCES]}
