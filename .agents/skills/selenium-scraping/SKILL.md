---
name: selenium-scraping
description: Implement, verify, or debug EstateWatch Selenium Remote WebDriver scrapers for JavaScript-rendered listings. Use for Tecnocasa, rendered DOM selectors, browser pagination, session cleanup, and local browser tests.
---

# EstateWatch Selenium scraping

Run commands from the EstateWatch repository root. Read `AGENTS.md`, the active milestone in `PROGRESS.md`, and the browser automation section of `spec-p0.md`. For Tecnocasa, use `docs/sources/tecnocasa.md` for verified selectors, routes, and access conditions. Use `DEMO.md` for reproduction and `docs/learning/p0.5-browser-automation.md` for the performance comparison.

## Choose the transport and verify scope

- Inspect the public entry point and access conditions before implementing a source. Compare the initial HTTP response with the rendered DOM. Use direct HTTP when the required data is reliably available there through permitted access. Use Selenium when extraction depends on the mounted DOM or browser interaction.
- Record verified selectors, response paths, source-scoped IDs, pagination, field mapping, and unknowns in `docs/sources/`. For Tecnocasa, keep discovery within the supplied Grand Tunis sale search. Follow its observed next numbered link and visit only the detail URLs discovered in scope.
- Validate navigation destinations, keep page and unique-listing budgets, pace requests, and stop on access denial or rate limiting. The Tecnocasa defaults are two pages, 20 listings, and at least 1,500 ms between navigation starts. Keep live smoke runs explicit.

## Implement the browser flow

- Reuse `apps/php-worker/src/Browser/BrowserSession.php` and `BrowserConfig.php`. The PHP worker connects to `http://selenium:4444` on the Compose network by default. Use one session for discovery and detail visits and release it in `finally`. The Compose service has one slot, so run browser tests, benchmarks, and scrapes serially.
- Wait for the state you need. On the results page, require a visible scoped card and verify the active page if pagination is present. On a detail page, require a visible title with text and mounted content. For DOM replacements, wait for the new state and reacquire elements. Apply bounded explicit waits.
- Take a rendered HTML snapshot after readiness and parse it locally. Use WebDriver calls for browser state and interactions. Keep the browser adapter, HTML parser, and mapper separate as in `apps/php-worker/src/Sources/Tecnocasa/`. Stop when the scoped next link is absent, a batch yields no new IDs, or a budget is reached.
- Validate mapped data with `shared/schemas/listing.schema.json` and the shared canonicalization rules before transactional persistence. Keep unknowns null, preserve ambiguous source values as evidence, omit unnecessary contact data, and keep monetary values as three-place decimal strings in JSON and DECIMAL in MySQL. A bounded run cannot establish inactivity.

## Verify locally

Use sanitized fixtures for parser tests and the fictional Compose playground for integration. Build the worker images with `make up` on a fresh checkout or after dependency changes.

```sh
make test
make browser-up
make browser-health
BROWSER_TEST_METRICS=1 make test-browser
make browser-down
```

`make test` runs the normal PHP and Python suites and MySQL integrations. The browser suite checks delayed rendering, cookie continuity, pagination, transactional replay, and cleanup on success, timeout, and denial. Keep the browser services running until any additional browser checks finish. Use `make browser-benchmark` for the local transport comparison or `make browser-python` for the optional Python playground client.

If the suite reports an occupied slot after teardown, inspect Selenium status before stopping the service.

```sh
docker compose exec -T selenium curl -fsS http://localhost:4444/status
```

Check each slot's `session` field. If it clears shortly after teardown, report the immediate assertion failure and the later status separately. If it stays occupied, investigate the session shutdown. For extraction failures, record the run category, phase, and expected condition. `BROWSER_DIAGNOSTICS=1` enables CLI diagnostics under `var/browser/`. Use sanitized fixtures and keep diagnostic artifacts out of commits.

## Run an explicit live smoke test

Review the source access notes before a requested live run. With the worker built, migrations applied, and Selenium running, use a small bound. Replay only when verifying deduplication.

```sh
make scrape SOURCE=tecnocasa MAX_PAGES=1 MAX_LISTINGS=2
make logs SOURCE=tecnocasa
```

Report the observed run status, counts, and any failure category. For a replay, check that unchanged records retain their identities and baseline snapshots. Keep fixture, local browser, and live results distinct.
