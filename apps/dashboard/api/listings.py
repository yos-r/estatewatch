import csv
import io
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pymysql.cursors import SSDictCursor

from models import Listing, ListingDetail, ListingFilters, Page, Pagination
from store import canonical, db, page, rows, safe_url

router = APIRouter(prefix="/api/listings", tags=["listings"])
TRANSACTION = "JSON_VALUE(l.record, '$.transaction_type')"
PROPERTY = "JSON_VALUE(l.record, '$.property_type')"
LOCALITY = "JSON_VALUE(l.record, '$.location.locality')"
GOVERNORATE = "JSON_VALUE(l.record, '$.location.governorate')"
AREA = "JSON_VALUE(l.record, '$.dimensions.total_area_m2' RETURNING DECIMAL(14,3) NULL ON ERROR)"
MISSING = {"price": "l.amount", "property_type": PROPERTY, "locality": LOCALITY, "external_id": "l.external_id", "total_area": AREA}

PRICE_CHANGES = """SELECT listing_id, seen_at, amount,
    LAG(amount) OVER (PARTITION BY listing_id ORDER BY id) AS previous_amount,
    ROW_NUMBER() OVER (PARTITION BY listing_id ORDER BY id) AS sequence_number
    FROM listing_snapshots"""
PRICE_DIFF = "changes.sequence_number > 1 AND NOT (changes.amount <=> changes.previous_amount)"
SELECT = f"""l.id, l.source_code, l.title, l.external_id, l.reference, l.url, l.amount, l.currency,
    l.first_seen_at, l.last_seen_at, {TRANSACTION} AS transaction_type, {PROPERTY} AS property_type,
    {LOCALITY} AS locality, {GOVERNORATE} AS governorate, {AREA} AS total_area"""


def where(filters):
    clauses, args = [], []

    def add(sql, value):
        if value is not None:
            clauses.append(sql)
            args.append(value)

    add("l.source_code = %s", filters.source)
    add(TRANSACTION + " = %s", filters.transaction)
    add(PROPERTY + " = %s", filters.property_type)
    add("l.amount >= %s", filters.price_min)
    add("l.amount <= %s", filters.price_max)
    add(AREA + " >= %s", filters.area_min)
    add(AREA + " <= %s", filters.area_max)
    add("l.last_seen_at >= %s", filters.seen_from)
    add("l.last_seen_at < %s", filters.seen_to + timedelta(days=1) if filters.seen_to else None)

    for term, fields in [(filters.q.strip(), ["l.title", "l.reference", "l.external_id"]),
                         (filters.location.strip(), [LOCALITY, GOVERNORATE,
                          "JSON_VALUE(l.record, '$.location.delegation')",
                          "JSON_VALUE(l.record, '$.location.raw_location')"])]:
        if term:
            pattern = "%" + term.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            conditions = [f"{field} COLLATE utf8mb4_0900_ai_ci LIKE %s ESCAPE '!'" for field in fields]
            clauses.append("(" + " OR ".join(conditions) + ")")
            args.extend([pattern] * len(fields))

    if filters.missing:
        clauses.append(MISSING[filters.missing] + " IS NULL")
    if filters.price_changed:
        recent = " AND changes.seen_at >= %s" if filters.price_change_hours else ""
        clauses.append(f"l.id IN (SELECT listing_id FROM ({PRICE_CHANGES}) changes WHERE {PRICE_DIFF}{recent})")
        if filters.price_change_hours:
            args.append(datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=int(filters.price_change_hours)))

    column = {"last_seen": "l.last_seen_at", "first_seen": "l.first_seen_at", "title": "l.title",
              "price": "l.amount", "area": AREA, "source": "l.source_code"}[filters.sort]
    direction = filters.direction.upper()
    return clauses, args, f"{column} IS NULL, {column} {direction}, l.id {direction}"


def listing(row):
    row["amount"] = format(row["amount"], ".3f") if row["amount"] is not None else None
    row["url"] = safe_url(row["url"])
    for key in ("first_seen_at", "last_seen_at"):
        if isinstance(row[key], datetime):
            row[key] = row[key].replace(tzinfo=UTC)
    if "record" in row:
        row["record"] = canonical(json.loads(row["record"]))
    return row


@router.get("", response_model=Page[Listing])
def listings(filters: Annotated[ListingFilters, Query()]):
    clauses, args, order = where(filters)
    with db() as conn:
        result = page(conn, select=SELECT, table="listings l", filters=clauses, args=args, order=order,
                      limit=filters.limit, offset=filters.offset)
    result["items"] = [listing(row) for row in result["items"]]
    return result


@router.get("/export/{kind}")
def export(kind: str, filters: Annotated[ListingFilters, Query()]):
    if kind not in {"csv", "json"}:
        raise HTTPException(404, "Unknown export format")
    clauses, args, order = where(filters)
    sql = f"SELECT {SELECT}{', l.record' if kind == 'json' else ''} FROM listings l"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY " + order
    conn = db()
    cursor = conn.cursor(SSDictCursor)
    try:
        cursor.execute(sql, args)
    except BaseException:
        conn.close()
        raise

    def emit():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        fields = list(Listing.model_fields)
        try:
            if kind == "json":
                yield "["
            else:
                writer.writerow(fields)
                yield buffer.getvalue()
            for index, raw in enumerate(cursor):
                row = listing(raw)
                data = Listing.model_validate(row).model_dump(mode="json")
                if kind == "json":
                    data["record"] = row["record"]
                    yield ("," if index else "") + json.dumps(data, ensure_ascii=False)
                else:
                    buffer.seek(0)
                    buffer.truncate()
                    writer.writerow([csv_cell(data[key]) for key in fields])
                    yield buffer.getvalue()
            if kind == "json":
                yield "]"
        finally:
            conn.close()

    return StreamingResponse(emit(), media_type="application/json" if kind == "json" else "text/csv",
                             headers={"Content-Disposition": f'attachment; filename="estatewatch-listings.{kind}"'})


def csv_cell(value):
    if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))):
        return "'" + value
    return value


@router.get("/{listing_id}", response_model=ListingDetail)
def detail(listing_id: int, pagination: Annotated[Pagination, Query()]):
    with db() as conn:
        found = rows(conn, f"SELECT {SELECT}, l.record FROM listings l WHERE l.id = %s", (listing_id,))
        if not found:
            raise HTTPException(404, "Listing not found")
        snapshots = page(conn, select="id, seen_at, content_hash, amount, record", table="listing_snapshots",
                         filters=["listing_id = %s"], args=[listing_id], order="id DESC",
                         limit=pagination.limit, offset=pagination.offset)
    for snap in snapshots["items"]:
        snap["amount"] = format(snap["amount"], ".3f") if snap["amount"] is not None else None
        snap["record"] = canonical(json.loads(snap["record"]))
    return {**listing(found[0]), "snapshots": snapshots}
