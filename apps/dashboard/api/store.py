"""Read projections over EstateWatch's persistence tables."""
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import pymysql
from pymysql.cursors import DictCursor

SHARED = Path("/app/shared")
SOURCES = {source["code"]: source for source in json.loads((SHARED / "source-configs/sources.json").read_text())}
TOPOLOGY = json.loads((SHARED / "source-configs/queue-topology.json").read_text())
TECHNOLOGY = dict(vinci="Guzzle", immoland="Requests", century21="DOMXPath", remax="HTTPX",
                  tecnocasa="Selenium", mubawab="Playwright")
BROWSER = Path("/app/var/browser")
HIDDEN_KEY = re.compile(r"password|passwd|token|cookie|credential|secret|authorization|api.?key|proxy.?user|session|signature|(?:^|_)auth(?:$|_)", re.I)
SAFE_CODES = set(TOPOLOGY["retryable"]) | set("""
    parsing_failure validation_failure unexpected_empty unexpected_failure unknown_failure database_failure
    access_denied captcha_detected captcha_or_challenge blocked redirect_denied origin_mismatch
    proxy_authentication_failure proxy_configuration_failure selenium_unavailable explicit_wait_timeout
    webdriver_transport_failure navigation_timeout browser_failure invalid_response invalid_json invalid_message
    invalid_content_type not_found http_error permanent_http_error response_too_large
    unexpected_redirect unsafe_redirect route_failure incomplete_collection source_busy lock_unavailable
    no_healthy_proxy high_missing_price_rate high_duplicate_rate low_listing_count
    redirect unexpected_content_type bad_request authentication_failure tls_failure dns_failure
    browser_cleanup_failed browser_configuration_failure invalid_configuration job_deadline
    browser_start_failed browser_command_timeout page_timeout request_failed target_closed
    unexpected_status unprocessable_entity url_not_allowed browser_crashed challenge_detected
    no_local_fixture_for_source unsupported_source source_worker_mismatch source_schedule_invalid
    fixture_proxy_pool_requires_fixture_mode source_proxy_pool_unsupported detail_location_not_verified_in_scope
""".split())


def db():
    return pymysql.connect(
        host=os.getenv("DB_HOST", "mysql"), port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "estatewatch"), password=os.environ["DB_PASSWORD"],
        database=os.getenv("DB_NAME", "estatewatch"), cursorclass=DictCursor,
        charset="utf8mb4", autocommit=True, connect_timeout=3, read_timeout=10, write_timeout=5,
        init_command="SET time_zone = '+00:00'",
    )


def rows(conn, sql, args=()):
    with conn.cursor() as cursor:
        cursor.execute(sql, args)
        result = cursor.fetchall()
    for row in result:
        for key, value in row.items():
            if isinstance(value, datetime):
                row[key] = value.replace(tzinfo=UTC)
    return result


def execute(conn, sql, args):
    with conn.cursor() as cursor:
        cursor.execute(sql, args)


def page(conn, *, select, table, filters, args, order, limit, offset):
    where = " WHERE " + " AND ".join(filters) if filters else ""
    with conn.cursor() as cursor:
        conn.begin()
        try:
            cursor.execute(f"SELECT COUNT(*) AS total FROM {table}{where}", args)
            total = cursor.fetchone()["total"]
            items = rows(conn, f"SELECT {select} FROM {table}{where} ORDER BY {order} LIMIT %s OFFSET %s",
                         (*args, limit, offset))
        finally:
            conn.rollback()
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def metric(key, alias="r"):
    return f"JSON_VALUE({alias}.metrics, '$.{key}' RETURNING UNSIGNED NULL ON EMPTY NULL ON ERROR)"


def category(value):
    return value if isinstance(value, str) and value in SAFE_CODES else ("unclassified" if value else None)


def identifier(value, size):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f-]{" + str(size) + r"}", value) else None


