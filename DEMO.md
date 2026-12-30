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

## P0.6 local reliability lab

Run from the repository root. Build the existing worker images first with `make up` on a fresh checkout. Use an ignored file to supply a generated development password.

```sh
mkdir -p var/reliability
chmod 700 var/reliability
(umask 077; test -f var/reliability/lab.env ||
  printf 'ESTATEWATCH_PROXY_USER=lab\nESTATEWATCH_PROXY_PASSWORD=%s\n' "$(openssl rand -hex 16)" > var/reliability/lab.env)
set -a
. ./var/reliability/lab.env
set +a
make proxy-up
make proxy-health
```

Direct HTTP, authenticated HTTP, missing credentials, invalid credentials and verified HTTPS CONNECT can be compared with these commands. Keep the two trust files under the ignored local directory. The local CA is supplied only for the local endpoint.

```sh
PROXY="http://127.0.0.1:${PROXY_A_PORT:-8311}"
curl --noproxy '*' -fsS --max-time 3 http://127.0.0.1:8095/health
curl --noproxy '' -fsS --max-time 3 -x "$PROXY" \
  -U "$ESTATEWATCH_PROXY_USER:$ESTATEWATCH_PROXY_PASSWORD" http://playground:8000/health
curl --noproxy '' -sS --max-time 3 -x "$PROXY" -D - -o /dev/null \
  http://playground:8000/health | grep -Ei '^HTTP|^Proxy-Authenticate'
curl --noproxy '' -sS --max-time 3 -x "$PROXY" -U "$ESTATEWATCH_PROXY_USER:invalid" \
  -o /dev/null -w 'HTTP=%{http_code}\n' http://playground:8000/health
curl --noproxy '' -fsS --max-time 3 -x "$PROXY" \
  -U "$ESTATEWATCH_PROXY_USER:$ESTATEWATCH_PROXY_PASSWORD" --cacert var/reliability/ca.pem \
  -w '\nCONNECT=%{http_connect} origin=%{http_code} verify=%{ssl_verify_result}\n' https://tls-origin:8443/
make proxy-logs
```

The PHP cURL equivalent can be run inside the existing worker with the development variables exported as above.

```sh
docker compose run --rm -T --no-deps -v ./var/reliability/ca.pem:/lab/ca.pem:ro php php <<'PHP'
<?php
$handle = curl_init('https://tls-origin:8443/');
curl_setopt_array($handle, [
    CURLOPT_PROXY => 'http://proxy-a:3128',
    CURLOPT_NOPROXY => '',
    CURLOPT_PROXYUSERPWD => getenv('ESTATEWATCH_PROXY_USER') . ':' . getenv('ESTATEWATCH_PROXY_PASSWORD'),
    CURLOPT_CONNECTTIMEOUT_MS => 1500,
    CURLOPT_TIMEOUT_MS => 3000,
    CURLOPT_CAINFO => '/lab/ca.pem',
    CURLOPT_SSL_VERIFYPEER => true,
    CURLOPT_SSL_VERIFYHOST => 2,
    CURLOPT_RETURNTRANSFER => true,
]);
if (curl_exec($handle) === false) {
    printf("cURL failure %d\n", curl_errno($handle));
    exit(1);
}
printf("CONNECT=%d origin=%d\n", curl_getinfo($handle, CURLINFO_HTTP_CONNECTCODE), curl_getinfo($handle, CURLINFO_RESPONSE_CODE));
PHP
```

Observe an outage with `docker compose stop proxy-a`. Repeat the authenticated HTTP probe against A, then against `http://127.0.0.1:${PROXY_B_PORT:-8312}`. Restore A with `docker compose start --wait proxy-a` and check `make proxy-health`. For automated pool verification, `make test-fault` disables the local listener in front of A while a Python pool is active, then re-enables it and exercises cooldown recovery.

```sh
make fault-up
docker compose exec -T toxiproxy /toxiproxy-cli toxic add -n manual-delay -t latency -a latency=800 origin
docker compose run --rm -T --no-deps python python -c \
  'import requests; requests.Session().get("http://toxiproxy:8666/health", timeout=(0.16, 0.16))'
docker compose exec -T toxiproxy /toxiproxy-cli toxic remove -n manual-delay origin
make test-fault
```

