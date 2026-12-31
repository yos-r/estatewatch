# EstateWatch

EstateWatch collects and tracks listings from six Tunisian real estate sites. PHP and Python workers use HTTP clients, Selenium, and Playwright, with persistent sessions and authenticated proxies that rotate between routes and fail over when a route is unavailable. RabbitMQ handles scrape jobs, cron schedules collection, and Toxiproxy supports controlled network fault testing. MySQL stores listings and price history, while structured logging and bounded retries help diagnose and recover from failures. A web dashboard brings operations into view.
[![Dashboard demo preview](docs/media/estatewatch-dashboard.jpg)](docs/media/estatewatch-dashboard.mp4)

Watch the 52second demo here https://youtu.be/cxd2H14xCBw
## Technology stack

[![PHP 8.3](https://img.shields.io/badge/PHP-8.3-777BB4?logo=php&logoColor=white)](apps/php-worker/composer.json)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](apps/python-worker/pyproject.toml)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](compose.yaml)
[![MySQL 8.4](https://img.shields.io/badge/MySQL-8.4-4479A1?logo=mysql&logoColor=white)](compose.yaml)
[![RabbitMQ](https://img.shields.io/badge/RabbitMQ-4.2-FF6600?logo=rabbitmq&logoColor=white)](compose.yaml)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=20232A)](apps/dashboard/web/package.json)
[![Selenium](https://img.shields.io/badge/Selenium-WebDriver-43B02A?logo=selenium&logoColor=white)](apps/php-worker/composer.json)
[![Playwright](https://img.shields.io/badge/Playwright-1.57-2EAD33?logo=playwright&logoColor=white)](apps/python-worker/pyproject.toml)

| Area | Technologies and project experience |
| --- | --- |
| Scraping in PHP | PHP 8.3, Guzzle over cURL, Symfony DomCrawler, CSS selectors, XPath, DOM and JSON-LD parsing |
| Scraping in Python | Python 3.12, Requests, HTTPX, Beautiful Soup, lxml, JSON APIs and Playwright |
| Browser automation | Selenium Remote WebDriver with Chromium for JavaScript-rendered pages; Playwright with Chromium |
| HTTP and sessions | Headers, cookies, redirects, timeouts, TLS verification, request inspection, bounded pagination and source-specific public APIs |
| Proxy operations | Authenticated Squid routes, ordered pool rotation, persistent job assignment, TCP preflight, failover and Toxiproxy fault injection |
| Storage and queues | MySQL 8.4, transactional listing and snapshot writes, duplicate handling, RabbitMQ and durable job lifecycle |
| Dashboard | React 19, TypeScript, Vite and FastAPI |
| Reliability | Bounded retries, Retry-After, error classification, structured logs, PHPUnit, pytest and fixture integration tests |
| Operations and collaboration | Docker Compose, Linux containers, Make and Bash workflows, UTC cron scheduling, Git |

Implementation and test details are linked from [PHP dependencies](apps/php-worker/composer.json), [Python dependencies](apps/python-worker/pyproject.toml), [the dashboard](apps/dashboard/web/package.json), and [the local reliability demo](DEMO.md).

## What it does

- Uses HTML parsers, JSON responses, or browser automation depending on the source.
- Converts each source's data to one shared listing format.
- Checks records against a shared JSON Schema.
- Stores listing changes and price history in MySQL.
- Runs bounded collection jobs through RabbitMQ.
- Includes tests

## Sources

| Site | Worker | How listings are collected |
| --- | --- | --- |
| [Vinci](docs/sources/vinci.md) | PHP | Reads embedded listing data from HTML. |
| [Century 21](docs/sources/century21.md) | PHP | Parses listing and detail pages with XPath and JSON-LD. |
| [Tecnocasa](docs/sources/tecnocasa.md) | PHP | Opens pages with Selenium and parses the rendered HTML. |
| [Immoland](docs/sources/immoland.md) | Python | Uses Requests, Beautiful Soup, and JSON-LD. |
| [RE/MAX](docs/sources/remax.md) | Python | Sends the public search POST with HTTPX and reads JSON listings. |
| [Mubawab](docs/sources/mubawab.md) | Python | Uses Playwright to open the scoped sale search. |

The [source registry](shared/source-configs/sources.json) lists each source's scope, limits, and status. Read a source's notes before running it against the live site.

## Start the dashboard

Requirements are Docker Compose and Make. From the repository root, run:

```sh
make dashboard-up
```

Open [EstateWatch Operations](http://127.0.0.1:8088). The command starts MySQL and RabbitMQ, applies database migrations, and starts the dashboard. Use `DASHBOARD_PORT=8090 make dashboard-up` to choose another port. Stop the dashboard with `make dashboard-down`.

The demo database starts with no collected listings. Start the workers before submitting dashboard jobs:

```sh
make broker-health
ESTATEWATCH_QUEUE_LIVE=1 make workers-up
make queues
```

You can also publish a job from the terminal. Start the broker, check it, publish a bounded job, then inspect the queue and job state:

```sh
make broker-up
make broker-health
make publish SOURCE=remax MAX_PAGES=1 MAX_LISTINGS=3
make queues
make jobs SOURCE=remax
```

The publish command puts the job on RabbitMQ. A running worker must consume it. Start both source workers with `ESTATEWATCH_QUEUE_LIVE=1 make workers-up`, or run one in the foreground with `ESTATEWATCH_QUEUE_LIVE=1 make worker-php` or `ESTATEWATCH_QUEUE_LIVE=1 make worker-python`. Stop background workers with `make workers-down`.

To test a manual job with a network fault, run `make fault-up` and open **Sources → Bounded collection**. Choose an available **Proxy pool**, then pick latency, bandwidth limiting, or connection reset under **Toxiproxy fault**. The worker applies the preset to the selected route for each automatic attempt. **Job details** shows the chosen fault. Use `make fault-down` after fault-enabled jobs finish.

## Run a source from the command line

```sh
make up
make migrate
make sources
make scrape SOURCE=remax MAX_PAGES=1 MAX_LISTINGS=3
make listings
make runs SOURCE=remax
```

`make scrape` chooses the PHP or Python worker from the registry. For Tecnocasa, run `make browser-up` first. The workers collect at most two pages and 20 listings by default. The command above lowers those limits for a small RE/MAX run.

## Common commands

| Purpose | Command |
| --- | --- |
| List configured sources | `make sources` |
| Start and check RabbitMQ | `make broker-up` · `make broker-health` |
| Publish a bounded RabbitMQ job | `make publish SOURCE=remax MAX_PAGES=1 MAX_LISTINGS=3` |
| Check queue and job status | `make queues` · `make jobs SOURCE=remax` |
| Start, check, or stop background workers | `ESTATEWATCH_QUEUE_LIVE=1 make workers-up` · `make workers-status` · `make workers-down` |
| Collect a bounded sample | `make scrape SOURCE=immoland MAX_PAGES=1 MAX_LISTINGS=3` |
| View recent listings | `make listings` |
| View recent runs | `make runs` |
| View runs for one source | `make logs SOURCE=remax` |
| View listing snapshots | `make snapshots SOURCE=immoland` |
| Run the standard test suites | `make test` |
| Stop Compose services and keep database data | `make down` |

Queue workers and schedules use separate commands. See the [queue instructions](DEMO.md#p12-autonomous-execution-fixture-lab) before starting them. The dashboard's job and schedule controls also require workers or the scheduler to be running.

## Languages and packages

| Part | Main packages and tools |
| --- | --- |
| PHP worker | Guzzle, Symfony DomCrawler, Symfony CssSelector, Opis JSON Schema, Monolog, PDO MySQL, php-webdriver, php-amqplib |
| Python worker | Requests, HTTPX, Beautiful Soup, lxml, Pydantic, jsonschema, PyMySQL, Pika, Playwright |
| Dashboard API | FastAPI, Uvicorn, PyMySQL, HTTPX |
| Dashboard web app | React, TypeScript, Vite, Tailwind CSS, Recharts, Lucide React |
| Services and tests | MySQL, RabbitMQ, Selenium, Chromium, PHPUnit, pytest, FFmpeg |

See the [PHP dependencies](apps/php-worker/composer.json), [Python dependencies](apps/python-worker/pyproject.toml), [dashboard API dependencies](apps/dashboard/api/requirements.txt), and [dashboard web dependencies](apps/dashboard/web/package.json).

## Tests

`make test` runs the standard offline and database-backed tests. These tests use local fixtures and do not scrape public sites.

| Tests | Command |
| --- | --- |
| PHP offline tests | `make test-php` |
| PHP MySQL tests | `make test-db` |
| Python offline tests | `make test-python` |
| Python MySQL tests | `make test-python-db` |
| Dashboard tests | `make test-dashboard` |
| Queue tests | `make test-queue` |
| Selenium and Playwright tests | `make browser-up` then `make test-browser` or `make test-playwright` |

The [demo notes](DEMO.md) contain the measured results and commands. The [learning guide](LEARNING.md), [interview questions](INTERVIEW.md), and [known limitations](LIMITATIONS.md) explain the project in more detail.

## Record the dashboard demo

The checked-in demo was recorded from the local dashboard. To record it again, start the dashboard, install Python 3.12 and FFmpeg, then run:

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r apps/dashboard/demo/requirements.txt
.venv/bin/python -m playwright install --only-shell chromium
.venv/bin/python apps/dashboard/demo/record.py
```

The new video is written to `var/dashboard-demo/estatewatch.mp4`.