def safe_url(value):
    if not isinstance(value, str):
        return None
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    if url.scheme not in {"http", "https"} or not url.hostname:
        return None
    if url.username or url.password:
        return None
    pairs = parse_qsl(url.query, keep_blank_values=True)
    safe = [(key, val) for key, val in pairs if not HIDDEN_KEY.search(key)]
    query = url.query if len(safe) == len(pairs) else urlencode(safe)
    return urlunsplit((url.scheme, url.netloc, url.path, query, ""))


def canonical(value):
    """Preserve canonical shape while suppressing secret-bearing attributes and URLs."""
    if isinstance(value, dict):
        return {key: canonical(item) for key, item in value.items() if not HIDDEN_KEY.search(key)}
    if isinstance(value, list):
        return [canonical(item) for item in value]
    if isinstance(value, str) and value.startswith(("https://", "http://")):
        return safe_url(value)
    return value


COUNT_KEYS = ("inserted", "updated", "unchanged", "rejected")
METRIC_KEYS = (*COUNT_KEYS, "errors", "duplicates", "discovered", "parsed", "validated", "snapshots", "requests",
               "retries", "validation_failures", "duration_ms", "queue_wait_ms", "failed_requests",
               "successful_requests", "browser_requests", "warned_listings", "decoded_bytes", "schedule_delay_ms",
               "proxy_failures", "proxy_authentication_failures", "timeouts")


def clean_metrics(value):
    raw = json.loads(value) if isinstance(value, str) else (value or {})
    result = {key: raw[key] for key in METRIC_KEYS if type(raw.get(key)) in (int, float)}
    for key in ("proxy_pool", "proxy_id", "proxy_fault"):
        label = raw.get(key)
        if isinstance(label, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", label):
            result[key] = label
    for key in ("statuses", "error_categories", "missing_fields"):
        mapping = raw.get(key)
        if isinstance(mapping, dict):
            allowed = {
                "statuses": {str(code) for code in range(100, 600)},
                "error_categories": SAFE_CODES,
                "missing_fields": {"price", "property_type", "locality", "external_id"},
            }[key]
            result[key] = {k: v for k, v in mapping.items() if k in allowed and type(v) is int}
    if isinstance(raw.get("quality_warnings"), list):
        result["quality_warnings"] = [item for item in raw["quality_warnings"] if isinstance(item, str) and item in SAFE_CODES]
    return result


def artifact_names(source, run_id):
    if source not in SOURCES or not re.fullmatch("[0-9a-f]{32}", run_id):
        return []
    folder = BROWSER / source / run_id
    return [name for name in ("failure.json", "outline.html", "page.png", "trace.zip")
            if (folder / name).is_file()]


def clean_run(row):
    row["metrics"] = clean_metrics(row["metrics"])
    row["category"] = category(row.get("category"))
    row["job_id"] = identifier(row.get("job_id"), 36)
    correlation = row.get("correlation_id")
    row["correlation_id"] = identifier(correlation, 36) or identifier(correlation, 32)
    row["severity"] = {"success": "info", "partial": "warning", "running": "info"}.get(row["status"], "error")
    row["artifacts"] = artifact_names(row["source_code"], row["id"])
    return row


RUN_CATEGORY = "COALESCE(CONVERT(a.category USING utf8mb4) COLLATE utf8mb4_0900_bin, JSON_VALUE(r.metrics, '$.failure_category'))"
RUN_JOB = "COALESCE(CONVERT(j.id USING utf8mb4) COLLATE utf8mb4_0900_bin, JSON_VALUE(r.metrics, '$.job_id'))"
RUN_CORRELATION = "COALESCE(CONVERT(j.correlation_id USING utf8mb4) COLLATE utf8mb4_0900_bin, JSON_VALUE(r.metrics, '$.correlation_id'))"
RUN_SELECT = f"""r.id, r.source_code, r.started_at, r.finished_at, r.status, r.metrics,
    {RUN_CATEGORY} AS category, {RUN_JOB} AS job_id, {RUN_CORRELATION} AS correlation_id"""