Run the integration groups sequentially when they share the same lab service. The browser has one Grid slot. Stop the optional services with `make proxy-down` and `make fault-down` when finished.

```sh
make test
make test-reliability
make test-http-lab
make test-proxy
make test-fault
make test-browser-proxy
make test-browser
make sources
make runs
make listings
make logs SOURCE=immoland
make snapshots SOURCE=immoland
```

### Observed local outcomes

| Scenario | Result |
| --- | --- |
| A | Local Immoland-strategy collection observed two 500s before the index succeeded, then fetched the detail. Four requests, two retries, one listing inserted and one baseline snapshot. Guzzle also recovered after two 500s. |
| B | Guzzle and HTTPX honored a 1-second Retry-After. Recorded totals were about 1.00–1.01 seconds and one retry each. |
| C | cURL received 407 and a Basic proxy challenge without credentials. Invalid authentication returned 407. Guzzle, Requests and HTTPX classified both HTTP and CONNECT failures as proxy authentication failures and recorded zero retries. Untrusted TLS failed verification. |
| D | Stopping Squid A made host cURL exit 7. B still returned `ok`. Restoring A returned all three instances to healthy. In the pool test the broken route was excluded, B served the request, and a later successful probe restored A. |
| E | Toxiproxy applied 800 ms of latency. Guzzle and Requests observed two read timeouts and one retry with a 350 ms request budget, with a few milliseconds of timer/scheduling overhead. The bandwidth run delivered 32 KiB in roughly 2.1 s at 16 KB/s using the lab toxic. Reset and listener disable/restore checks passed. |
| F | The changed selector gave `failed / parsing_failure`. An empty envelope after prior inventory gave `failed / unexpected_empty`. The existing row, amount and hash were preserved. |
| G | Replay discovered two occurrences of the same ID and stored one unchanged observation. One duplicate, zero snapshots, one current row. |
| H | A price change from 300000.000 to 280000.000 updated that row and created exactly one new snapshot. PHP and Python agreed on both version hashes. |
| I | Persistent detail failure produced a partial run with one unchanged record, one rejected detail, five total requests and two retries. A missing title also yielded a partial run. |
| J | The 403 run was blocked after one request and zero retries. The inventory was preserved. |

The Selenium document and image appeared as separate Squid `TCP_MISS/200` events. The authenticated proxy separately recorded `TCP_DENIED/407` for a browser session configured with the W3C host and port alone. The direct TLS probe reported `CONNECT=200 origin=200 verify=0`. Requests and HTTPX reused an upstream TCP connection for consecutive HTTPS requests within each client. Both DB integrations injected a failing snapshot constraint and verified rollback of the current listing amount and hash.

A redacted attempt event recorded by the lab:

```json
{"message":"http_failure","context":{"run_id":"local-test","operation":"GET","url":"http://playground:8000","status":407,"attempt":1,"proxy_id":"proxy-a","category":"proxy_authentication_failure","duration_ms":1,"retry_after_seconds":null},"level_name":"WARNING"}
```

Inspect the [walkthrough](docs/learning/p0.6-reliability-and-proxies.md) and [independent exercises](docs/learning/p0.6-exercises.md).

### Regression and integration results

| Command | Observed local result |
| --- | --- |
| `make test` | PHP offline 33 tests, 176 assertions. PHP MySQL 2 tests, 15 assertions. Python offline 102 tests. Python MySQL 4 tests. |
| `make test-reliability` | PHP 10 tests, 58 assertions. Python 30 tests. These are subsets of the offline suites. |
| `make test-http-lab` | PHP 1 test, 9 assertions. Python 2 tests. |
| `make test-proxy` | PHP 1 test, 21 assertions. Python 2 tests. |
| `make test-fault` | PHP 1 test, 6 assertions. Python 2 tests. |
| `make test-browser-proxy` | PHP 2 tests, 3 assertions, plus three fresh Squid log matches. |
| `make test-browser` | PHP 5 tests, 69 assertions on the final run. |

