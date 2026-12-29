import argparse
import logging
import os
from datetime import UTC, datetime
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from pydantic import ValidationError

from estatewatch.config import Source, bounded_setting, load_source
from estatewatch.contracts import ContractError, ListingContract
from estatewatch.http import BLOCKED, FetchError, HttpClient
from estatewatch.logging import setup_logging
from estatewatch.normalization import Terms
from estatewatch.persistence import PersistenceError, Repository, connect
from estatewatch.sources.immoland.adapter import Immoland
from estatewatch.sources.immoland.mapper import Mapper
from estatewatch.sources.immoland.parser import ParseError

_ADAPTERS = {"immoland": (Immoland, Mapper)}


def collect(
    source: Source, repository: Repository, http: HttpClient, logger: logging.Logger,
    pages: int, limit: int,
) -> int:
    adapter_type, mapper_type = _ADAPTERS[source.code]
    adapter = adapter_type(source, http.html)
    mapper = mapper_type(ListingContract(), Terms(), source)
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
         "errors", "validation_failures"), 0,
    )
    blocked = False
    log(logging.INFO, "collection_started", max_pages=pages, max_listings=limit)
    try:
        for card in adapter.discover(pages, limit):
            counts["discovered"] += 1
            try:
                detail = adapter.detail(card)
                counts["parsed"] += 1
                record = mapper.map(card, detail)
                counts["validated"] += 1
                counts[repository.save(record)] += 1
                if warnings := record["metadata"]["validation_warnings"]:
                    log(logging.WARNING, "listing_quality", external_id=card.external_id, warnings=warnings)
            except FetchError as failure:
                if failure.category in BLOCKED:
                    raise
                counts["errors"] += 1
                log(logging.WARNING, "listing_fetch_failed", external_id=card.external_id,
                    category=failure.category, status=failure.status)
            except (ParseError, ContractError, ValidationError) as failure:
                counts["errors"] += 1
                counts["validation_failures"] += isinstance(failure, (ContractError, ValidationError))
                reason = "invalid_model" if isinstance(failure, ValidationError) else str(failure)
                log(logging.WARNING, "listing_rejected", external_id=card.external_id, reason=reason)
    except (ParseError, FetchError, PersistenceError) as failure:
        counts["errors"] += 1
        if isinstance(failure, FetchError):
            blocked = failure.category in BLOCKED
            log(logging.ERROR, "collection_interrupted", reason=failure.category, status=failure.status)
        else:
            log(logging.ERROR, "collection_interrupted", reason=str(failure))
    counts["duplicates"] = adapter.duplicates
    counts["discovered"] += adapter.duplicates
    stored = counts["inserted"] + counts["updated"] + counts["unchanged"]
    if blocked:
        status = "blocked"
    elif not stored:
        status = "failed"
    else:
        status = "partial" if counts["errors"] else "success"
    metrics = {
        **context, **counts, **http.metrics(), "status": status, "duration_ms": round((monotonic() - clock) * 1000),
    }
    repository.record_run(metrics, started)
    log(logging.INFO, "collection_finished", **metrics)
    return 0 if status == "success" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="estatewatch")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("scrape").add_argument("source")
    args = parser.parse_args(argv)
    logger = setup_logging()
    try:
        source = load_source(args.source)
        if (
            source.code not in _ADAPTERS or not source.enabled or source.worker_language != "python"
            or source.implementation_status not in {"implemented", "verified"}
        ):
            raise ValueError("source_has_no_enabled_python_adapter")
        pages = bounded_setting("MAX_PAGES", source.max_pages)
        limit = bounded_setting("MAX_LISTINGS", source.max_listings)
        try:
            delay = int(os.getenv("HTTP_REQUEST_DELAY_MS") or source.request_delay_ms)
        except ValueError:
            raise ValueError("HTTP_REQUEST_DELAY_MS must be an integer") from None
        if not source.request_delay_ms <= delay <= 60_000:
            raise ValueError("HTTP_REQUEST_DELAY_MS must be at least the source minimum and at most 60000")
        with requests.Session() as session, connect() as database:
            http = HttpClient(
                session, os.getenv("HTTP_USER_AGENT") or "EstateWatchEngine/0.2 (bounded portfolio monitor)",
                timeout=(source.connect_timeout, source.read_timeout), delay=delay / 1000, retry=source.retry,
            )
            repository = Repository(database)
            host = urlsplit(source.base_url).hostname
            if host is None:
                raise ValueError("missing_source_host")
            with repository.collection_lock(host):
                return collect(source, repository, http, logger, pages, limit)
    except (ValueError, OSError, PersistenceError) as failure:
        reasons = str(failure) if type(failure) is ValueError else type(failure).__name__
        fields = {"type": type(failure).__name__, "reason": reasons}
        if isinstance(failure, PersistenceError):
            fields.update(reason=failure.operation, database_code=failure.code)
        logger.error("command_failed", extra={"event_context": fields})
        return 1
