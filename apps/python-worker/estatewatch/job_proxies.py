"""Select one configured route before creating a worker's HTTP or browser session."""

import json
import os
import socket
from urllib.parse import urlsplit

import pymysql

from estatewatch.config import SHARED
from estatewatch.persistence import PersistenceError
from estatewatch.reliability import proxy_config

LIVE_POOL = "live-abc"
LIVE_SOURCES = json.loads((SHARED / "source-configs/live-proxy-sources.json").read_text())


def pool_endpoints(db, pool, source):
    fixtures = os.getenv("ESTATEWATCH_FIXTURES") == "1"
    if not fixtures and source not in LIVE_SOURCES:
        raise ValueError("source_proxy_pool_unsupported")
    with db.cursor() as cursor:
        cursor.execute("SELECT route_ids FROM managed_proxy_pools WHERE pool_id = %s", (pool,))
        managed = cursor.fetchone()
    if managed is not None:
        if not fixtures and pool != LIVE_POOL:
            raise ValueError("fixture_proxy_pool_requires_fixture_mode")
        route_ids = json.loads(managed["route_ids"])
        if not all(route_id in ("proxy-a", "proxy-b", "proxy-c") for route_id in route_ids):
            raise ValueError("invalid_proxy_configuration")
        return {route_id: f"http://{route_id}:3128" for route_id in route_ids}
    pools = json.loads(os.getenv("ESTATEWATCH_PROXY_POOLS") or "{}")
    return pools.get(pool) if isinstance(pools, dict) else None


def select_route(db, context):
    pool = context["proxy_pool"]
    try:
        endpoints = pool_endpoints(db, pool, context["source_code"])
        if not isinstance(endpoints, dict) or not 2 <= len(endpoints) <= 8:
            raise ValueError("proxy_pool_not_configured")
        if not all(isinstance(endpoint, str) for endpoint in endpoints.values()):
            raise ValueError("invalid_proxy_configuration")
        routes = [proxy_config(endpoint, route_id) for route_id, endpoint in endpoints.items()]
        with db.cursor() as cursor:
            cursor.execute("CALL ew_proxy_route(%s, %s, %s)", (context["job_id"], pool, len(routes)))
            start = int(cursor.fetchone()["route_index"])
    except pymysql.MySQLError as error:
        raise PersistenceError("assign_proxy_route", error) from None
    for index in (start, (start + 1) % len(routes)):
        route = routes[index]
        parts = urlsplit(route[0])
        try:
            with socket.create_connection((parts.hostname, parts.port), timeout=1):
                return route
        except OSError:
            continue
    return None