The browser cleanup assertions poll the Grid's session registry for up to three seconds because Grid releases a slot asynchronously after DELETE returns. In early fault experiments, deleting a latency toxic on a closed Squid connection delayed the Toxiproxy control API. The final slow-proxy test creates and deletes a short-lived listener instead. Both were local test adjustments.

### Changed files by area

| Area | Created or changed |
| --- | --- |
| Local lab and CLI | `compose.yaml`, `Makefile`, `.env.example`, `.gitignore`, `infrastructure/reliability/`, `apps/playground/router.php`, and `apps/playground/reliability.php`. |
| PHP | Shared `Http/`, `Browser/`, `Normalization/`, `Persistence/`, `Collection.php`, Century 21 pagination and `bin/estatewatch`. Added `QualityTest.php` and `ReliabilityLabTest.php`, and extended transport, browser, hash and MySQL tests. |
| Python | Shared Requests and HTTPX wrappers, `reliability.py`, `proxy_pool.py`, `quality.py`, contracts, config, logging, persistence and CLI. Updated Immoland pagination and RE/MAX row handling. Added reliability unit and lab suites, and extended existing HTTP, contract, RE/MAX and DB tests. |
| Shared evidence | Extended `shared/fixtures/normalization/record.json` with price-change hashes. |
| Documentation | `README.md`, `PROGRESS.md`, `LEARNING.md`, `INTERVIEW.md`, `LIMITATIONS.md`, `DEMO.md`, a new playground source note, walkthrough and exercise set. |

The new runtime infrastructure uses a local Debian image with Squid, `apache2-utils` and cURL, Toxiproxy 2.12.0, and a standard-library Python TLS origin. Squid and Toxiproxy were inspected as ARM64 images. Local certificate generation uses OpenSSL on the host. Existing worker dependencies and the database schema required no additional packages or migration.

## P1.1 RabbitMQ queue lab

### Reproduce the automated scenarios

```sh
make test-queue
make test
make test-browser
make test-http-lab
make broker-up
make broker-health
docker image inspect rabbitmq:4.2.5-management --format '{{.Os}}/{{.Architecture}}'
```

The queue suite needs Docker Compose, Make and host Python 3. It builds the two worker images, creates a uniquely named fixture-only Compose project, and uses its own broker and database volumes. Port 15673 is the default for the fixture management API. Set ESTATEWATCH_QUEUE_TEST_PORT if it is in use. The fixture project is removed after the run. Published fixture limits and the dedicated origin make this integration independent of public websites.

### Observed on Apple Silicon

RabbitMQ reported 4.2.5 and the running Linux container reported aarch64. Docker reported linux/arm64 for the image, and broker listener health passed. Port 5672 was internal to Compose and the primary management port was bound to 127.0.0.1.

| Scenario | Measured result |
| --- | --- |
| A/B Decoupling and routing | Both queues had one ready message with workers stopped. Starting Python drained Immoland while the Vinci delivery remained ready. PHP then completed Vinci. Each run carried the matching job ID. |
| C Prefetch and ACK | With two pending PHP commands, the ready/unacked pair changed from (2, 0) to (1, 1). A worker held only one delivery even while its second detail response was delayed. Both positive settlements eventually drained the queue. |
| D Crash and redelivery | The test observed the first listing commit, killed the PHP consumer before ACK and saw (2, 0) again. The replacement consumer reported redelivered=true, reused one listing and inserted one. The redelivered execution took 9,046 ms in the recorded run. |
| E Durability | Both queues had (1, 0) before and after a normal broker stop and start with its volume retained. Both commands subsequently completed. |
| F Invalid work and temporary failures | PHP rejected malformed JSON. Python rejected a misrouted command and NACKed a simulated database connection failure. The test also rejected a changed envelope using an existing job ID. Deliveries drained without requeue. A deliberately unbound key returned to a mandatory confirm-mode publisher. |
| G Shared contract | The PHP publisher emitted both commands. PHP and Python validated and executed their own messages, and their offline suites agreed on the shared fixture corpus. |
| H Direct CLI | The actual Make scrape entry point ran Vinci and Immoland successfully with RabbitMQ stopped. The PHP producer exited without reporting success while the broker was down. The direct CLI wrote two synchronous run rows and preserved fixture listing and snapshot counts. |

