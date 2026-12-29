# EstateWatch Engine

A bounded real estate monitoring engine for Tunisian sources. P0.1 provides the Vinci PHP collection pipeline. The shared registry includes all six target sites and tracks adapter readiness.

## Run locally

Requires Docker with Compose and Make. Run from the repository root.

```sh
make up
make migrate
make sources
make test
make scrape SOURCE=vinci MAX_PAGES=1 MAX_LISTINGS=3
make listings
make runs
```

The worker runs as a one-shot container. MySQL 8.4 stays running in Compose on a private network with a named volume. Use `make down` to stop services while retaining data. Compose accepts DB passwords and an identifying HTTP user agent through `.env`. See [.env.example](.env.example). If the development volume already exists, changing the password variables alone does not change existing MySQL accounts.

Vinci defaults to two pages and 20 detail candidates per run. CLI overrides can lower these limits. Adjust the registry deliberately to raise them after reviewing the source's access conditions. Review [Vinci's public access notes](docs/sources/vinci.md) before a live run. The source has no scheduled collection.

- `make test-php` runs offline parser, mapping, validation and mock HTTP tests.
- `make test-db` runs a MySQL test that writes and cleans up a separate synthetic source.
- `make listings` returns up to 50 stored listings as JSON lines.
- `make runs` returns up to 20 recorded runs as JSON lines. Structured run and listing-quality logs also stream to stderr during a scrape.

## Execution flow

1. The CLI checks the registry for an enabled, implemented adapter and validates the run limits. MySQL acquires a host lock so two EstateWatch jobs cannot scrape the same host concurrently through this database.
2. Guzzle requests the index. DomCrawler finds the embedded loader script. A restricted literal parser reads the index result and yields listing IDs and slugs. Duplicate IDs are skipped before detail requests.
3. The adapter fetches each selected detail URL and checks that its ID agrees with discovery. The mapper populates the canonical fields, preserves relevant raw attributes and reports ambiguity. Opis validates the draft 2020-12 schema before a database write.
4. MySQL uses the source and stable identity key to acquire a row lock. An observation updates last-seen. The initial insert and meaningful changes each add a snapshot in the same transaction as the listing write.
5. The CLI emits a JSON run summary and persists the counters. It exits successfully when the run completes without collection errors and saves at least one listing. Review quality warnings even on successful runs.

See the [master specification](spec-p0.md), [progress](PROGRESS.md), [walkthrough](LEARNING.md), [interview practice](INTERVIEW.md), [demo](DEMO.md) and [limitations](LIMITATIONS.md).
