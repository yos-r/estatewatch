from contextlib import ExitStack, nullcontext
import argparse
import logging
import os
import ssl
from datetime import UTC, datetime
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import requests
from pydantic import ValidationError

from estatewatch.config import Source, bounded_setting, load_source
from estatewatch.contracts import ContractError, ListingContract
from estatewatch.http import FetchError, HttpClient
from estatewatch.quality import Quality
from estatewatch.reliability import BLOCKED, HALT, proxy_environment
from estatewatch.httpx_client import HttpxClient, JsonResponseError
from estatewatch.job_fault import job_fault
from estatewatch.job_proxies import select_route
from estatewatch.lifecycle import db_category
from estatewatch.logging import setup_logging
from estatewatch.normalization import Terms
from estatewatch.persistence import PersistenceError, Repository, connect
from estatewatch.sources.immoland.adapter import Immoland
from estatewatch.sources.immoland.mapper import Mapper as ImmolandMapper
from estatewatch.sources.immoland.parser import ParseError as ImmolandParseError
from estatewatch.sources.mubawab.adapter import Mubawab
from estatewatch.sources.mubawab.live import LiveMubawab
from estatewatch.sources.mubawab.mapper import Mapper as MubawabMapper
from estatewatch.sources.mubawab.parser import ENTRY_PATH, FIXTURE_ORIGIN, ParseError as MubawabParseError
from estatewatch.sources.remax.adapter import Remax
from estatewatch.sources.remax.mapper import Mapper as RemaxMapper
from estatewatch.sources.remax.parser import ParseError as RemaxParseError

_PYTHON_SOURCES = {"immoland", "remax", "mubawab"}
_PARSE_ERRORS = (ImmolandParseError, RemaxParseError, MubawabParseError, JsonResponseError)