The final fixture counts were two Vinci listings with two snapshots and one Immoland listing with one snapshot. The normal durability replay added no snapshots. Re-publishing the exact Immoland envelope kept one job row and yielded two successful run rows for that UUID, with the listing and snapshot counts unchanged. The browser walkthrough opened the fixture broker in Chrome. The exchange detail showed the direct bindings, and the queue view showed ready/unacked/total progressing (1, 0, 1), (0, 1, 1), then (0, 0, 0). The manual-delivery and consumer ACK rates each showed 0.20/s at separate samples. The channel, connection and consumer views displayed the running AMQP 0-9-1 consumer and its acknowledgement and prefetch columns.

| Command | Observed |
| --- | --- |
| make test-php | 35 tests and 207 assertions |
| make test-db | 2 tests and 15 assertions |
| make test-python | 124 passed, 10 deselected |
| make test-python-db | 4 passed, 130 deselected |
| make test-browser | 5 tests and 69 assertions |
| make test-http-lab | 1 PHPUnit test with 9 assertions and 2 pytest tests |
| make test-queue | Broker scenarios A–H passed over controlled HTTP and MySQL |

### Milestone file inventory

| Area | Added | Updated |
| --- | --- | --- |
| Infrastructure | infrastructure/queue/{compose.test.yaml,fixtures.php,test_queue.py} | compose.yaml, Makefile, .env.example, .gitignore, infrastructure/docker/php.Dockerfile |
| Contract and MySQL | shared/schemas/scrape-job.schema.json, shared/source-configs/queue-topology.json, shared/fixtures/queue/{job.json,invalid-overrides.json}, database/migrations/002_scrape_jobs.sql | |
| PHP | apps/php-worker/src/Queue/{Broker.php,Jobs.php}, apps/php-worker/src/Scrape.php, apps/php-worker/tests/JobsTest.php | apps/php-worker/bin/estatewatch, apps/php-worker/src/Collection.php, apps/php-worker/composer.json, apps/php-worker/composer.lock |
| Python | apps/python-worker/estatewatch/queue.py, apps/python-worker/tests/unit/test_queue.py | apps/python-worker/estatewatch/cli.py, apps/python-worker/pyproject.toml |
| Documentation | docs/learning/p1.1-message-queues.md, docs/sources/queue-fixtures.md | README.md, PROGRESS.md, LEARNING.md, INTERVIEW.md, LIMITATIONS.md, DEMO.md |

### Reproduce the management views interactively

From the repository root, set up a separate named fixture project. These commands use local development defaults. Use the broker account configured for the fixture project if your environment overrides them.

```sh
export COMPOSE_FILE=compose.yaml:infrastructure/queue/compose.test.yaml
export COMPOSE_PROJECT_NAME="estatewatch-queue-ui-$(date +%s)"
export RABBITMQ_MANAGEMENT_PORT=15673
make up
make migrate
docker compose up -d --wait queue-fixtures
make broker-up
make publish SOURCE=vinci MAX_PAGES=1 MAX_LISTINGS=2
make publish SOURCE=immoland MAX_PAGES=1 MAX_LISTINGS=1
make queues
```

Sign in at http://127.0.0.1:15673. From Exchanges open estatewatch.jobs and expand Bindings. Open the PHP queue and note the Ready count. To give the interface time to sample the intermediate state, run the PHP worker with extra fixture pacing. The fixture's second detail also waits seven seconds.

```sh
docker compose run --no-deps -d -T --name "$COMPOSE_PROJECT_NAME-php" \
  -e HTTP_REQUEST_DELAY_MS=15000 php php bin/estatewatch consume
docker compose run --no-deps -d -T --name "$COMPOSE_PROJECT_NAME-python" \
  python python -m estatewatch consume
```

Watch ready drop and unacked rise, then check the Consumer ack rate and Total after collection. Inspect Connections and Channels while the workers wait for more work. Expand Consumers in the queue detail and compare Ack required and Prefetch count with your expectation. Match the logs to the database.

