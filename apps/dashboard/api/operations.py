"""Adapters for the existing PHP producer, cron evaluator and local services."""
import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic
from urllib.parse import quote

import httpx
from fastapi import HTTPException

from store import SOURCES, TOPOLOGY, execute, identifier, rows

PHP = "/usr/local/bin/php"
CLI = "/app/apps/php-worker/bin/estatewatch"


def publish(args, env=None):
    try:
        result = subprocess.run([PHP, CLI, *args], env=env, capture_output=True, timeout=24, check=False)
        value = json.loads(result.stdout)
        if identifier(value.get("job_id"), 36):
            return value
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        pass
    raise HTTPException(503, "Publication was not confirmed. Check Jobs for a recorded dispatch before submitting again.")


def check_limits(source, pages, listings):
    if pages > source["max_pages"] or listings > source["max_listings"]:
        raise HTTPException(422, "Collection limits exceed the source registry caps")
    if not source["enabled"] or source["implementation_status"] != "verified":
        raise HTTPException(409, "Source is not enabled and verified")


def cron_slots(schedules):
    try:
        proc = subprocess.run([PHP, "/app/apps/dashboard/api/cron.php"], input=json.dumps(schedules),
                              capture_output=True, text=True, timeout=12, check=False)
        if proc.returncode == 2:
            raise HTTPException(422, "Invalid cron expression")
        return json.loads(proc.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        raise HTTPException(503, "Cron evaluator unavailable") from None


def cron_description(expression, zone):
    minute, hour, day, month, weekday = expression.split()
    if minute.isdigit() and all(part.isdigit() for part in hour.split(",")) and day == month == weekday == "*":
        times = ", ".join(f"{int(h):02d}:{int(minute):02d}" for h in hour.split(","))
        return f"Daily at {times} ({zone})"
    if hour == day == month == weekday == "*" and re.fullmatch(r"\*(?:/[0-9]+)?", minute):
        return f"Every {minute.split('/')[1]} minutes ({zone})" if "/" in minute else f"Every minute ({zone})"
    return f"Minutes {minute}, hours {hour}, calendar days {day}, months {month}, weekdays {weekday} ({zone})"


def schedule_rows(conn):
    overrides = {row["source_code"]: row for row in rows(conn, "SELECT * FROM source_schedule_overrides")}
    last = {row["source_code"]: row for row in rows(conn, """
        SELECT j.source_code, MAX(s.scheduled_at) AS scheduled_at, MAX(s.started_at) AS started_at
        FROM scrape_job_state s JOIN scrape_jobs j ON j.id = s.job_id
        WHERE s.scheduled_at IS NOT NULL GROUP BY j.source_code""")}
    schedules = {}
    for code, entry in SOURCES.items():
        original = entry["schedule"]
        config = {**original, **overrides.get(code, {})}
        schedules[code] = {
            "source_code": code, "enabled": bool(config["enabled"]), "cron": config["cron"],
            "timezone": original.get("timezone", "UTC"),
            "max_pages": config["max_pages"], "max_listings": config["max_listings"],
            "overridden": code in overrides, "last_scheduled_at": last.get(code, {}).get("scheduled_at"),
            "last_scheduled_execution_at": last.get(code, {}).get("started_at"),
        }
    slots = cron_slots({code: {key: schedule[key] for key in ("cron", "timezone", "enabled")}
                       for code, schedule in schedules.items()})
    for code, schedule in schedules.items():
        schedule["next_slot"] = slots.get(code)
        schedule["description"] = cron_description(schedule["cron"], schedule["timezone"])
    return schedules


def update_schedule(conn, code, settings):
    source = SOURCES[code]
    check_limits(source, settings.max_pages, settings.max_listings)
    expression = " ".join(settings.cron.split())
    cron_slots({code: {"cron": expression, "timezone": source["schedule"].get("timezone", "UTC"), "enabled": False}})
    execute(conn, """INSERT INTO source_schedule_overrides (source_code, enabled, cron, max_pages, max_listings)
        VALUES (%s, %s, %s, %s, %s) AS desired ON DUPLICATE KEY UPDATE enabled = desired.enabled,
        cron = desired.cron, max_pages = desired.max_pages, max_listings = desired.max_listings""",
        (code, settings.enabled, expression, settings.max_pages, settings.max_listings))


def toggle_schedule(conn, code, enabled):
    source = SOURCES[code]
    defaults = source["schedule"]
    check_limits(source, defaults["max_pages"], defaults["max_listings"])
    execute(conn, """INSERT INTO source_schedule_overrides (source_code, enabled, cron, max_pages, max_listings)
        VALUES (%s, %s, %s, %s, %s) AS desired ON DUPLICATE KEY UPDATE enabled = desired.enabled""",
        (code, enabled, defaults["cron"], defaults["max_pages"], defaults["max_listings"]))


def scheduler(conn):
    status = rows(conn, "SELECT * FROM scheduler_status WHERE id = 1")
    status = status[0] if status else {}
    at = status.get("observed_at")
    events = rows(conn, """SELECT source_code, SUBSTRING_INDEX(occurrence, '/', 2) AS occurrence, outcome, observed_at
        FROM scheduler_observations ORDER BY observed_at DESC, occurrence DESC LIMIT 80""")
    return {"schedules": list(schedule_rows(conn).values()), "events": events, "observed_at": at,
            "mode": status.get("mode"), "stale": at is not None and datetime.now(UTC) - at > timedelta(minutes=3)}


def broker():
    auth = (os.getenv("RABBITMQ_USER", "estatewatch"), os.environ["RABBITMQ_PASSWORD"])
    vhost = quote(os.getenv("RABBITMQ_VHOST", "estatewatch"), safe="")
    host = os.getenv("RABBITMQ_HOST", "rabbitmq")
    port = int(os.getenv("RABBITMQ_MANAGEMENT_PORT", "15672"))
    tiers = [int(value) for value in os.environ["ESTATEWATCH_RETRY_MS"].split(",")] if os.getenv("ESTATEWATCH_RETRY_MS") else TOPOLOGY["retry_ms"]
    try:
        with httpx.Client(timeout=2.5, trust_env=False) as client:
            response = client.get(f"http://{host}:15672/api/queues/{vhost}", auth=auth)
            response.raise_for_status()
            actual = {item["name"]: item for item in response.json()}
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        actual = None

    queues = []
    for language, route in TOPOLOGY["queues"].items():
        prefix = route["name"]
        names = {prefix: "main", prefix + ".dead": "dead"}
        retry_names = {f"{prefix}.retry.{tier}" for tier in tiers}
        if actual is not None:
            retry_names.update(name for name in actual if re.fullmatch(re.escape(prefix) + r"\.retry\.\d+", name))
        names.update({name: "retry" for name in sorted(retry_names, key=lambda name: int(name.rsplit(".", 1)[1]))})
        for name, kind in names.items():
            item = actual.get(name) if actual is not None else None
            queues.append({"name": name, "language": language, "kind": kind,
                           "state": item.get("state", "unavailable") if item else ("not_declared" if actual is not None else "unavailable"),
                           "ready": item.get("messages_ready") if item else None,
                           "unacknowledged": item.get("messages_unacknowledged") if item else None,
                           "consumers": item.get("consumers") if item else None})

    def queue_total(kind, keys):
        values = [item[key] for item in queues if item["kind"] == kind for key in keys]
        return sum(values) if all(value is not None for value in values) else None

    return {"connected": actual is not None, "checked_at": datetime.now(UTC),
            "management_url": f"http://127.0.0.1:{port}",
            "worker_consumers": queue_total("main", ["consumers"]),
            "retry_messages": queue_total("retry", ["ready", "unacknowledged"]),
            "dead_messages": queue_total("dead", ["ready", "unacknowledged"]), "queues": queues}


PROXIES = {f"proxy-{key}": key != "browser" for key in ("a", "b", "c", "browser")}
proxy_lock = Lock()
probe_state = {}


def proxy_rows():
    with proxy_lock:
        return [proxy_row(name) for name in PROXIES]


def proxy_row(name):
    item = probe_state.get(name, {})
    successes = item.get("successes", 0)
    last = item.get("last_check_at")
    health = item.get("health", "unchecked")
    cooldown = item.get("cooldown_until")
    if last and datetime.now(UTC) - last > timedelta(minutes=5):
        health = "stale"
    if cooldown and cooldown <= datetime.now(UTC):
        cooldown = None
    return {"id": name, "endpoint": f"http://{name}:3128", "health": health, "last_check_at": last,
            "authentication": item.get("authentication", "unknown" if PROXIES[name] else "not_required"),
            "successes": successes, "failures": item.get("failures", 0),
            "consecutive_failures": item.get("consecutive_failures", 0), "cooldown_until": cooldown,
            "average_latency_ms": round(item["latency_sum"] / successes, 1) if successes else None}


def probe(name):
    if name not in PROXIES:
        raise HTTPException(404, "Unknown proxy")
    with proxy_lock:
        previous = probe_state.setdefault(name, {})
        now = datetime.now(UTC)
        if previous.get("probing") or previous.get("next_probe", now) > now:
            raise HTTPException(429, "Wait for the current check or cooldown")
        previous["probing"] = True
    authentication = "unknown" if PROXIES[name] else "not_required"
    user = os.getenv("ESTATEWATCH_PROXY_USER")
    password = os.getenv("ESTATEWATCH_PROXY_PASSWORD")
    auth = (user, password) if PROXIES[name] and user and password else None
    start = monotonic()
    try:
        proxy = httpx.Proxy(f"http://{name}:3128", auth=auth)
        with httpx.Client(proxy=proxy, timeout=3.0, trust_env=False, follow_redirects=False) as client:
            response = client.get("http://playground:8000/health")
        if response.status_code == 407:
            health, authentication = "authentication_failed", ("rejected" if auth else "required")
        elif response.status_code == 200 and response.text == "ok":
            health = "healthy"
            if auth:
                authentication = "accepted"
        else:
            health = "unhealthy"
    except (httpx.HTTPError, ValueError):
        health = "unreachable"
    with proxy_lock:
        now = datetime.now(UTC)
        previous.update(health=health, authentication=authentication, last_check_at=now, probing=False)
        if health == "healthy":
            previous["successes"] = previous.get("successes", 0) + 1
            previous["latency_sum"] = previous.get("latency_sum", 0) + (monotonic() - start) * 1000
            previous.update(consecutive_failures=0, cooldown_until=None, next_probe=now + timedelta(seconds=2))
        else:
            previous["failures"] = previous.get("failures", 0) + 1
            previous["consecutive_failures"] = previous.get("consecutive_failures", 0) + 1
            previous["cooldown_until"] = previous["next_probe"] = now + timedelta(seconds=15)
        return proxy_row(name)
