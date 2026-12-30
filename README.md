# EstateWatch Engine

A bounded real estate monitoring engine for Tunisian sources. Vinci, Century 21 and Tecnocasa run in PHP. Immoland, RE/MAX and Mubawab run in Python. All six use the same listing contract, normalization dictionaries and MySQL database. The registry tracks source readiness and collection scopes.

## Run locally

Requires Docker with Compose and Make. Run from the repository root.

```sh
make up
make migrate
make sources
make test
make listings
make runs
```

Direct CLI scrapes run as one-shot containers. MySQL 8.4 stays running in Compose on a private network with a named volume. Use `make down` to stop services while retaining data. Compose accepts DB passwords, a user agent and an optional HTTP request delay through `.env`. If the development volume already exists, changing the password variables alone does not change existing MySQL accounts. See [.env.example](.env.example).

### Explicit live smoke tests

```sh
make scrape SOURCE=vinci MAX_PAGES=1 MAX_LISTINGS=3
make scrape SOURCE=immoland MAX_PAGES=1 MAX_LISTINGS=3
make scrape SOURCE=century21 MAX_PAGES=1 MAX_LISTINGS=3
make scrape SOURCE=remax MAX_PAGES=1 MAX_LISTINGS=3
```

Review the source's access notes before running live collection. Each enabled source defaults to two index pages and 20 listings. For Immoland, `make scrape SOURCE=immoland` and `make scrape SOURCE=immoland MAX_PAGES=2 MAX_LISTINGS=20` use the same limits. `MAX_PAGES` and `MAX_LISTINGS` can lower them. The CLI looks up the worker language in the registry and Make starts the corresponding Compose service. The Python worker uses `python -m estatewatch scrape immoland`. [Vinci source notes](docs/sources/vinci.md) · [Immoland source notes](docs/sources/immoland.md)

| Command | Result |
| --- | --- |
| `make test-php` | Offline PHP parser, mapping, schema and mock transport tests |
| `make test-db` | PHP MySQL integration test with synthetic data |
| `make test-python` | Offline pytest suite using sanitized fixtures |
| `make test-python-db` | Python MySQL integration tests with fixture-backed collection |
| `make test` | Both offline suites and both MySQL suites |
| `make listings` | Up to 50 listings as JSON lines |
| `make runs` | Up to 20 persisted runs as JSON lines |

Century 21 is enabled for the approved bounded public search. Use `make scrape SOURCE=century21` for the default run and `make test-php` for offline tests. [Century 21 source notes](docs/sources/century21.md)

## Tecnocasa with Selenium

```sh
make browser-up
make browser-health
make test-browser
make browser-python
make browser-benchmark
make scrape SOURCE=tecnocasa MAX_PAGES=1 MAX_LISTINGS=2
make logs SOURCE=tecnocasa
make browser-down
```

Review Tecnocasa's access notes before the explicit live command. Its adapter uses Selenium for listing and detail navigation and defaults to two pages and 20 listings. Selenium and the fictional playground run under the optional Compose browser profile. Selenium has one session slot and no host port mapping. The playground is available at `http://localhost:8095/dynamic-listings/`. The four HTTP sources and `make test` run independently of Selenium.

Set `SELENIUM_URL` to choose a Remote WebDriver endpoint. Browser environment settings, artifact handling and ARM64 reproduction commands are in the walkthrough. [Tecnocasa source notes](docs/sources/tecnocasa.md) · [Browser walkthrough](docs/learning/p0.5-browser-automation.md)

## How collection works

Both workers acquire the existing MySQL advisory lock for the source host before fetching. Vinci uses Guzzle and DomCrawler to read public loader data. Century 21 reads cards, details and JSON-LD with DOMDocument and DOMXPath. Immoland uses Requests and Beautiful Soup with lxml. RE/MAX reads structured search responses with HTTPX and Pydantic. Tecnocasa navigates in Chromium through Selenium and parses rendered markup with DomCrawler. Each worker normalizes and validates records against the same draft 2020-12 schema.

MySQL enforces the unique source and identity key. The transaction preserves first-seen, advances last-seen and writes a snapshot on insertion or a content change. The workers emit JSON run events and persist summary counters. Their exit status reflects collection success, and listing-quality warnings can appear in a successful run.

[Master specification](spec-p0.md) · [Progress](PROGRESS.md) · [Learning guide](LEARNING.md) · [Interview practice](INTERVIEW.md) · [Demo and test results](DEMO.md) · [Limitations](LIMITATIONS.md)