```sh
docker logs "$COMPOSE_PROJECT_NAME-php"
docker logs "$COMPOSE_PROJECT_NAME-python"
make queues
make jobs
make runs
docker kill --signal INT "$COMPOSE_PROJECT_NAME-php" "$COMPOSE_PROJECT_NAME-python"
docker wait "$COMPOSE_PROJECT_NAME-php" "$COMPOSE_PROJECT_NAME-python"
docker rm "$COMPOSE_PROJECT_NAME-php" "$COMPOSE_PROJECT_NAME-python"
docker compose --profile queue down -v
unset COMPOSE_FILE COMPOSE_PROJECT_NAME RABBITMQ_MANAGEMENT_PORT
```

The cleanup command deletes this disposable fixture project's volumes. Use make broker-down to stop the normal broker with its data retained. [Walkthrough and exercise](docs/learning/p1.1-message-queues.md)

## P1.2 autonomous execution fixture lab

Run from the repository root.

```sh
make test
make test-browser
make test-http-lab
make test-queue
make test-scheduler
make test-job-recovery
```

The three queue targets use separate disposable projects, ARM64 RabbitMQ 4.2.5, MySQL 8.4.13 and local HTTP fixtures. They remove their containers and volumes on exit. Run the targets sequentially, or assign different loopback management ports with `ESTATEWATCH_QUEUE_TEST_PORT`. Integration sets retry tiers to 1.2, 2 and 3 seconds and negotiates a four-second heartbeat. The shipped defaults are 5, 15 and 30 seconds with a 30-second heartbeat.

| Scenario | Observed result |
| --- | --- |
| A. Autonomous cron | The 2026-12-30 15:33:00 UTC Vinci slot reached broker confirmation at 15:33:02.017949. The job finished successfully at 15:33:03.143501. The cron service invoked the producer autonomously. |
| B. Duplicate scheduler invocation | Two manual scheduler invocations in the next UTC slot returned the same ID. MySQL held one row for that unique occurrence. |
| C. Overlap | The second PHP worker received a job for the first worker's source and logged a deferral. The second attempt started after the first attempt finished. A competing database session could neither complete the owned attempt nor change the terminal job through an invalid transition. |
| D. Delayed retry | Immoland's transient 503 produced a failed attempt, a confirmed 1.2-second TTL publication and an expired-message `x-death` entry. MySQL measured at least 1.2 seconds between the failed attempt's completion and the successor's start. An independent 429 with Retry-After 8 used a durable scheduler intent. Both jobs retained their original ID and finished on attempt 2. |
| E. Exhausted retries | A persistent 503 produced four failed attempts and one terminal dead-letter entry. |
| F. Permanent and invalid work | Changed fixture HTML went to the DLQ after one attempt. A 403 was terminal blocked. Malformed and misrouted commands also reached their respective language quarantines. |
| G. Worker crash | A kill before claim left the original delivery recoverable. A kill after claim recorded an interrupted attempt. A kill during collection after a listing write reused that listing and inserted only the previously uncollected record. A kill after persisting a 429 delay retained the Retry-After floor. A kill after retry confirmation and before marking publication produced one failed and one successful execution attempt. |
| H. Run commit before ACK | A crash after the run write and another after terminal state commit each ended with one successful attempt and no unnecessary re-execution. |
| I. Broker outage | The Python consumer reopened its subscription after a broker restart and ACKed a new job. Both consumers exhausted a two-reconnect fixture budget on an unavailable startup port and stopped immediately on rejected credentials. A normal restart also preserved one ready command on each main queue. |
| J. Graceful stop | PHP received SIGTERM during the slow Vinci job, completed it and ACKed before exiting zero. The job remained connected across the heartbeat interval. Python also exited zero when its short drain expired, left the delivery unsettled, and a replacement recovered it. |
| K. Manual replay | The CLI required an explicit job UUID and fix attestation. Replay of the corrected fixture job succeeded under a new ID linked to the original permanently failed job. |

The P1.1 regression test retained language routing, prefetch one, manual settlement, mandatory returns, durable restart and direct collection while RabbitMQ was down. A repeated completed command produced one logical job and one recorded run. One recorded crash replay took 9,061 ms. The final inventory was one Immoland listing with one snapshot and two Vinci listings with two snapshots. A temporary database connection failure left the original delivery unsettled, and a replacement consumer ACKed it after database connectivity was restored.

