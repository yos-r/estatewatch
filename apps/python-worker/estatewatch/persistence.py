import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor

from estatewatch.contracts import compact_json, identity_key


class PersistenceError(RuntimeError):
    def __init__(self, operation: str, cause: pymysql.MySQLError) -> None:
        super().__init__(operation)
        self.operation = operation
        self.code = cause.args[0] if cause.args and isinstance(cause.args[0], int) else None


@contextmanager
def connect() -> Iterator[Connection]:
    try:
        database = pymysql.connect(
            host=os.getenv("DB_HOST", "127.0.0.1"), port=int(os.getenv("DB_PORT", "3306")),
            user=os.getenv("DB_USER", "estatewatch"), password=os.getenv("DB_PASSWORD", "estatewatch-local"),
            database=os.getenv("DB_NAME", "estatewatch"), charset="utf8mb4", cursorclass=DictCursor,
            connect_timeout=5, read_timeout=15, write_timeout=15, autocommit=True,
            init_command="SET time_zone = '+00:00', SESSION innodb_lock_wait_timeout = 5",
        )
    except pymysql.MySQLError as error:
        raise PersistenceError("database_connect", error) from None
    with database:
        yield database


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="microseconds") + "Z"


class Repository:
    def __init__(self, database: Connection) -> None:
        self.database = database

    @contextmanager
    def collection_lock(self, host: str) -> Iterator[None]:
        name = f"estatewatch:{host}"
        try:
            with self.database.cursor() as cursor:
                cursor.execute("SELECT GET_LOCK(%s, 0) AS acquired", (name,))
                acquired = cursor.fetchone()["acquired"]
        except pymysql.MySQLError as error:
            raise PersistenceError("collection_lock", error) from None
        if acquired != 1:
            raise ValueError("a_collection_is_already_running_for_this_host")
        try:
            yield
        finally:
            if self.database.open:
                try:
                    with self.database.cursor() as cursor:
                        cursor.execute("SELECT RELEASE_LOCK(%s)", (name,))
                except pymysql.MySQLError as error:
                    raise PersistenceError("collection_unlock", error) from None

    def save(self, record: dict) -> str:
        source = record["source"]
        identity = identity_key(source)
        listing_data = (
            source["external_id"], source["reference"], source["url"], record["title"],
            record["pricing"]["amount"], record["pricing"]["currency"], record["metadata"]["content_hash"],
        )
        content_hash = listing_data[-1]
        try:
            self.database.begin()
            try:
                with self.database.cursor() as cursor:
                    cursor.execute(
                        """INSERT INTO listings
                        (source_code, identity_key, external_id, reference, url, title, amount, currency,
                         content_hash, first_seen_at, last_seen_at, record)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), %s)
                        ON DUPLICATE KEY UPDATE id = id""",
                        (source["code"], identity, *listing_data, compact_json(record)),
                    )
                    inserted = cursor.rowcount == 1
                    cursor.execute(
                        """SELECT id, content_hash, first_seen_at,
                                  GREATEST(last_seen_at, UTC_TIMESTAMP(6)) AS seen_at
                           FROM listings WHERE source_code = %s AND identity_key = %s FOR UPDATE""",
                        (source["code"], identity),
                    )
                    row = cursor.fetchone()
                    first_seen = row["first_seen_at"]
                    seen = first_seen if inserted else row["seen_at"]
                    stored_record = {
                        **record,
                        "lifecycle": {**record["lifecycle"], "first_seen_at": _iso(first_seen), "last_seen_at": _iso(seen)},
                    }
                    payload = compact_json(stored_record)
                    cursor.execute(
                        """UPDATE listings SET external_id = %s, reference = %s, url = %s, title = %s,
                                  amount = %s, currency = %s, content_hash = %s, last_seen_at = %s, record = %s
                           WHERE id = %s""",
                        (*listing_data, seen, payload, row["id"]),
                    )
                    changed = row["content_hash"] != content_hash
                    if inserted or changed:
                        cursor.execute(
                            """INSERT INTO listing_snapshots (listing_id, seen_at, content_hash, amount, record)
                               VALUES (%s, %s, %s, %s, %s)""",
                            (row["id"], seen, content_hash, record["pricing"]["amount"], payload),
                        )
                self.database.commit()
            except BaseException:
                if self.database.open:
                    try:
                        self.database.rollback()
                    except pymysql.MySQLError:
                        self.database.close()
                raise
        except pymysql.MySQLError as error:
            raise PersistenceError("listing_write", error) from None
        return "inserted" if inserted else "updated" if changed else "unchanged"

    def has_inventory(self, source: str) -> bool:
        try:
            with self.database.cursor() as cursor:
                cursor.execute("SELECT 1 FROM listings WHERE source_code = %s LIMIT 1", (source,))
                return cursor.fetchone() is not None
        except pymysql.MySQLError as error:
            raise PersistenceError("inventory_read", error) from None

    def record_run(self, metrics: dict, started_at: datetime) -> None:
        try:
            with self.database.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO scrape_runs (id, source_code, started_at, finished_at, status, metrics)
                       VALUES (%s, %s, %s, UTC_TIMESTAMP(6), %s, %s)""",
                    (metrics["run_id"], metrics["source"], started_at, metrics["status"], compact_json(metrics)),
                )
        except pymysql.MySQLError as error:
            raise PersistenceError("run_write", error) from None
