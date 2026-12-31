"""Read deployment pools and manage ordered local fixture pools."""

import json
import os
import re

from fastapi import HTTPException
from pymysql import IntegrityError

from store import SHARED, rows

LIVE_POOL = "live-abc"
LIVE_SOURCES = json.loads((SHARED / "source-configs/live-proxy-sources.json").read_text())


def deployment_pools():
    try:
        pools = json.loads(os.getenv("ESTATEWATCH_PROXY_POOLS") or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(pools, dict):
        return {}
    return {name: routes for name, routes in pools.items()
            if re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", name)
            and isinstance(routes, dict) and 2 <= len(routes) <= 8
            and all(re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", route) for route in routes)}


def list_pools(conn):
    pools = {name: {"id": name, "route_ids": list(routes), "fixture_only": name == "local-lab", "revision": None}
             for name, routes in deployment_pools().items()}
    for row in rows(conn, "SELECT pool_id, route_ids, revision FROM managed_proxy_pools"):
        name = row["pool_id"]
        pools[name] = {"id": name, "route_ids": json.loads(row["route_ids"]), "fixture_only": name != LIVE_POOL,
                       "revision": row["revision"]}
    return [pools[name] for name in sorted(pools)]


def source_pool_options(pools, source_code):
    fixture_mode = os.getenv("ESTATEWATCH_FIXTURES") == "1"
    if source_code == "tecnocasa":
        return {"proxy_pools": [pool["id"] for pool in pools if pool["id"] == LIVE_POOL and not fixture_mode],
                "fixture_proxy_pools": []}
    return {
        "proxy_pools": [pool["id"] for pool in pools
                        if fixture_mode or (source_code in LIVE_SOURCES and not pool["fixture_only"])],
        "fixture_proxy_pools": [pool["id"] for pool in pools if pool["fixture_only"] and not fixture_mode],
    }


def save_pool(conn, pool_id, edit):
    if edit.revision is None and pool_id in deployment_pools():
        raise HTTPException(409, "This pool ID is already configured in the deployment")
    route_ids = json.dumps(edit.route_ids)
    with conn.cursor() as cursor:
        if edit.revision is None:
            try:
                cursor.execute("INSERT INTO managed_proxy_pools (pool_id, route_ids) VALUES (%s, %s)",
                               (pool_id, route_ids))
            except IntegrityError as error:
                if error.args[0] != 1062:
                    raise
                raise HTTPException(409, "This pool ID already exists") from None
            revision = 1
        else:
            cursor.execute("""UPDATE managed_proxy_pools SET route_ids = %s, revision = revision + 1
                              WHERE pool_id = %s AND revision = %s""", (route_ids, pool_id, edit.revision))
            if cursor.rowcount != 1:
                raise HTTPException(409, "Pool changed. Reload it before saving")
            revision = edit.revision + 1
    return {"id": pool_id, "route_ids": edit.route_ids, "fixture_only": pool_id != LIVE_POOL, "revision": revision}
