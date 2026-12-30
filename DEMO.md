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

## P0.3 Century 21 verification

Observed on 2026-12-29 with PHP 8.3.38 and PHPUnit 12.5.52.

```sh
make sources
make test-php
make test-python
docker compose run --rm -T --no-deps php composer test -- --filter testRedesignKeepsCardExtraction
```

| Check | Observed result |
| --- | --- |
| PHP offline suite | 23 tests, 130 assertions, including existing Vinci and shared contract tests |
| Python offline suite | 47 passed, 2 deselected |
| XPath redesign regression | The earlier direct-child selector failed with `Invalid Century 21 card identity or title link`. The revised selector passed with 5 assertions. |

Replaying identical offline input reproduced the same source identity, URL and content hash. Offline fixture tests did not write to MySQL.

### P0.3 Century 21 live verification

The operator confirmed approval for live collection. The registry now reports `century21 php verified`. [Access conditions and verified selectors](docs/sources/century21.md)

```sh
make scrape SOURCE=century21 MAX_PAGES=2 MAX_LISTINGS=20
make scrape SOURCE=century21 MAX_PAGES=1 MAX_LISTINGS=3
make listings
make runs
```

| Run | Index pages | HTTP 200 | Validated | Inserted | Updated | Unchanged | Duration |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial | 2 | 20 | 18 | 18 | 0 | 0 | 45.271 s |
| Replay | 1 | 4 | 3 | 0 | 0 | 3 | 6.667 s |

Both runs reported zero retries and errors. The initial run logged 12,881,061 decoded bytes and the replay logged 2,446,241. MySQL held 18 live listings and 18 distinct source identities, each with one baseline snapshot. Last-seen advanced on the three replayed records. Both successful runs were stored. A read-only PHP check validated all 18 stored JSON records and matched their external IDs, references, URLs, exact monetary values and hashes to the database columns.

```sh
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE"' <<'SQL'
SELECT l.external_id, l.reference, l.amount, l.url, COUNT(s.id) AS snapshots,
       l.last_seen_at > l.first_seen_at AS observed_again
FROM listings l LEFT JOIN listing_snapshots s ON s.listing_id = l.id
WHERE l.source_code = 'century21'
GROUP BY l.id
ORDER BY l.external_id;
SELECT status, metrics->>'$.inserted' AS inserted, metrics->>'$.unchanged' AS unchanged
FROM scrape_runs WHERE source_code = 'century21' ORDER BY started_at;
SQL
```

## P0.4 RE/MAX live verification

On 2026-12-29, Chrome identified the public same-origin JSON listing POST. A minimal cURL probe returned two records, HTTP/2 200, 6,293 compressed body bytes, 25,945 decoded bytes and 0.271 s total. It preserved the UI filters and required no prefetch, session cookie, authentication or Chrome-specific headers. [Request inventory and mapping](docs/sources/remax.md)

```bash
docker compose build python
make sources
make scrape SOURCE=remax MAX_PAGES=2 MAX_LISTINGS=4
make scrape SOURCE=remax MAX_PAGES=2 MAX_LISTINGS=4
make listings
make runs
make logs SOURCE=remax
```

| Run | HTTP 200 | Validated | Inserted | Updated | Unchanged | Duration |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 2 | 4 | 4 | 0 | 0 | 4.175 s |
| Replay | 2 | 4 | 0 | 0 | 4 | 1.555 s |

Each run logged 63,637 decoded bytes and no retries or collection errors. The runs correspond to offsets 0 and 2 at page size 2. Stored values passed the shared JSON Schema and matched the identity, decimal amount, URL and content hash columns. All four last-seen values advanced and MySQL retained one snapshot per listing. The same database held 10 Vinci, 20 Immoland and 18 Century 21 listings. PHP independently validated the four RE/MAX records and reproduced their content hashes. `make logs SOURCE=remax` returns persisted run summaries. Per-listing validation warnings appear on stderr during collection.

| Command | Observed result |
| --- | --- |
| `make test-python` | 80 offline tests passed, including 33 RE/MAX tests and eight Immoland adapter tests. |
| `make test-python-db` | Three passed, including the mocked RE/MAX persistence and replay test. |
| `make test-php` | 23 passed, 130 assertions. |
| `make test-db` | One passed, 10 assertions. |
| `make sources` | RE/MAX reports `python verified`. |

The Python image reported Python 3.12.16, HTTPX 0.29.0 and pytest 9.2.0. The controlled comparison used local HTTP with two sanitized listings per response. JSON averaged 0.192 ms per parse and HTML 0.538 ms. The fixture JSON was 2,227 bytes per response versus 266 for two minimal HTML cards.

```bash
docker compose run --rm --no-deps -T -e PYTHONPATH=. python python tests/benchmark_remax.py
```

