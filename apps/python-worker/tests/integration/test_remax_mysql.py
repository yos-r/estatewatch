import json
import logging
import os
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest

from estatewatch.cli import collect
from estatewatch.config import SHARED, load_source
from estatewatch.contracts import ListingContract
from estatewatch.httpx_client import HttpxClient
from estatewatch.persistence import Repository, connect

pytestmark = [
    pytest.mark.mysql,
    pytest.mark.skipif(os.getenv("ESTATEWATCH_TEST_MYSQL") != "1", reason="requires the local migrated MySQL service"),
]


def test_remax_fixture_replay_reuses_source_scoped_mysql_persistence(caplog):
    source = load_source("remax")
    data = json.loads((SHARED / "fixtures/remax/page1.json").read_text())
    identity = str(uuid4())
    hit = data["value"][0]
    hit["content"]["ListingKey"] = identity
    body = json.dumps({"@odata.count": 1, "value": [hit]})
    caplog.set_level(logging.INFO)
    with (
        connect() as database, database.cursor() as cursor,
        httpx.Client(
            base_url=source.base_url,
            transport=httpx.MockTransport(lambda _: httpx.Response(
                200, headers={"Content-Type": "application/json"}, content=body.encode(),
            )),
        ) as client,
    ):
        repository = Repository(database)
        http = HttpxClient(client, delay=0, retry=source.retry)

        def listing():
            cursor.execute(
                "SELECT * FROM listings WHERE source_code = %s AND identity_key = %s", (source.code, f"id:{identity}"),
            )
            return cursor.fetchone()

        def replay():
            assert collect(source, repository, http, logging.getLogger(__name__), 1, 2) == 0
            return next(
                entry.event_context for entry in reversed(caplog.records) if entry.getMessage() == "collection_finished"
            )

        try:
            first = replay()
            row = listing()
            assert first["inserted"] == 1
            assert row["amount"] == Decimal("1234.567")
            assert row["first_seen_at"] == row["last_seen_at"]
            assert replay()["unchanged"] == 1
            repeated = listing()
            assert repeated["id"] == row["id"]
            assert repeated["first_seen_at"] == row["first_seen_at"]
            assert repeated["last_seen_at"] > row["last_seen_at"]
            assert repeated["content_hash"] == row["content_hash"]
            ListingContract().validate(json.loads(repeated["record"]))
            cursor.execute("SELECT COUNT(*) AS count FROM listing_snapshots WHERE listing_id = %s", (row["id"],))
            assert cursor.fetchone()["count"] == 1
        finally:
            if row := listing():
                cursor.execute("DELETE FROM listing_snapshots WHERE listing_id = %s", (row["id"],))
                cursor.execute("DELETE FROM listings WHERE id = %s", (row["id"],))
            for entry in caplog.records:
                if entry.getMessage() == "collection_started":
                    cursor.execute("DELETE FROM scrape_runs WHERE id = %s", (entry.event_context["run_id"],))
