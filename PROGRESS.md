# Progress

## P0.1 — Foundation and Vinci PHP adapter

**Status** Implemented, tested and verified through bounded live collection on 2026-12-29.

- Preserved the supplied master specification in `spec-p0.md` and added persistent working instructions in `AGENTS.md`.
- Created the draft 2020-12 contract, French and Arabic normalization dictionaries, source registry, MySQL tables and the Docker PHP worker. All six registry entries are seeded into MySQL.
- Built Vinci discovery and detail parsing against the observed TanStack Router loader data. Direct inspection verified page 2 and the detail route. The two live worker runs each used one index page and three detail pages.
- Verified ARM64 MySQL 8.4.13 and PHP 8.3.38 containers on OrbStack. MySQL remains healthy. PHP runs on demand.
- Ran nine offline tests with 34 assertions and one MySQL integration test with 10 assertions. The integration test verified URL fallback identity, exact fractional prices, repeat persistence and a price-change snapshot.
- Repeated the bounded live collection. MySQL contains three live Vinci rows and one baseline snapshot per row. All three rows advanced last-seen on the second run.

| Run | HTTP 200 | Validated | Inserted | Updated | Unchanged | Duration |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First | 4 | 3 | 3 | 0 | 0 | 5.493 s |
| Second | 4 | 3 | 0 | 0 | 3 | 5.415 s |

Each run logged 810,405 decoded response bytes and no retries or collection errors. The logs include data-quality warnings for ambiguous areas, unmapped amenities and unverified source timestamps. [Demo and reproduction](DEMO.md)

## P0.2 — Immoland Python worker

**Status** Implemented and verified on 2026-12-29.

- Added the ARM64 Python 3.12 worker and registry-based CLI routing. The worker uses the existing migrations, source seed, MySQL service and per-host lock.
- Verified the public search, its linked second page and two representative detail pages. The implementation uses HTML with embedded JSON-LD and retains the nine original blank filters.
- First live run collected 14 listings across two index pages. The three-record live repeat reported three unchanged. MySQL retained 14 source identities and 14 snapshots, and the replay advanced last-seen on its three records.
- Offline verification passed 47 Python tests and 11 PHP tests. Local MySQL integration passed two Python tests and one PHP test. The fixture replay wrote one listing, kept one baseline snapshot through an identical replay and added a second snapshot on a price change. Fixture data was removed.
- PHP validated and reproduced hashes for 14 persisted Python records. Python verified the same contract, identity and hash for 10 existing PHP records. The two workers independently checked the shared normalization and canonical vectors.
- Coverage is bounded by the source registry, with unqualified area, unverified bathroom zeros and timezone-free publication dates retained as raw evidence. See [the Immoland source notes](docs/sources/immoland.md), [test and live commands](DEMO.md) and [the Python walkthrough](docs/learning/p0.2-python-worker.md).

## P0.3 — Century 21 PHP adapter and reusability

**Status** Implemented and verified with approved live collection on 2026-12-29.