Offline suites passed 38 PHPUnit tests with 226 assertions and 130 pytest tests. MySQL suites passed two PHPUnit tests with 15 assertions and four pytest tests. The browser fixture suite passed five PHPUnit tests with 69 assertions. The local HTTP lab passed one PHPUnit test with nine assertions and two pytest tests. See the [learning guide](docs/learning/p1.2-autonomous-execution.md) for the lock, attempt and retry mechanisms and the independent exercises.

### P1.2 change inventory

- Database and configuration. Added `database/migrations/003_job_lifecycle.sql`. Changed `shared/schemas/scrape-job.schema.json`, `shared/source-configs/{queue-topology,sources}.json` and `.env.example`.
- Worker runtime. Added PHP `Queue/{Cron,Delivery,Lifecycle,Operations,Policy}.php` and Python `estatewatch/lifecycle.py`. Updated PHP `bin/estatewatch`, `Collection.php`, `Scrape.php`, `Http/Transport.php` and `Queue/{Broker,Jobs}.php`. Updated Python `estatewatch/{cli,queue,reliability}.py`.
- Operations. Added `infrastructure/scheduler/{start,due,estatewatch.cron}`. Changed `Makefile`, `compose.yaml` and `infrastructure/docker/php.Dockerfile`.
- Tests. Added `apps/php-worker/tests/AutonomousTest.php`. Updated `apps/python-worker/tests/unit/test_queue.py` and `infrastructure/queue/{compose.test.yaml,fixtures.php,test_queue.py}`.
- Documentation. Added `docs/learning/p1.2-autonomous-execution.md` and its `.gitignore` exception. Updated `README.md`, `PROGRESS.md`, `LEARNING.md`, `INTERVIEW.md`, `LIMITATIONS.md`, `DEMO.md` and `docs/sources/queue-fixtures.md`.

## P1.4 — Playwright fixture lab

Run from the repository root. Pick a free management port for the disposable RabbitMQ project.

```sh
docker compose build python
make test
make test-browser test-http-lab
make test-proxy test-fault test-browser-proxy
make test-playwright test-playwright-proxy
ESTATEWATCH_QUEUE_TEST_PORT=15737 make test-playwright-job
ESTATEWATCH_QUEUE_TEST_PORT=15735 make test-queue test-scheduler test-job-recovery
make playwright-benchmark
```

The proxy commands require the existing lab credentials. The fixture job harness exercises the confirmed producer, the UTC scheduler, Python consumption, MySQL persistence and failure handling. It owns its own database and broker. The development database and broker are independent.

| Suite | Baseline | With P1.4 |
| --- | ---: | ---: |
| PHP offline | 38 tests, 226 assertions | 38 tests, 226 assertions |
| PHP MySQL | 2 tests, 15 assertions | 2 tests, 15 assertions |
| Python offline | 130 passed | 140 passed |
| Python MySQL | 4 passed | 4 passed |
| PHP Selenium | 5 tests, 68 assertions | 5 tests, 70 assertions |
| PHP/Python HTTP lab | 1 test, 9 assertions / 2 passed | 1 test, 9 assertions / 2 passed |
| Squid HTTP/TLS PHP/Python | 1 test, 21 assertions / 2 passed | 1 test, 21 assertions / 2 passed |
| Fault lab PHP/Python | 1 test, 6 assertions / 2 passed | 1 test, 6 assertions / 2 passed |
| PHP Selenium proxy | 2 tests, 3 assertions | 2 tests, 3 assertions |
| Playwright local browser | — | 4 passed |
| Playwright Squid | — | 1 passed |

The first proxy baseline lacked lab credentials. The first queue baseline tried an occupied port. The proxy baseline succeeded with local test credentials, and the isolated queue baseline used free ports 15731 and 15732. The Selenium assertion total includes assertions executed inside polling callbacks. The queue, scheduler and recovery suites passed before and after P1.4. Post-change verification covered consumer routing and ACK, crash redelivery, broker restart, UTC occurrence deduplication, TTL retry, dead-letter exhaustion, explicit replay, reconnect policy and grace-expiry recovery.