# collect function that takes a source, repository, http client, logger, pages, and limit as arguments and returns an integer status code
def collect_result(
    source: Source, repository: Repository, http: HttpClient | HttpxClient | Mubawab, logger: logging.Logger,
    pages: int, limit: int, job_context: dict | None = None, retry_after=None,
) -> dict:
    contract, terms = ListingContract(), Terms()
    if source.code == "mubawab":
        adapter = http
        mapper = MubawabMapper(contract, terms, source)
        detail = adapter.detail
    elif source.code == "remax":
        adapter = Remax(http)
        mapper = RemaxMapper(contract, terms, source)
        detail = None
    else:
        adapter = Immoland(source, http.html)
        mapper = ImmolandMapper(contract, terms, source)
        detail = adapter.detail
    run_id = (job_context or {}).get("run_id") or uuid4().hex
    context = {
        "run_id": run_id, "correlation_id": run_id, "source": source.code,
        "worker_language": source.worker_language, "strategy": source.extraction_strategy,
        **(job_context or {}),
    }

    def log(level: int, event: str, **fields: object) -> None:
        logger.log(level, event, extra={"event_context": {**context, **fields}})

    started = datetime.now(UTC).replace(tzinfo=None)
    clock = monotonic()
    counts = dict.fromkeys(
        ("discovered", "parsed", "validated", "inserted", "updated", "unchanged", "duplicates",
         "errors", "validation_failures", "rejected"), 0,
    )
    quality = Quality(**source.quality.model_dump())
    blocked = False
    failure_category = None
    policy = getattr(http, "policy", None)
    if policy is not None:
        policy.observe(context, logger, retry_after)
    log(logging.INFO, "collection_started", max_pages=pages, max_listings=limit)
    try:
        with adapter.session() if isinstance(adapter, Mubawab) else nullcontext():
            # give the wrapper to Adapter (Remax or Immoland) to discover the listings, then for each listing, parse it with the parser and map it to a record, validate it, and save it to the repository
            for card in adapter.discover(pages, limit):
                counts["discovered"] += 1 # increment the discovered count for each card discovered
                try:
                    inputs = (card, detail(card)) if detail else (card,)
                    counts["parsed"] += 1 # increment the parsed count for each card parsed
                    record = mapper.map(*inputs)
                    counts["validated"] += 1
                    quality.observe(record)
                    counts[repository.save(record)] += 1
                    if warnings := record["metadata"]["validation_warnings"]:
                        log(logging.WARNING, "listing_quality", external_id=card.external_id, warnings=warnings)
                except FetchError as failure:
                    counts["rejected"] += 1
                    if failure.category in HALT or failure.category == "browser_unavailable":
                        raise
                    counts["errors"] += 1
                    failure_category = failure.category
                    log(logging.WARNING, "listing_fetch_failed", external_id=card.external_id,
                        category=failure.category, status=failure.status)
                except (*_PARSE_ERRORS, ContractError, ValidationError) as failure:
                    counts["rejected"] += 1
                    counts["errors"] += 1
                    counts["validation_failures"] += isinstance(failure, (ContractError, ValidationError))
                    failure_category = classify_failure(failure)
                    log(logging.WARNING, "listing_rejected", external_id=card.external_id,
                        category=failure_category, reason=safe_reason(failure))
    except (*_PARSE_ERRORS, FetchError, PersistenceError) as failure:
        counts["errors"] += 1
        failure_category = classify_failure(failure)
        blocked = failure_category in BLOCKED
        log(logging.ERROR, "collection_interrupted", category=failure_category, reason=safe_reason(failure),
            status=getattr(failure, "status", None))
    counts["duplicates"] = adapter.duplicates
    counts["discovered"] += adapter.duplicates
    if isinstance(adapter, Mubawab) and adapter.invalid_cards:
        counts["discovered"] += adapter.invalid_cards
        counts["rejected"] += adapter.invalid_cards
        counts["errors"] += adapter.invalid_cards
        failure_category = failure_category or "parsing_failure"
        log(logging.WARNING, "listing_cards_rejected", count=adapter.invalid_cards)
    if isinstance(adapter, Remax) and adapter.rejections:
        count = len(adapter.rejections)
        counts["discovered"] += count
        counts["rejected"] += count
        counts["errors"] += count
        counts["validation_failures"] += count
        failure_category = failure_category or "validation_failure"
        for diagnostic in adapter.rejections:
            log(logging.WARNING, "listing_rejected", category="validation_failure", reason=diagnostic)
    if getattr(adapter, "repeated_page", False):
        failure_category = "parsing_failure"
        counts["errors"] += 1
        log(logging.WARNING, "pagination_repeated", category=failure_category)
    had_inventory = False
    if counts["discovered"] == 0 and not counts["errors"]:
        try:
            had_inventory = repository.has_inventory(source.code)
        except PersistenceError as failure:
            counts["errors"] += 1
            failure_category = db_category(failure.code)
            log(logging.ERROR, "collection_interrupted", category=failure_category, reason=safe_reason(failure))
    quality_metrics = quality.metrics(counts, had_inventory=had_inventory)
    if quality_metrics["quality_warnings"]:
        log(logging.WARNING, "collection_quality", **quality_metrics)
    if "unexpected_empty" in quality_metrics["quality_warnings"]:
        failure_category = "unexpected_empty"
        counts["errors"] += 1
    counts["snapshots"] = counts["inserted"] + counts["updated"]
    stored = counts["inserted"] + counts["updated"] + counts["unchanged"]
    if blocked:
        status = "blocked"
    elif not stored and (source.code != "remax" or counts["errors"]):
        status = "failed"
    else:
        status = "partial" if counts["errors"] else "success"
    metrics = {
        **context, **counts, **http.metrics(), **quality_metrics, "status": status, "failure_category": failure_category,
        "duration_ms": round((monotonic() - clock) * 1000),
    }
    repository.record_run(metrics, started)
    log(logging.INFO, "collection_finished", **metrics)
    return metrics


def collect(source: Source, repository: Repository, http: HttpClient | HttpxClient,
            logger: logging.Logger, pages: int, limit: int) -> int:
    result = collect_result(source, repository, http, logger, pages, limit)
    return 0 if result["status"] == "success" else 1

