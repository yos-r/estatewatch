# Learning guide

## P0.1 — From public HTML to a repeatable database observation

Budget 5–6 study hours. Use the first hour for access checks and HTML inspection, then trace discovery, mapping and storage before running the demo. Spend the final hour comparing raw and normalized fields and answering the interview prompts.

1. **Discovery.** Use DevTools View Source or curl to inspect the initial response. The rendered Vinci card is visually useful, while the serialized loader provides the stable ID. Try locating the detail route from the public application link code.
2. **Parsing.** Step through the index method in `Parser.php`. Its CSS selector locates a script node, and the loader reader accepts a bounded number of nested literal levels. Test a selector change with the local fixture.
3. **Normalization.** Follow `price_final` from the literal lexer to PDO. The lexer retains numeric tokens as text. Compare fractional prices with locale-formatted text and examine why `1,234` needs source context. Inspect the room and land conflict tests.
4. **Persistence.** Read the unique index and row lock together. The unique index arbitrates stable identity, and the lock serializes content comparison and history creation. Compare first-seen, last-seen and snapshot counts across the two demo runs.
5. **Debugging.** Inspect the run metrics first. HTTP errors point to the network and access layer. A 200 response with a selector failure points to the representation or an interstitial. A validation error identifies a schema path. For a database issue, confirm MySQL health, migration status and the committed run counters.

[Walk through a bounded live run](DEMO.md) and [practice explaining your decisions](INTERVIEW.md).

## P0.2 — Python from Requests to MySQL

Run `make test-python` and trace one fixture through `parse_index`, `parse_detail`, the mapper, and the two validation layers. Compare the money fixtures against PHP `Terms`. Then run `make test-python-db` to follow the same input through an insert, a replay, and a price change. The Python walkthrough covers packaging and imports, HTTP sessions, dataclasses and Pydantic, collections and generators, DB-API transactions, logging and pytest. [Python worker walkthrough and independent exercise](docs/learning/p0.2-python-worker.md)

## P0.3 — A second PHP adapter through the same runner

Trace one Century 21 card through `DOMDocument`, `DOMXPath`, the adapter's URL and identity checks, and the shared canonical mapper boundary. Compare a relative XPath with the equivalent CSS selector and replay the heading redesign with PHPUnit. The guide covers the interface change, metadata precedence and a separate unsolved exercise. [Century 21 walkthrough](docs/learning/p0.3-adapter-reusability.md)

## P0.4 — From browser traffic to an HTTPX adapter

Compare the app shell with the JSON listing POST, then trace `value[].content` through the strict source models and canonical mapper. Explain which browser headers were unnecessary in the cURL probe, how a pooled client keeps ordinary cookies, and why the worker advances `skip` using a stable page size. Reproduce the schema-change test and loopback benchmark before attempting the independent exercise. [Network extraction walkthrough](docs/learning/p0.4-network-extraction.md)

## P0.5 — Tecnocasa and browser automation

- Follow a W3C command from `RemoteWebDriver::create()` through Selenium Standalone, the Chromium node and ChromeDriver. Inspect one busy slot during a test and the free slot after `quit()`.
- Explain why the live result heading, card link and active page are stronger readiness signals than `document.readyState`. Reproduce delayed rendering, disabled controls, stale nodes, duplicate batches and expiry in the playground.
- Compare remote element requests with a rendered DOM snapshot fed to DomCrawler. Use the controlled timings to distinguish startup, navigation, explicit wait, extraction and persistence costs.
- Compare the PHP and Python clients using the same browser service and cookie profile lifetime. Use the debugging exercise to practice handling a DOM replacement.
- [Walkthrough, measurements and independent exercises](docs/learning/p0.5-browser-automation.md)

## P0.6 reliability, proxies and data quality

- Trace plain forwarding and HTTPS CONNECT through the same Squid instance. Compare direct, valid, absent and invalid proxy authentication while verifying the local origin certificate.
- Run the same transport failure in Guzzle and Python and compare elapsed, attempt and response counters. Read-timeout and job-budget semantics depend on the client.
- Investigate a pooled route's outage and recovery before comparing it to an origin 503 or a 403. Confirm Selenium document and image traffic in independent access events.
- Replay a local listing, change its price, and examine the hash transition and transaction rollback case. Use the quality statistics to find empty inventory, broken selectors and missing fields.
- [Walkthrough, fifteen answered questions and five interview scenarios](docs/learning/p0.6-reliability-and-proxies.md) · [Three independent exercises and an unsolved debugging case](docs/learning/p0.6-exercises.md)

## P1.1 — Message queues and worker orchestration

- Follow a command from the registry through publisher confirms, a direct binding and a manual-ACK callback. Identify the separate broker, delivery and business outcomes.
- Use the fixture lab to observe one ready job behind one unacknowledged job. Compare queue waiting time, execution duration and end-to-end latency.
- Trace a kill after a MySQL listing commit. Check redelivery, persisted run identity and the unchanged snapshot count.
- Practice reading the RabbitMQ management interface and diagnosing routing, connectivity and queue growth. [Walkthrough, 15 answered questions, five scenarios and unsolved exercises](docs/learning/p1.1-message-queues.md)


## P1.2 — Autonomous execution and recovery

- Follow a UTC slot through cron, the occurrence key, a confirmed publish, the MySQL claim and final ACK.
- Trace an interrupted execution by job UUID and run token. Compare recovery before any run committed with recovery after a final run exists.
- Inspect a TTL retry and an explicit terminal dead-letter publication. Compare request-level retry counts with the new attempt number and trace the Retry-After eligibility time.
- Compare the PHP and Python connection owners. Stop a worker during a fixture run, and locate the run completion, acknowledgement and shutdown events.
- Solve the independent Bash, retry-policy and crash-recovery exercises before discussing the debugging exercise. [P1.2 learning guide](docs/learning/p1.2-autonomous-execution.md)

## P1.4 — Synchronous Playwright

Start with the delayed locator and context tests. Compare the detached ElementHandle with its re-resolving locator. Follow the selected JSON response through the request events, then compare transferred bytes after media interception. Trace a scheduled fixture run through the synchronous browser child, existing MySQL snapshot transaction and parent ACK. Run the independent async navigation example and explain what each await suspends. [Walkthrough and exercises](docs/learning/p1.4-playwright.md)

## P1.5 — Reading operational state

Trace a publication from the source form through the PHP producer, RabbitMQ ready depth, attempt claim and ACK. Compare the broker's instantaneous depths with the MySQL job lifecycle and run-level counters. Follow a listing from its newest record to historical snapshots and compare the decimal strings in the CSV and JSON exports. For scheduler debugging, compare the configured slot, cron heartbeat, recorded occurrence and linked job. The fixture lab runs this path without contacting public sites. [Operations demo](DEMO.md#p15-operations-dashboard)
