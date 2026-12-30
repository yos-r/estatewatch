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
from estatewatch.logging import setup_logging
from estatewatch.normalization import Terms
from estatewatch.persistence import PersistenceError, Repository, connect
from estatewatch.sources.immoland.adapter import Immoland
from estatewatch.sources.immoland.mapper import Mapper as ImmolandMapper
from estatewatch.sources.immoland.parser import ParseError as ImmolandParseError
from estatewatch.sources.remax.adapter import Remax
from estatewatch.sources.remax.mapper import Mapper as RemaxMapper
from estatewatch.sources.remax.parser import ParseError as RemaxParseError

_PYTHON_SOURCES = {"immoland", "remax"}
_PARSE_ERRORS = (ImmolandParseError, RemaxParseError, JsonResponseError)

# collect function that takes a source, repository, http client, logger, pages, and limit as arguments and returns an integer status code
def collect(
    source: Source, repository: Repository, http: HttpClient | HttpxClient, logger: logging.Logger,
    pages: int, limit: int,
) -> int:
    contract, terms = ListingContract(), Terms()
    if source.code == "remax":
        adapter = Remax(http)
        mapper = RemaxMapper(contract, terms, source)
        detail = None
    else:
        adapter = Immoland(source, http.html)
        mapper = ImmolandMapper(contract, terms, source)
        detail = adapter.detail
    run_id = uuid4().hex
    context = {
        "run_id": run_id, "correlation_id": run_id, "source": source.code,
        "worker_language": source.worker_language, "strategy": source.extraction_strategy,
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
        policy.observe(context, logger)
    log(logging.INFO, "collection_started", max_pages=pages, max_listings=limit)
    try:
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
                if failure.category in HALT:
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
                log(logging.WARNING, "listing_rejected", category=failure_category, reason=safe_reason(failure))
    except (*_PARSE_ERRORS, FetchError, PersistenceError) as failure:
        counts["errors"] += 1
        failure_category = classify_failure(failure)
        blocked = failure_category in BLOCKED
        log(logging.ERROR, "collection_interrupted", category=failure_category, reason=safe_reason(failure),
            status=getattr(failure, "status", None))
    counts["duplicates"] = adapter.duplicates
    counts["discovered"] += adapter.duplicates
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
            failure_category = "database_failure"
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
    return 0 if status == "success" else 1

def classify_failure(failure):
    if isinstance(failure, FetchError):
        return failure.category
    if isinstance(failure, PersistenceError):
        return "database_failure"
    if isinstance(failure, JsonResponseError):
        return "unexpected_content_type" if str(failure) == "unexpected_json_content_type" else "invalid_json"
    if isinstance(failure, (ContractError, ValidationError)):
        return "validation_failure"
    return "parsing_failure"


def safe_reason(failure):
    if isinstance(failure, ValidationError):
        return "invalid_model"
    # The parser may put source values after the first colon. Keep the diagnostic code only.
    return str(failure).partition(":")[0]


# MAIN that creates the client based on the base url, sets timeouts, headers, and limits, and then calls the collect function to start the scraping process
# limit the connection pool to 1 connection to avoid concurrent requests to the same source, and set the user agent string based on the source code
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="estatewatch") # we get the parser from the main entry point in here
    subparsers = parser.add_subparsers(dest="command", required=True) # we add subparsers for different commands
    subparsers.add_parser("scrape").add_argument("source") 
    args = parser.parse_args(argv)
    logger = setup_logging() # we set up logging for the application
    try:
        source = load_source(args.source) # figure out the source from the command line argument
        if (
            source.code not in _PYTHON_SOURCES or not source.enabled or source.worker_language != "python"
            or source.implementation_status not in {"implemented", "verified"}
        ):
            raise ValueError("source_has_no_enabled_python_adapter")
        pages = bounded_setting("MAX_PAGES", source.max_pages) # we get the maximum number of pages to scrape from the source configuration
        limit = bounded_setting("MAX_LISTINGS", source.max_listings)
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
        proxy, proxy_id = proxy_environment()
        ca_bundle = os.getenv("ESTATEWATCH_CA_BUNDLE") or None
        with connect() as database: # we connect to the database and create a repository for storing the scraped data
            repository = Repository(database)
            with repository.collection_lock(host): # lock host to prevent concurrent scraping of the same source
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
                        return collect(source, repository, http, logger, pages, limit)
                with requests.Session() as session:
                    http = HttpClient(
                        session, user_agent, timeout=(source.connect_timeout, source.read_timeout),
                        delay=delay / 1000, retry=source.retry, proxy=proxy, proxy_id=proxy_id, ca_bundle=ca_bundle,
                    ) # construct the http client with appropriate headers/ limits/ user agent and timeout and delay settings and retry policy and then call the collect function to start the scraping process
                    return collect(source, repository, http, logger, pages, limit)
    except (ValueError, OSError, PersistenceError) as failure:
        reasons = str(failure) if type(failure) is ValueError else type(failure).__name__
        fields = {"type": type(failure).__name__, "reason": reasons}
        if isinstance(failure, PersistenceError):
            fields.update(reason=failure.operation, database_code=failure.code)
        logger.error("command_failed", extra={"event_context": fields})
        return 1