def classify_failure(failure):
    if isinstance(failure, FetchError):
        return failure.category
    if isinstance(failure, PersistenceError):
        return db_category(failure.code)
    if isinstance(failure, JsonResponseError):
        return "unexpected_content_type" if str(failure) == "unexpected_json_content_type" else "invalid_json"
    if isinstance(failure, (ContractError, ValidationError)):
        return "validation_failure"
    if isinstance(failure, MubawabParseError) and str(failure) == "detail_location_not_verified_in_scope":
        return "detail_location_not_verified_in_scope"
    return "parsing_failure"


def safe_reason(failure):
    if isinstance(failure, ValidationError):
        return "invalid_model"
    # The parser may put source values after the first colon. Keep the diagnostic code only.
    return str(failure).partition(":")[0]


def execute(
    source: Source, logger: logging.Logger, pages: int, limit: int, job_context: dict | None = None, database=None, retry_after=None,
) -> dict:
    if source.code not in _PYTHON_SOURCES or source.worker_language != "python":
        raise ValueError("source_has_no_enabled_python_adapter")
    fixture = os.getenv("ESTATEWATCH_FIXTURES") == "1"
    if fixture:
        if source.code == "mubawab":
            source = source.model_copy(update={
                "base_url": FIXTURE_ORIGIN, "entry_point": FIXTURE_ORIGIN + ENTRY_PATH,
                "parser_version": "1.4-fixture",
            })
        elif source.code == "immoland":
            origin = "http://queue-fixtures-immoland:8000"
            entry = urlsplit(source.entry_point)
            source = source.model_copy(update={"base_url": origin, "entry_point": f"{origin}{entry.path}?{entry.query}"})
        else:
            raise ValueError("no_local_fixture_for_source")
    try:
        delay = int(os.getenv("HTTP_REQUEST_DELAY_MS") or source.request_delay_ms) # also get the delay between requests from the environment variable or the source configuration
    except ValueError:
        raise ValueError("HTTP_REQUEST_DELAY_MS must be an integer") from None
    if not source.request_delay_ms <= delay <= 60_000:
        raise ValueError("HTTP_REQUEST_DELAY_MS must be at least the source minimum and at most 60000")
    agent_version = "0.4" if source.code == "remax" else "0.2" # versioning for the user agent string based on the source code
    user_agent = os.getenv("HTTP_USER_AGENT") or f"EstateWatchEngine/{agent_version} (bounded portfolio monitor)"
    host = urlsplit(source.base_url).hostname # grab the hostname from the source base URL to use for locking the collection process
    if host is None:
        raise ValueError("missing_source_host")
    ca_bundle = os.getenv("ESTATEWATCH_CA_BUNDLE") or None
    with (connect() if database is None else nullcontext(database)) as database, ExitStack() as cleanup:
        if job_context and "proxy_pool" in job_context:
            route = select_route(database, job_context)
            if route is None:
                logger.warning("proxy_pool_unreachable", extra={"event_context": job_context})
                return {"status": "failed", "failure_category": "proxy_connection_failure"}
            proxy, proxy_id = route
            job_context = {**job_context, "proxy_id": proxy_id}
            if "proxy_fault" in job_context:
                proxy = cleanup.enter_context(job_fault(proxy, proxy_id, job_context, logger))
                if proxy is None:
                    return {"status": "failed", "failure_category": "proxy_connection_failure"}
        else:
            proxy, proxy_id = proxy_environment()
        repository = Repository(database)
        with repository.collection_lock(f"source:{source.code}"), repository.collection_lock(host): # lock host to prevent concurrent scraping of the same source
            if source.code == "mubawab":
                updates = {}
                for setting, field in (("PLAYWRIGHT_NAVIGATION_MS", "connect_timeout"),
                                       ("PLAYWRIGHT_LOCATOR_MS", "read_timeout")):
                    if os.getenv(setting):
                        updates[field] = bounded_setting(setting, 60_000) / 1000
                source = source.model_copy(update=updates)
                filter_media = os.getenv("PLAYWRIGHT_FILTER_MEDIA") or ("0" if fixture else "1")
                if filter_media not in {"0", "1"}:
                    raise ValueError("invalid_playwright_filter_media")
                browser_type = Mubawab if fixture else LiveMubawab
                browser = browser_type(source, delay / 1000, proxy, proxy_id, user_agent, filter_media == "1")
                return collect_result(source, repository, browser, logger, pages, limit, job_context, retry_after)
            if source.code == "remax":
                timeout = httpx.Timeout(
                    connect=source.connect_timeout, read=source.read_timeout,
                    write=source.read_timeout, pool=source.connect_timeout,
                ) # set up the timeout config
                with httpx.Client(
                    base_url=source.base_url, timeout=timeout, follow_redirects=False, trust_env=False, proxy=proxy,
                    verify=ssl.create_default_context(cafile=ca_bundle) if ca_bundle else True,
                    headers={"User-Agent": user_agent, "Accept": "application/json"},
                    limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
                ) as client: #construct the httpx client with appropriate headers/ limits/ user agent
                    http = HttpxClient(client, delay=delay / 1000, retry=source.retry, proxy_id=proxy_id)
                    return collect_result(source, repository, http, logger, pages, limit, job_context, retry_after)
            with requests.Session() as session:
                http = HttpClient(
                    session, user_agent, timeout=(source.connect_timeout, source.read_timeout),
                    delay=delay / 1000, retry=source.retry, proxy=proxy, proxy_id=proxy_id, ca_bundle=ca_bundle,
                ) # construct the http client with appropriate headers/ limits/ user agent and timeout and delay settings and retry policy and then call the collect function to start the scraping process
                return collect_result(source, repository, http, logger, pages, limit, job_context, retry_after)