- Public consultation returned HTTP 200 for the supplied search, the published second page and two representative detail pages. Both search pages contained nine cards with disjoint IDs. The search and detail structures support static HTML extraction with DOMXPath, supplemented by property JSON-LD.
- The project operator confirmed approval before the source was enabled. The bounded run collected 18 listings across two index pages. A repeat of three listings reported all three unchanged. MySQL holds 18 live source identities and one snapshot per listing. No fixture listings were written.
- Added the Century 21 adapter, parser and mapper. Small adapter and mapper interfaces remove the runner's Vinci-specific type dependency. Vinci retains its original parser and mapping behavior. Both use the same transport, terms, validator, PDO repository and Monolog events.
- `make test-php` passed 23 offline tests and 130 assertions, including the existing Vinci suite. `make test-python` passed 47 offline tests. The older XPath failed on the new redesign fixture and the revised XPath passed on both layouts. Deterministic offline replay reproduced the same identity and content hash.
- `make sources` reports Century 21 as verified. A read-only check validated all 18 stored JSON records against the shared schema and matched their IDs, references, URLs, amounts and hashes to the database columns. Both successful runs were recorded.
- [Source investigation](docs/sources/century21.md) · [Reproduction](DEMO.md#p03-century-21-live-verification) · [XPath walkthrough and exercise](docs/learning/p0.3-adapter-reusability.md)

## P0.4 — RE/MAX network inspection and JSON extraction

**Status** Implemented, fixture-tested, and verified through bounded live collection and replay on 2026-12-29.

- The exact index URL returned a 2,602-byte client-rendered shell. The operator's Chrome capture identified a same-origin JSON POST. A minimal independent cURL POST returned two structured results without authentication, prior document access, cookies, or browser headers.
- The adapter uses HTTPX 0.29.0, strict Pydantic models for the critical response shape, and source-scoped UUIDs. It preserves UI visibility and country/transaction filters and uses `skip` and `top` with up to two pages and 20 listings.
- First live run inserted four listings via two HTTP 200 responses. The replay found the same four unchanged. The runs took 4.175 s and 1.555 s and each decoded 63,637 body bytes. MySQL holds four RE/MAX records and four baseline snapshots. All four last-seen timestamps advanced.
- Offline verification passed 80 Python tests, including 33 RE/MAX tests and eight Immoland adapter tests. Local MySQL integration passed three Python tests. PHP passed 23 offline tests with 130 assertions and one MySQL test with 10 assertions. The controlled benchmark measured 0.192 ms per JSON parse and 0.538 ms per HTML parse for equivalent two-record projections.
- [Source evidence](docs/sources/remax.md) · [Reproduction](DEMO.md#p04-remax-live-verification) · [Walkthrough, interview practice, and exercise](docs/learning/p0.4-network-extraction.md)

## P0.5 — Tecnocasa through Selenium Remote WebDriver

**Status** Implemented, fixture-tested, and verified through bounded live discovery, detail collection and MySQL replay on 2026-12-30.

- Verified that Tecnocasa returns server-supplied templates and mounts visible cards after JavaScript initialization. The first two numbered pages each rendered 15 distinct result cards. The production adapter followed the next numbered link to select 16 unique candidates in a two-page discovery-only run.
- Added an optional ARM64 Selenium Standalone service with one session slot, a PHP 8.3 WebDriver client and a fictional browser playground. Chromium and ChromeDriver both reported 143.0.7499.169. The same remote session navigates both index and detail pages and is released from `finally`.
- First live collection inserted two records in 6.310 s. The same bounds replayed two unchanged in 5.379 s. The read-only MySQL query confirmed matching canonical hashes, exact decimal prices, preserved first-seen values, advanced last-seen values and one snapshot per listing.
- `make test-php` passed 28 tests with 157 assertions. `make test-db` passed one test with 10 assertions. Python passed 80 offline and three MySQL tests. These suites ran with both browser services stopped. Browser integration passed five tests with 68 assertions. The Selenium status endpoint reported a free slot after success and the controlled timeout and denial tests.
- The optional Python Selenium companion extracted both expected fictional records. The controlled comparison measured 11 per-element operations in 43.07 ms versus one HTML snapshot with local parsing in 1.12 ms. The full timings and limitations are in the walkthrough.
- The PHP playground exercise printed the initial two listings and the final four unique listings. The Selenium slot reported `session: null` after exit, and the browser suite passed again with five tests and 68 assertions.
- [Source investigation](docs/sources/tecnocasa.md) · [Reproduction and results](DEMO.md#p05-tecnocasa-and-selenium) · [Browser walkthrough and independent exercises](docs/learning/p0.5-browser-automation.md)

## P0.6 — Scraping reliability, proxies, data quality and observability

**Status** Implemented and verified through local controlled integration on 2026-12-30. Ready for review.

- Reviewed the existing five implemented sources and their earlier bounded live verification. Preserved their extraction strategies. The PHP Guzzle transport and Python Requests/HTTPX paths share compatible routing, classification, pacing and bounded retry semantics. RE/MAX POST remains a single attempt.
- Verified three ARM64 Squid instances, Basic authentication, HTTP forwarding, verified TLS CONNECT, and a Docker-only browser proxy. Recorded real Squid 200 and 407 browser events. The local Python pool demonstrated sticky routing, one failover, cooldown and health-based recovery.
- Ran A–J against fictional local pages. HTTP 500 recovered after two retries. A one-second Retry-After was honored. A 403 ended its run immediately. A structural regression and an empty collection preserved earlier records. Replay deduplicated the fictional observation and a price change wrote one new snapshot. The partial run retained one unchanged listing and reported one rejected detail.
- PHP and Python produced identical shared SHA-256 vectors, including both fictional price versions. Each MySQL rollback test verified that a snapshot constraint failure preserved the original price and hash. JSON attempt logs omit secrets and MySQL stores the run summary.
- Toxiproxy latency, bandwidth, reset and disabled-listener experiments passed. The 350 ms latency budget produced two timed-out attempts and one retry. The final run took 350 ms in PHP and 360 ms in Python, including timer and scheduling overhead.
- The pool and fault topology are local experiments. W3C browser proxy authentication with the existing Chromium setup reached Squid and returned 407. The working browser path uses the restricted local browser proxy. A general circuit breaker, distributed controls and public IP rotation are outside this implementation. No P0.6 live site smoke was run.
- Commands and observed outcomes are in the [demo](DEMO.md#p06-local-reliability-lab). The [walkthrough](docs/learning/p0.6-reliability-and-proxies.md) includes fifteen answered interview questions and five scenarios. The [independent exercises](docs/learning/p0.6-exercises.md) remain unsolved.

## P1.1 — RabbitMQ, message queues and worker orchestration

**Status** Implemented, tested offline and verified in a disposable local broker and MySQL project on 2026-12-30.

- Added a native ARM64 RabbitMQ 4.2.5 management service, internal AMQP listener, loopback management port, health checks, environment configuration and persistent storage.
- Added a shared JSON command schema and a durable direct exchange with PHP and Python routing. The PHP producer enforces source allowlists and bounds, publishes persistent messages, and checks both the confirm and mandatory return path.
- Both blocking consumers use prefetch one and manual settlement. They call the same execution entry point as their direct CLI. The migration adds the previously absent command registry and the existing run metrics link back to jobs. Existing adapters, retry policy, proxy handling, per-host locks and listing transactions stay on the same paths.
- Fixture integration observed ready-to-unacked-to-ACK transitions, process death after a listing commit, broker redelivery, unchanged replay and durable restart. The final fixture database held three listings and three snapshots. Both direct CLI runs succeeded with the broker stopped. Invalid delivery and database failure tests drained without immediate requeue.
- Regression counts were 35 PHPUnit offline tests with 207 assertions, two MySQL tests with 15 assertions, 124 offline pytest tests, four Python MySQL tests and five Selenium fixture tests with 69 assertions. The local HTTP reliability lab also passed one PHPUnit test with nine assertions and two pytest tests. The browser inspection also verified management bindings, connection, channel, consumer and queue state.
- Live queue execution was outside the fixture verification. Job-level execution deduplication, delayed retries, dead-letter queues, cron and advanced worker lifecycle management remain beyond P1.1. [Reproduction and measurements](DEMO.md#p11-rabbitmq-queue-lab) · [Walkthrough, interview practice and unsolved exercise](docs/learning/p1.1-message-queues.md)

## P1.2 — Autonomous execution, scheduling, recovery and dead-letter queues

**Status** Implemented and verified against fictional fixture sources. Ready for milestone review.

- Added migration 003 with job state, per-attempt history and MySQL claim/completion routines. Job identity and run identity stay distinct. Session-owned source locks also cover the direct CLI. A completed run is recovered through its attempt's run ID.
- Preserved the RabbitMQ main queues and added per-language TTL retry tiers and terminal DLQs. Valid failures preserve the command and attempt history. Malformed commands are isolated with safe diagnostics. The confirmed producer, persisted dispatch intent and reconciliation cover ambiguous publication without claiming exactly-once execution.
- Added the UTC cron service and one registry configuration for scheduling. The fixture ran autonomously and repeated scheduler calls produced one occurrence. Every live schedule stays disabled.
- Both workers keep their AMQP connection active while a child runs the existing scrape pipeline. They support bounded reconnect, graceful drain and recovery after forced termination. Operational commands expose failure and attempt history and allow explicit linked manual replay.
- Verification covered all A–K fixture scenarios, the P1.1 queue regression and the offline, MySQL, browser and local HTTP suites. The dashboard is deferred to P1.5. [Commands and measured results](DEMO.md#p12-autonomous-execution-fixture-lab) · [Walkthrough, interview questions and independent exercises](docs/learning/p1.2-autonomous-execution.md)

## P1.3 — Asynchronous HTTP scraping

**Status** Intentionally deferred.

## P1.4 — Synchronous Playwright and Mubawab fixture

**Status** Browser infrastructure and fixture regression suites passed. A later operator-directed manual live sample inserted three listings. Cron is configured to schedule Mubawab daily at 19:00 Europe/Paris through the existing Python RabbitMQ queue, capped at ten listings.

- The first milestone review stopped at the robots and terms check. The later live run used the exact sale search and verified the published page-two link retained all three IDs. It inserted three confirmed sales in Les Berges Du Lac 2, Tunis, through the existing persistence path. The full ID-to-location mapping is still unknown.
- Playwright 1.57.0 runs Chromium Headless Shell 143.0.7499.4 on the existing ARM64 Python 3.12 worker image. The fixture uses one context and page, bounded discovery, the shared normalization and MySQL pipeline, and the existing Python job route.
- Four local Playwright browser tests and one Squid test passed. They cover delayed rendering, DOM replacement, context isolation, JSON traffic, media interception, proxy authentication and timeout cleanup. The benchmark recorded the current measurements against Selenium on the same dynamic page.
- The disposable MySQL and RabbitMQ lab collected three unique records from five card occurrences. Replay added no snapshots, one price change added one snapshot, and a partial run kept all three listings active. The scheduler reused source overlap and occurrence checks. A browser timeout recovered through the existing retry queue and the final ACK followed Chromium cleanup.
- [Source evidence](docs/sources/mubawab.md) · [Commands and results](DEMO.md#p14-playwright-fixture-lab) · [Interview questions and independent exercise](docs/learning/p1.4-playwright.md)

## P1.5 — Operations dashboard

**Status** Implemented and verified against the existing local Compose services and a disposable fixture project. Ready for review.

- Added a loopback React and FastAPI console with overview, source controls, listing filters and exports, job history and replay, scheduler edits, broker queues, local proxy probes, diagnostics and quality drill-down.
- Reused the existing PHP producer, recovery command, cron evaluator and queue topology. The additive migration stores source schedule overrides and cron observations. Both adapter pipelines, listing persistence and worker acknowledgement paths use their existing entry points.
- Matched 116 inventory records across six sources and 39 completed scrape runs to MySQL. Matched three active subscriptions, zero retry messages and five dead-letter messages to RabbitMQ.
- Verified bounded publication, ACK, server-side filtering and pagination, exact snapshot prices, schedule enable/disable and replay using fictional fixtures. Verified HTTP 407 reporting and a successful local proxy check against the playground.
- Offline and MySQL regression totals matched baseline. Queue, scheduler and job recovery labs passed. No public-source collection was part of P1.5 verification. [Commands and measured results](DEMO.md#p15-operations-dashboard) · [Limitations](LIMITATIONS.md#p15-operations-dashboard)
