import json
import logging
import os
from decimal import Decimal
from uuid import uuid4

import pytest

from estatewatch.cli import collect
from estatewatch.contracts import ListingContract, content_hash
from estatewatch.persistence import PersistenceError, Repository, connect

pytestmark = [
    pytest.mark.mysql,
    pytest.mark.skipif(os.getenv("ESTATEWATCH_TEST_MYSQL") != "1", reason="requires the local migrated MySQL service"),
]


def test_host_lock_excludes_another_connection():
    host = f"{uuid4().hex}.test"
    with connect() as first, connect() as second, second.cursor() as cursor:
        with Repository(first).collection_lock(host):
            cursor.execute("SELECT GET_LOCK(%s, 0) AS acquired", (f"estatewatch:{host}",))
            assert cursor.fetchone()["acquired"] == 0
        cursor.execute("SELECT GET_LOCK(%s, 0) AS acquired", (f"estatewatch:{host}",))
        assert cursor.fetchone()["acquired"] == 1


def test_fixture_collection_and_replay(read_fixture, source, caplog):
    identity = str(int(uuid4().hex[:12], 16))
    url = f"{source.base_url}/bien/details/{identity}-fixture"

    class FixtureHttp:
        price = "1234.567"

        def html(self, request_url):
            if request_url == source.entry_point:
                html = read_fixture("index.html")
            elif request_url == url:
                html = read_fixture("detail.html")
            else:
                pytest.fail("unexpected fixture URL")
            return (
                html.replace("900101", identity)
                .replace("1&nbsp;234,567", self.price.replace(".", ","))
                .replace("1&#8239;234,567", self.price.replace(".", ","))
                .replace("1234.567", self.price)
            )

        def metrics(self):
            return {"requests": 0, "retries": 0, "decoded_bytes": 0, "request_ms": 0, "statuses": {}}

    caplog.set_level(logging.INFO)
    logger = logging.getLogger(__name__)
    http = FixtureHttp()
    with connect() as database, database.cursor() as cursor:
        repository = Repository(database)

        def listing():
            cursor.execute(
                "SELECT * FROM listings WHERE source_code = %s AND identity_key = %s",
                (source.code, f"id:{identity}"),
            )
            return cursor.fetchone()

        def replay():
            assert collect(source, repository, http, logger, 1, 1) == 0
            return next(
                entry.event_context for entry in reversed(caplog.records) if entry.getMessage() == "collection_finished"
            )

        try:
            first = replay()
            row = listing()
            assert row["url"] == url
            assert row["external_id"] == identity
            assert row["amount"] == Decimal("1234.567")
            assert row["first_seen_at"] == row["last_seen_at"]
            assert first["inserted"] == 1
            assert replay()["unchanged"] == 1
            repeated = listing()
            assert repeated["id"] == row["id"]
            assert repeated["first_seen_at"] == row["first_seen_at"]
            assert repeated["last_seen_at"] > row["last_seen_at"]
            cursor.execute("SELECT COUNT(*) AS count FROM listing_snapshots WHERE listing_id = %s", (row["id"],))
            assert cursor.fetchone()["count"] == 1
            http.price = "2345.678"
            assert replay()["updated"] == 1
            changed = listing()
            assert changed["amount"] == Decimal("2345.678")
            saved = json.loads(changed["record"])
            ListingContract().validate(saved)
            assert saved["pricing"]["amount"] == "2345.678"
            assert saved["pricing"]["previous_amount"] is None
            cursor.execute("SELECT COUNT(*) AS count FROM listing_snapshots WHERE listing_id = %s", (row["id"],))
            assert cursor.fetchone()["count"] == 2
            cursor.execute("SELECT metrics FROM scrape_runs WHERE id = %s", (first["run_id"],))
            assert json.loads(cursor.fetchone()["metrics"]) == first
        finally:
            fixture_row = listing()
            if fixture_row:
                cursor.execute("DELETE FROM listing_snapshots WHERE listing_id = %s", (fixture_row["id"],))
                cursor.execute("DELETE FROM listings WHERE id = %s", (fixture_row["id"],))
            run_ids = {
                entry.event_context["run_id"] for entry in caplog.records
                if entry.getMessage() == "collection_started"
            }
            cursor.executemany("DELETE FROM scrape_runs WHERE id = %s", [(identifier,) for identifier in run_ids])


def test_snapshot_constraint_rolls_back_listing_change():
    code = f"test_{uuid4().hex[:10]}"
    record = ListingContract().blank()
    record["source"].update(code=code, external_id="fixture", url="https://fixture.test/listing")
    record["title"] = "Fictional"
    record["pricing"]["amount"] = "300000.000"
    original_hash = content_hash(record)
    record["metadata"]["content_hash"] = original_hash
    with connect() as database, database.cursor() as cursor:
        repository = Repository(database)
        cursor.execute("INSERT INTO sources (code, display_name) VALUES (%s, 'Rollback fixture')", (code,))
        try:
            cursor.execute("""CREATE TEMPORARY TABLE listing_snapshots (
                id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, listing_id BIGINT UNSIGNED NOT NULL,
                seen_at DATETIME(6) NOT NULL, content_hash CHAR(64) NOT NULL,
                amount DECIMAL(16,3), record JSON NOT NULL, CHECK (amount <> 280000.000)
            ) ENGINE=InnoDB""")
            assert repository.save(record) == "inserted"
            record["pricing"]["amount"] = "280000.000"
            record["metadata"]["content_hash"] = content_hash(record)
            with pytest.raises(PersistenceError) as error:
                repository.save(record)
            assert error.value.code == 3819
            cursor.execute("SELECT amount, content_hash FROM listings WHERE source_code=%s", (code,))
            assert cursor.fetchone() == {"amount": Decimal("300000.000"), "content_hash": original_hash}
            cursor.execute("SELECT amount FROM listing_snapshots")
            assert cursor.fetchall() == [{"amount": Decimal("300000.000")}]
        finally:
            cursor.execute("DROP TEMPORARY TABLE IF EXISTS listing_snapshots")
            cursor.execute("DELETE FROM listings WHERE source_code=%s", (code,))
            cursor.execute("DELETE FROM sources WHERE code=%s", (code,))