[Full benchmark and independent exercises](docs/learning/p0.4-network-extraction.md#performance-measurements)

## P0.5 — Tecnocasa and Selenium

Verified on 2026-12-30 in OrbStack on Darwin ARM64. Selenium Standalone 4.39.0, native `linux/arm64`; Chromium and ChromeDriver both 143.0.7499.169. PHP 8.3.38 passed its Composer platform check with ZIP and `php-webdriver/webdriver` 1.16.0.

```sh
make up
make migrate
make sources
make browser-up
make browser-health
docker compose exec -T selenium sh -c 'uname -m; chromium --version; chromedriver --version'
BROWSER_TEST_METRICS=1 make test-browser
make browser-benchmark
make browser-python
docker compose exec -T selenium curl -fsS http://localhost:4444/status
```

The controlled browser suite passed 5 tests and 68 assertions. It round-tripped two fictional records through canonical validation and MySQL twice, leaving the same two unique identities and baseline snapshots before deleting the fixture rows. The final controlled database replay took 336 ms. The timeout test produced sanitized HTML and a local screenshot in its temporary artifact directory. Selenium reported one available slot and zero active sessions after the suite. The optional Python client printed `demo-101` and `demo-102` with their visible titles and prices and released its slot. See the [browser comparison](docs/learning/p0.5-browser-automation.md#measurements) for timing and byte counts.

### PHP click-pagination exercise

```sh
make browser-exercise
docker compose exec -T selenium curl -fsS http://localhost:4444/status | jq '[.value.nodes[].slots[].session]'
```

The script printed `Ventes fictives à Grand Tunis`, then a JSON array with `ex-01` and `ex-02`, followed by a JSON array with `ex-01` through `ex-04` in discovery order. Selenium reported `[null]` immediately afterward. See the [playground selectors and batch behavior](docs/sources/playground-exercise.md).

### PHP stale-element debugging exercise

```sh
make browser-stale-reproduce
make browser-stale
```

The first command demonstrates `StaleElementReferenceException` when reading the saved card after clicking **Remplacer la première annonce**. The second waits for the old card to detach, then prints the replacement. Both readings show `demo-101`, `Appartement à El Menzah`, and `385 500 DT`.

### Explicit live reproduction

Review the [Tecnocasa access and scope notes](docs/sources/tecnocasa.md) before running.

```sh
BROWSER_DIAGNOSTICS=1 make scrape SOURCE=tecnocasa MAX_PAGES=1 MAX_LISTINGS=2
BROWSER_DIAGNOSTICS=1 make scrape SOURCE=tecnocasa MAX_PAGES=1 MAX_LISTINGS=2
make logs SOURCE=tecnocasa
make listings
```

| Observed run | Index / detail visits | Parsed / validated | Inserted | Unchanged | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| First | 1 / 2 | 2 / 2 | 2 | 0 | 6.310 s |
| Replay | 1 / 2 | 2 / 2 | 0 | 2 | 5.379 s |

Each run created one Selenium session. The read-only validation matched the persisted IDs, references, prices and content hashes to their canonical JSON. The live IDs were `72531` and `75034` with amounts `280000.000` and `710000.000` TND. Each retained its first-seen time and one snapshot, and its last-seen time advanced on replay. The database also contained Vinci, Immoland, Century 21 and RE/MAX listings.

### Verify live page 2 without fetching details

```sh
docker compose run --rm -T php php <<'PHP'
<?php
require 'vendor/autoload.php';
use EstateWatch\Browser\{BrowserConfig, BrowserSession};
use EstateWatch\Sources\Tecnocasa\{Adapter, Parser};

$session = new BrowserSession(BrowserConfig::environment());
try {
    $session->start();
    $adapter = new Adapter($session, new Parser(), 'https://www.tecnocasa.tn' . Parser::INDEX_PATH, 16, 1500);
    $cards = $adapter->discover(2);
    echo json_encode([
        'discovered' => count($cards),
        'unique' => count(array_unique(array_column($cards, 'id'))),
        'metrics' => $session->metrics(),
    ], JSON_THROW_ON_ERROR), PHP_EOL;
} finally {
    $session->quit();
}
PHP
```

The run returned 16 unique candidates using two browser navigations and two waits. It wrote no listing rows. Treat counts as observations on the investigation date.

### Regressions with the browser stopped

```sh
make browser-down
make test
make sources
make logs SOURCE=tecnocasa
```

PHP offline passed 28 tests and 157 assertions, including five Tecnocasa parser/mapper tests, existing Vinci and Century 21 suites, and shared contract checks. PHP MySQL passed one test and 10 assertions. Python passed 80 offline and three MySQL tests, including Immoland and RE/MAX. Registry and run reporting remained available with the browser services stopped.
