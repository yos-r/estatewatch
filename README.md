# EstateWatch Engine

A bounded real estate monitoring engine for Tunisian sources. Vinci, Century 21 and Tecnocasa run in PHP. Immoland and RE/MAX run in Python. All five use the same listing contract, normalization dictionaries and MySQL database. The registry tracks the readiness of all six target sites.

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

The workers run as one-shot containers. MySQL 8.4 stays running in Compose on a private network with a named volume. Use `make down` to stop services while retaining data. Compose accepts DB passwords, a user agent and an optional HTTP request delay through `.env`. If the development volume already exists, changing the password variables alone does not change existing MySQL accounts. See [.env.example](.env.example).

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