## P0.6 reliability lab

The HTTP workers use an explicit proxy configuration, bounded retries, per-domain pacing and redacted per-attempt events. The optional Compose lab adds three authenticated Squid instances, a verified local TLS origin, a restricted browser proxy, and Toxiproxy. Credentials are supplied through the environment. Authentication, failure scenarios, and functional verification use local services.

- `make test` runs offline fixtures and MySQL tests. `make test-reliability` selects the transport, quality and canonicalization tests.
- `make test-http-lab`, `make test-proxy`, `make test-fault` and `make test-browser-proxy` run the controlled integrations.
- `make proxy-health` and `make proxy-logs` show lab route health and access events. `make snapshots SOURCE=immoland` displays observed changes and prices. `make logs SOURCE=immoland` displays MySQL run metrics.

[Setup and measured results](DEMO.md#p06-local-reliability-lab) · [Technical walkthrough](docs/learning/p0.6-reliability-and-proxies.md) · [Unsolved exercises](docs/learning/p0.6-exercises.md)

## P1.1 — RabbitMQ queue workers

```sh
make up
make migrate
make broker-up
make broker-health
make test-queue
make queues
make jobs
make runs
```

The fixture suite starts a disposable broker and database, publishes real commands, runs both workers, verifies persistence and redelivery, then removes the fixture project. The standard development broker is independent. The first publisher or worker connection declares the exchange and queues. Open [local RabbitMQ management](http://127.0.0.1:15672) using the credentials in your environment or the local defaults in [.env.example](.env.example).

| Command | Behavior |
| --- | --- |
| make broker-up / make broker-down / make broker-health | Start and wait, stop without deleting broker data, or check broker listeners |
| make publish SOURCE=vinci MAX_PAGES=1 MAX_LISTINGS=2 | Publish a command and wait for broker confirmation and routing |
| ESTATEWATCH_QUEUE_LIVE=1 make worker-php | Run the PHP queue worker in a foreground Compose process |
| ESTATEWATCH_QUEUE_LIVE=1 make worker-python | Run the Python queue worker in a separate foreground Compose process |
| make scrape SOURCE=immoland MAX_PAGES=1 MAX_LISTINGS=2 | Execute directly and wait for collection, independently of RabbitMQ |
| make queues | Inspect ready, unacknowledged and consumer counts |
| make jobs / make runs | List persisted job state and scrape run outcomes |

Review source access conditions before enabling live workers. PHP handles Vinci, Century 21 and Tecnocasa. Start Selenium first for live Tecnocasa. Python handles Immoland and RE/MAX. Press Ctrl+C to stop a foreground worker. [Controlled reproduction](DEMO.md#p11-rabbitmq-queue-lab) · [Queue walkthrough and exercise](docs/learning/p1.1-message-queues.md)


## P1.2 — Autonomous execution

```sh
make up
make migrate
make test-queue
make test-scheduler
make test-job-recovery
```

The tests start isolated Compose projects with fictional HTTP sources. Scheduler and consumer services are separate. For reviewed live operation, enable the relevant source schedule in the registry and start services with `ESTATEWATCH_QUEUE_LIVE=1`. Check the current registry flags before starting live scheduling. Schedules use UTC unless a source declares a timezone. Cron considers the current slot and skips missed slots.

```sh
ESTATEWATCH_QUEUE_LIVE=1 make workers-up
ESTATEWATCH_QUEUE_LIVE=1 make scheduler-up
make scheduler-status
make schedule-dry-run
make queues
make jobs SOURCE=vinci
make runs SOURCE=vinci
make failed-jobs SOURCE=vinci
make inspect-job JOB_ID="$JOB_ID"
make recover-stale-jobs
make scheduler-down
make workers-down
```

Run `ESTATEWATCH_QUEUE_LIVE=1 make schedule-due` to produce the current slot outside cron. After verifying a failed job's fix, use `make replay-job JOB_ID=<uuid> FIX_VERIFIED=1`. Replay creates a new job linked to the original. The workers retain the existing direct scrape path, enforce one active run per source and use up to three delayed retries. Retry tiers, heartbeat settings and drain time are configurable in [.env.example](.env.example). [Fixture runs and reproduction](DEMO.md#p12-autonomous-execution-fixture-lab) · [Architecture, operations, and exercises](docs/learning/p1.2-autonomous-execution.md)

## P1.4 — Playwright and the Mubawab fixture

```sh
docker compose build python
make test-playwright
make test-playwright-proxy
ESTATEWATCH_QUEUE_TEST_PORT=15736 make test-playwright-job
make playwright-benchmark
```

The Python image includes Playwright 1.57.0 and its ARM64-compatible Chromium Headless Shell. The local browser, proxy and RabbitMQ tests run separately from `make test`. The queue test uses a disposable fixture project. In that project, `make scrape SOURCE=mubawab MAX_PAGES=2 MAX_LISTINGS=20`, `make publish SOURCE=mubawab` and `make logs SOURCE=mubawab` use the existing CLI paths. The exact live URL was used in a bounded manual run. Cron schedules Mubawab daily at 19:00 Europe/Paris through RabbitMQ, with caps of two result pages and ten unique listings. Use `make scrape SOURCE=mubawab MAX_PAGES=1 MAX_LISTINGS=3` for a manual run. The fixture defaults are two pages, 20 unique listings and at least one second between navigations. `PLAYWRIGHT_NAVIGATION_MS`, `PLAYWRIGHT_LOCATOR_MS` and `PLAYWRIGHT_FILTER_MEDIA` configure the browser. Load the existing P0.6 lab credentials before running the proxy target. [Access and fixture contract](docs/sources/mubawab.md) · [Playwright walkthrough](docs/learning/p1.4-playwright.md)

## P1.5 — Operations dashboard

```sh
make dashboard-up
```

Open [EstateWatch Operations](http://127.0.0.1:8088) or the [OpenAPI schema](http://127.0.0.1:8088/api/openapi.json). The command starts the development MySQL and RabbitMQ services, applies the additive scheduling migration and builds the React and FastAPI service. Use `DASHBOARD_PORT=8090 make dashboard-up` if the default host port is occupied. `make dashboard-down` stops the dashboard service.

The dashboard shows collection outcomes, all six source configurations, filtered listing exports and snapshots, job attempts, cron history, broker queues, local proxy checks, structured diagnostics and quality metrics. The global time range applies to run and job history. Inventory and queue totals are current readings. Listings has its own last-seen date filters.

Manual jobs and replay use the existing confirmed RabbitMQ producer. The dashboard starts independently of consumers and cron. Start them with the existing commands when authorized to execute the configured source scopes.

```sh
ESTATEWATCH_QUEUE_LIVE=1 make workers-up
ESTATEWATCH_QUEUE_LIVE=1 make scheduler-up
```

Source controls allow bounded values up to the registry caps. Schedule edits apply on the next cron tick and retain each registry timezone. The default scheduler and worker gates still apply. For local proxy checks, start the relevant lab services and supply the existing proxy credentials in the dashboard's environment. The proxy action uses the playground health route and reports local routing.

| Method and path | Purpose |
| --- | --- |
| `GET /api/health`, `GET /api/overview` | Readiness and operational totals |
| `GET /api/sources`, `POST /api/sources/{code}/jobs` | Registry, recent runs and bounded publication |
| `GET /api/listings`, `GET /api/listings/{id}` | Filtered inventory, normalized record and snapshot pages |
| `GET /api/listings/export/csv`, `GET /api/listings/export/json` | Full filtered exports, independent of the current page |
| `GET /api/jobs`, `GET /api/jobs/{id}`, `POST /api/jobs/{id}/replay` | Job states, attempts and explicit replay |
| `GET /api/scheduler`, `PUT /api/scheduler/{code}`, `PATCH /api/scheduler/{code}` | Cron configuration, observed ticks and schedule edits |
| `GET /api/broker` | RabbitMQ queue state and the management console URL |
| `GET /api/proxies`, `POST /api/proxies/{name}/probe` | Local route observations and targeted checks |
| `GET /api/logs`, `GET /api/quality` | Persisted execution diagnostics and quality signals |

`make test-dashboard` uses a disposable MySQL and RabbitMQ project with fictional fixtures and a dynamically assigned dashboard port. Its broker defaults to port 15673 and supports `ESTATEWATCH_QUEUE_TEST_PORT`. The dashboard and RabbitMQ management services are intended for loopback access. [Verification and startup details](DEMO.md#p15-operations-dashboard) · [Metric limits](LIMITATIONS.md#p15-operations-dashboard)