**Browser A–F.** The ARM64 container reported Python 3.12.16, Playwright 1.57.0 and Chromium 143.0.7499.4. The existing delayed-content exercise resolved two cards and showed a locator resolving after DOM replacement. Two contexts had independent cookie and storage state. The local fetch returned JSON with HTTP 200. Resource timing reported 2,242 bytes and three responses unfiltered, then 1,928 bytes and two responses with filtering. Both runs emitted three request events and extracted the DOM image URL. Page processing measured 311 ms and 307 ms in this observation. Squid recorded HTTP 200 forwarding following the Basic challenge and HTTP 407 for invalid credentials. An unavailable port and a silent local proxy produced the expected connection error and deadline. The two timeout paths released their pages and browser processes.

**Controlled comparison.** Both frameworks opened the existing playground and extracted the same two cards using the same JavaScript projection. Navigation used the DOM-content-ready strategy and both waited for a visible card. Both ran on ARM64 and connected directly to the playground. Selenium used a running server with Chromium 143.0.7499.169. Playwright launched local Headless Shell 143.0.7499.4.

| One cold session | Playwright | Selenium Remote |
| --- | ---: | ---: |
| Startup | 603.77 ms | 933.69 ms |
| Navigation | 8.06 ms | 46.60 ms |
| Content readiness after navigation | 1,320.97 ms | 1,015.74 ms |
| Extraction | 15.58 ms | 4.72 ms |
| Total through extraction | 1,948.38 ms | 2,000.74 ms |
| Browser performance entries | 1 | 2 |
| Reported transfer | 2,371 bytes | 2,715 bytes |

Browser processes and poll intervals differ. Resource Timing entries describe the document and visible resource timings rather than all process traffic. Browser memory was not measured. This single local comparison supports no general speed ranking.

**Live G.** The first milestone review stopped at the robots and terms check. A later operator-directed check opened the exact URL and its published page-two link in Chromium. Both pages returned HTTP 200 and preserved the three town IDs. The bounded sample processed three verified sales and wrote three MySQL listing rows and three initial snapshots in 5.957 s, with four successful navigations and zero retries. All three prices were on request. A one-record run using the regular CLI reported one unchanged listing and zero additional snapshots. The live parser cases increased the Python offline suite to 144 passing tests. The [source investigation](docs/sources/mubawab.md) records the live selectors and remaining limitations.

**Fixture H–J.** In the disposable project, the first scheduled job read five card occurrences across two pages. It skipped two duplicates, made five successful top-level navigations and normalized three unique records. The measured run took 5.349 s. Replay preserved three listing rows and three baseline snapshots. A controlled price change from `385500.125` to `386500.125` produced a fourth snapshot while preserving first-seen. A removed detail left all three rows active. The repeated page produced a partial result, and a recognized empty result with historical inventory produced a terminal `unexpected_empty` outcome. The harness also verified direct CLI collection, logs and listings.

The fixture scheduler routed the command to `scrape.python`, suppressed the duplicate UTC occurrence and skipped a second slot while the first source job was pending. Republishing the same job produced a duplicate ACK. An induced `connect_timeout` retried through the existing broker TTL tier and succeeded. The Python parent stayed connected under a configured four-second heartbeat. The harness checked that no Chromium process remained before stopping the worker.

The independent async example printed `Appartement à El Menzah`. Opt-in diagnostics were verified with `PLAYWRIGHT_TEST_ARTIFACTS=1 make test-playwright`. The generated HTML, PNG and trace ZIP are under the ignored `var/browser/playwright/` directory.

A manual startup probe set `PLAYWRIGHT_BROWSERS_PATH` to a nonexistent directory and observed `browser_configuration_failure`. A separate probe closed the adapter's page before a locator operation and observed `browser_unavailable` with the browser disconnected after cleanup.

### Files in this milestone

