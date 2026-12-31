"""HTTP surface for the local EstateWatch console."""
import os
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pymysql import MySQLError
from starlette.middleware.trustedhost import TrustedHostMiddleware

import telemetry
from listings import router as listing_router
from models import (Broker, Job, JobDetail, JobFilters, LogFilters, ManualJob, Overview, Page, PoolId, ProxyPoolEdit,
                    ProxyPoolView, ProxyView, Quality, Receipt, Replay, RunEvent, Schedule, ScheduleChange, ScheduleToggle,
                    Scheduler, Source, SourceView, TimeRange)
from operations import (broker, check_limits, probe, proxy_rows, publish, schedule_rows, scheduler, toggle_schedule,
                        update_schedule)
from proxy_faults import FAULT_PRESETS, toxiproxy_ready
from proxy_pools import list_pools, save_pool, source_pool_options
from store import SOURCES, db

app = FastAPI(title="EstateWatch Operations", version="1.5", docs_url=None, openapi_url="/api/openapi.json",
              redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
app.include_router(listing_router)


@app.middleware("http")
async def protect_local(request: Request, call_next):
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        host = request.headers.get("host")
        origin = request.headers.get("origin")
        fetch_site = request.headers.get("sec-fetch-site")
        content_type = request.headers.get("content-type", "").split(";")[0].strip()
        if ((origin is not None and origin != f"http://{host}") or fetch_site in {"cross-site", "same-site"}
                or content_type != "application/json"):
            return JSONResponse({"detail": "Same-origin JSON request required"}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def invalid_input(request, failure):
    # Pydantic includes submitted input by default. Return only field paths and public descriptions.
    issues = [{"field": ".".join(str(part) for part in item["loc"] if isinstance(part, (str, int))),
               "message": item["msg"]} for item in failure.errors()]
    return JSONResponse({"detail": "Invalid request", "issues": issues}, status_code=422)


@app.exception_handler(MySQLError)
async def database_error(request, failure):
    return JSONResponse({"detail": "MySQL data unavailable. Verify the database is running and migrations are applied."}, status_code=503)


@app.get("/api/health")
def health():
    with db() as conn:
        conn.ping(reconnect=False)
    return {"status": "ready"}


@app.get("/api/overview", response_model=Overview)
def overview(time: Annotated[TimeRange, Query()]):
    with db() as conn:
        result = telemetry.overview(conn, time.hours)
    return {**result, "broker": broker()}


@app.get("/api/sources", response_model=list[SourceView])
def sources(time: Annotated[TimeRange, Query()]):
    with db() as conn:
        pools = list_pools(conn)
        registry = [{**source, **source_pool_options(pools, source["code"])}
                    for source in telemetry.sources(conn, time.hours)]
    ready = any(source["proxy_pools"] for source in registry) and toxiproxy_ready()
    presets = [{"id": key, "label": preset["label"]} for key, preset in FAULT_PRESETS.items()]
    return [{**source, "proxy_faults": presets if source["proxy_pools"] else [],
             "toxiproxy_ready": ready and bool(source["proxy_pools"])} for source in registry]


@app.post("/api/sources/{code}/jobs", response_model=Receipt, status_code=202)
def start_job(code: Source, job: ManualJob):
    check_limits(SOURCES[code], job.max_pages, job.max_listings)
    if job.proxy_fault is not None and job.proxy_pool is None:
        raise HTTPException(422, "Select a proxy pool for Toxiproxy fault injection")
    if job.proxy_pool is not None:
        with db() as conn:
            options = source_pool_options(list_pools(conn), code)
        if job.proxy_pool not in options["proxy_pools"]:
            raise HTTPException(422, "Proxy pool is unavailable for this source")
    if job.proxy_fault is not None and not toxiproxy_ready():
        raise HTTPException(503, "Toxiproxy is unavailable. Run make fault-up and try again")
    return publish(["publish", code], {**os.environ, "MAX_PAGES": str(job.max_pages),
                                      "MAX_LISTINGS": str(job.max_listings), "PROXY_POOL": job.proxy_pool or "",
                                      "PROXY_FAULT": job.proxy_fault or ""})


@app.get("/api/jobs", response_model=Page[Job])
def jobs(filters: Annotated[JobFilters, Query()]):
    with db() as conn:
        return telemetry.jobs(conn, filters)


@app.get("/api/jobs/{job_id}", response_model=JobDetail)
def job(job_id: UUID):
    with db() as conn:
        return telemetry.job(conn, str(job_id))


@app.post("/api/jobs/{job_id}/replay", response_model=Receipt, status_code=202)
def replay(job_id: UUID, approval: Replay):
    with db() as conn:
        original = telemetry.job(conn, str(job_id))
    if not approval.fix_verified or not original["replay_eligible"]:
        raise HTTPException(409, "Replay requires a confirmed dead letter and a verified fix")
    return publish(["replay-job", str(job_id), "--fix-verified"])


@app.get("/api/scheduler", response_model=Scheduler)
def read_scheduler():
    with db() as conn:
        return scheduler(conn)


@app.put("/api/scheduler/{code}", response_model=Schedule)
def edit_scheduler(code: Source, settings: ScheduleChange):
    with db() as conn:
        update_schedule(conn, code, settings)
        return schedule_rows(conn)[code]


@app.patch("/api/scheduler/{code}", response_model=Schedule)
def enable_scheduler(code: Source, settings: ScheduleToggle):
    with db() as conn:
        toggle_schedule(conn, code, settings.enabled)
        return schedule_rows(conn)[code]


@app.get("/api/broker", response_model=Broker)
def read_broker():
    return broker()


@app.get("/api/proxies", response_model=list[ProxyView])
def proxies():
    return proxy_rows()


@app.get("/api/proxy-pools", response_model=list[ProxyPoolView])
def proxy_pools():
    with db() as conn:
        return list_pools(conn)


@app.put("/api/proxy-pools/{pool_id}", response_model=ProxyPoolView)
def write_proxy_pool(pool_id: PoolId, settings: ProxyPoolEdit):
    with db() as conn:
        return save_pool(conn, pool_id, settings)


@app.post("/api/proxies/{name}/probe", response_model=ProxyView)
def test_proxy(name: str):
    return probe(name)


@app.get("/api/logs", response_model=Page[RunEvent])
def logs(filters: Annotated[LogFilters, Query()]):
    with db() as conn:
        return telemetry.logs(conn, filters)


@app.get("/api/quality", response_model=Quality)
def quality(time: Annotated[TimeRange, Query()]):
    with db() as conn:
        return telemetry.quality(conn, time.hours)


DIST = Path("/app/apps/dashboard/dist")
app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/", include_in_schema=False)
def frontend():
    return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