# MAIN that creates the client based on the base url, sets timeouts, headers, and limits, and then calls the collect function to start the scraping process
# limit the connection pool to 1 connection to avoid concurrent requests to the same source, and set the user agent string based on the source code
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="estatewatch") # we get the parser from the main entry point in here
    subparsers = parser.add_subparsers(dest="command", required=True) # we add subparsers for different commands
    subparsers.add_parser("scrape").add_argument("source") 
    subparsers.add_parser("consume")
    subparsers.add_parser("work-delivery")
    args = parser.parse_args(argv)
    logger = setup_logging() # we set up logging for the application
    try:
        if args.command == "consume":
            from estatewatch.queue import consume
            return consume(logger)
        if args.command == "work-delivery":
            import json
            import sys
            from estatewatch.queue import work_delivery
            payload = json.loads(sys.stdin.buffer.read(12000))
            result = work_delivery(payload, logger, lambda source, pages, limit, context, db, retry_after:
                                   execute(source, logger, pages, limit, context, db, retry_after))
            print(json.dumps(result))
            return 0
        source = load_source(args.source) # figure out the source from the command line argument
        enabled = source.enabled and source.implementation_status in {"implemented", "verified"}
        if source.code not in _PYTHON_SOURCES or source.worker_language != "python" or not enabled:
            raise ValueError("source_has_no_enabled_python_adapter")
        pages = bounded_setting("MAX_PAGES", source.max_pages) # we get the maximum number of pages to scrape from the source configuration
        limit = bounded_setting("MAX_LISTINGS", source.max_listings)
        result = execute(source, logger, pages, limit)
        return 0 if result["status"] == "success" else 1
    except (ValueError, OSError, PersistenceError) as failure:
        reasons = str(failure) if type(failure) is ValueError else type(failure).__name__
        fields = {"type": type(failure).__name__, "reason": reasons}
        if isinstance(failure, PersistenceError):
            fields.update(reason=failure.operation, database_code=failure.code)
        logger.error("command_failed", extra={"event_context": fields})
        return 1