| Area | Files |
| --- | --- |
| Browser and source | `apps/python-worker/estatewatch/browser/{__init__,playwright_session}.py`, `apps/python-worker/estatewatch/sources/mubawab/{__init__,adapter,parser,mapper}.py` |
| Existing integration points | `estatewatch/{cli,config,queue}.py` in the Python worker, `apps/php-worker/src/Scrape.php`, `apps/php-worker/src/Queue/{Jobs,Operations}.php`, `shared/source-configs/sources.json` |
| Build and commands | `apps/python-worker/{Dockerfile,pyproject.toml}`, `compose.yaml`, `Makefile`, `.env.example`, `.gitignore` |
| Fixtures and tests | `apps/playground/{router,mubawab-fixture}.php`, `infrastructure/queue/{compose.test.yaml,fixtures.php,test_queue.py}`, `apps/php-worker/tests/schedule_playwright_fixture.php`, `apps/python-worker/tests/{unit/test_mubawab,integration/test_playwright}.py` |
| Exercises | `apps/python-worker/exercises/{playwright_async,benchmark_playwright}.py` |
| Documentation | `README.md`, `PROGRESS.md`, `LEARNING.md`, `INTERVIEW.md`, `LIMITATIONS.md`, `DEMO.md`, `docs/sources/mubawab.md`, `docs/learning/p1.4-playwright.md` |

## P1.5 — Operations dashboard

Start the development console and inspect the API locally.

```sh
make dashboard-up
curl -fsS http://127.0.0.1:8088/api/health
curl -fsS 'http://127.0.0.1:8088/api/overview?hours=24'
make queues
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE" -Nse "SELECT COUNT(*), COUNT(DISTINCT source_code) FROM listings; SELECT status, COUNT(*) FROM scrape_runs GROUP BY status; SELECT state, COUNT(*) FROM scrape_job_state GROUP BY state"'
```

The readiness endpoint returned `{"status":"ready"}`. The API and development MySQL agreed on 116 listings across six sources. The 24-hour view showed 34 successful, three partial and two failed runs, with zero blocked. The job table recorded five succeeded, one partial and four dead-lettered jobs. RabbitMQ independently reported three main queue subscriptions, zero ready retry messages and five dead-letter messages. These are observed development values from 2026-12-30. The database can contain both public-source runs and fixture-mode attempt history.

Use Sources to submit a bounded job after reviewing the configured execution environment. Job details show the publication and subsequent attempt. The production collection adapters were not invoked as part of dashboard verification. The read-only browser smoke test navigated all nine views, changed the time range, filtered the 26 stored Immoland records, moved to page two and opened a listing's canonical JSON and snapshots. The test blocked external image requests and observed no application exceptions.

Run the isolated write-path checks and worker regressions.

```sh
npm ci --prefix apps/dashboard/web
npm run build --prefix apps/dashboard/web
make test
ESTATEWATCH_QUEUE_TEST_PORT=15737 make test-dashboard
ESTATEWATCH_QUEUE_TEST_PORT=15738 make test-queue
ESTATEWATCH_QUEUE_TEST_PORT=15735 make test-scheduler test-job-recovery
```

- Baseline and regression `make test` both passed 39 offline PHP tests with 230 assertions, two PHP MySQL tests with 15 assertions, 144 offline Python tests and four Python MySQL tests.
- The dashboard fixture test observed a manual publication with one ready PHP message and no consumers, then a successful job and ACK after starting the consumer. It exercised filtered and sorted pagination, both export formats, an exact `1200.375` to `1300.625` price transition, invalid schedule rejection, production-mode schedule preview and enable/disable, and an observed skip for pending work.
- The same suite sent a fictional Python failure to the DLQ, required explicit fix verification and followed the linked replay through ACK. The original stayed terminal. A fixture secret marker added to run metrics was absent from both diagnostics responses. With the fixture broker stopped, its metrics were unavailable and the dashboard still returned the three stored fixture listings.
- The queue and recovery suites verified routing, mandatory confirm behavior, deduplication, broker restart, crash recovery, source serialization and delayed retry. The scheduler suite created one UTC occurrence and retained one job ID across duplicate invocations.
- A real dashboard probe through the existing local browser Squid route reached the playground in 16.3 ms. The protected Squid route returned HTTP 407 when the dashboard had no lab credentials. The check measures local routing.
