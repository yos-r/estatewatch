# P0.1 live demo

Start MySQL, build the worker and apply the migrations from the repository root.

```sh
make up
make migrate
make sources
make test
```

Review [Vinci's investigation](docs/sources/vinci.md) before running the bounded live smoke. Repeat the same command while the first three results are stable.

```sh
make scrape SOURCE=vinci MAX_PAGES=1 MAX_LISTINGS=3
make scrape SOURCE=vinci MAX_PAGES=1 MAX_LISTINGS=3
make listings
make runs
```

On 2026-12-29 the first run inserted three records and the second reported three unchanged. Both fetched one index and three detail pages, all HTTP 200. A later rerun may see different listings, or report updates if the site changes them.

| Vinci ID | Reference | TND | Stored detail URL |
| --- | --- | ---: | --- |
| 944 | REF-758BA7 | 1500.000 | [Detail](https://vincigroup.io/proprietes/a-louer-s2-a-riadh-andalous) |
| 945 | REF-A42672 | 1350.000 | [Detail](https://vincigroup.io/proprietes/appartement-s4-a-louer-a-riadh-andalous) |
| 946 | REF-A34377 | 845000.000 | [Detail](https://vincigroup.io/proprietes/a-vendre-villa-a-riadh-andalous-1) |

Inspect the baseline snapshots and first-seen versus last-seen in MySQL. The recorded run produced one snapshot per ID and advanced all three last-seen values.

```sh
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE"' <<'SQL'
SELECT l.external_id, l.reference, l.amount, COUNT(h.id) AS snapshots,
       l.last_seen_at > l.first_seen_at AS seen_twice
FROM listings l
LEFT JOIN listing_snapshots h ON h.listing_id = l.id
WHERE l.source_code = 'vinci'
GROUP BY l.id
ORDER BY l.external_id;
SQL
```

For a reproducible example of a price change, run `make test-db`. It exercises a synthetic listing written at 1200.375 TND and then 1300.125 TND and verifies the two snapshot values. Its synthetic test source is cleaned up afterward.

## P0.2 Immoland verification

Build and test with Docker Compose. These commands run from the repository root.

```sh
docker compose build python
docker image inspect estatewatch-python --format '{{.Os}}/{{.Architecture}}'
docker compose run --rm -T --no-deps python python --version
docker compose run --rm -T --no-deps python python -m pip check
make migrate
make sources
make test
```

Observed on 2026-12-29. The image built as `linux/arm64` with Python 3.12.16 and pip reported `No broken requirements found.` Direct libraries were Requests 2.34.2, urllib3 2.8.1, Beautiful Soup 4.15.0, lxml 6.2.1, Pydantic 2.14.4, jsonschema 4.26.0, PyMySQL 1.2.4 and pytest 9.2.0. The existing MySQL 8.4 service handled both workers.

| Command | Observed result |
| --- | --- |
| `make test-php` | 11 tests, 66 assertions |
| `make test-db` | 1 test, 10 assertions |
| `make test-python` | 47 passed, 2 deselected |
| `make test-python-db` | 2 passed, 47 deselected |

The Python tests mocked HTTP, used sanitized source fixtures and replayed fixture input through the existing MySQL instance. The replay preserved identity, first-seen and the baseline snapshot, then created one new snapshot for a price change. The MySQL tests also verified the shared host lock name. Fixture records and run rows were cleaned up. Shared fixture tests in both languages covered prices, areas, typology, taxonomy, valid and invalid canonical records, hash and URL fallback identity. As an additional storage check, PHP read, schema-validated and re-hashed 14 Python listings from MySQL. Python did the same for 10 previously stored PHP listings. Their persisted identity keys also matched the worker expectations.

### Live Immoland smoke

Review [Immoland's investigation](docs/sources/immoland.md) before running these commands. Results depend on the current index.

```sh
make scrape SOURCE=immoland MAX_PAGES=2 MAX_LISTINGS=14
make scrape SOURCE=immoland MAX_PAGES=1 MAX_LISTINGS=3
make listings
make runs
```

| Run | Index pages | HTTP 200 | Validated | Inserted | Updated | Unchanged | Duration |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial | 2 | 16 | 14 | 14 | 0 | 0 | 19.597 s |
| Repeat subset | 1 | 4 | 3 | 0 | 0 | 3 | 4.290 s |

The initial run logged 1,124,767 decoded response bytes, and the repeat logged 292,528. Both reported zero retries and zero errors. MySQL held 14 Immoland rows with distinct source-scoped identities, non-null external IDs and their public detail URLs. All 14 rows had one snapshot. Three rows advanced last-seen past their initial snapshot time.

| Immoland ID | Reference | TND | Stored detail URL |
| --- | --- | ---: | --- |
| 143261 | Ref4616a | 1650.000 | [Rental](https://www.immoland.tn/bien/details/143261-appartement-s-2-avec-terrasse) |
| 142389 | Ref4564a | 350000.000 | [Sale](https://www.immoland.tn/bien/details/142389-appartement-s-2-au-rez-de-chaussee-de-127m2-a-ennasr-2) |
| 136503 | Ref4295a | 2400.000 | [Second-page detail](https://www.immoland.tn/bien/details/136503-duplex-s-3-avec-jardin) |

```sh
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE"' <<'SQL'
SELECT l.external_id, l.reference, l.amount, l.url, COUNT(h.id) AS snapshots,
       l.last_seen_at > MIN(h.seen_at) AS observed_after_baseline
FROM listings l JOIN listing_snapshots h ON h.listing_id = l.id
WHERE l.source_code = 'immoland'
GROUP BY l.id
ORDER BY l.external_id;
SQL
```
