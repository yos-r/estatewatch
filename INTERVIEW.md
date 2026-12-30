# Interview practice

## P0.1

1. **How do you choose an extraction strategy?** Inspect the initial public HTML for visible and embedded data. Compare it to the rendered DOM and requests when necessary. Select the simplest sufficiently stable and permitted source representation. Vinci's loader data made a browser unnecessary for this adapter.
2. **Why did you keep money as a string in JSON?** Binary floating point can approximate decimal fractions. A fixed-scale string preserves the lexically parsed amount exactly from PHP through JSON and into MySQL DECIMAL.
3. **How does idempotency work?** A unique source-and-identity key guards the database. Persistence locks the row, compares normalized content hashes and creates a snapshot only on insertion or content change.
4. **How do you distinguish a broken selector from a clean empty result?** A known response with a present empty result envelope differs from one with a missing selector or loader path. For an established unfiltered feed, an empty first page still deserves investigation.
5. **Which failures should a scraper retry?** Transient server and connection failures, timeouts and rate limits can warrant a bounded retry. Respect Retry-After and stop on denial or authentication errors. Retrying an unchanged parser against the same deterministic representation usually provides no benefit.

### Scenarios

1. Listings drop from 12 to zero after a website release, while the server returns 200. How would you distinguish a real inventory change from a parser regression and protect stored inventory?
2. A live record's structured price and newly displayed price differ and a second worker attempts to save the same identity. What evidence would you need to choose the canonical amount, and how should the writes behave?

### Independent coding exercise

Add an offline paginated discovery test with a duplicate on page two and a unique record after it. Verify that the duplicate receives no detail request and the unique listing cap still holds. Use only controlled responses and document the expected request sequence.

## P0.2

1. **What does Requests gain by keeping one Session?** The sequential requests can reuse TCP/TLS connections and share session cookies and default headers.
2. **Why yield candidates from discovery?** The caller can finish the current detail before advancing discovery. Once the detail limit is reached, the generator leaves remaining index pages unfetched.
3. **Why validate twice?** Pydantic enforces Python types and pricing invariants. JSON Schema enforces the shared serialized contract also used by PHP.
4. **Why did a bathroom zero become null?** Two observed pages reported zero in JSON-LD and mentioned bathrooms in prose. The worker keeps zero as raw evidence with a warning.
5. **How do both workers agree on content changes?** Both hash the same canonical representation, excluding observation timestamps and execution metadata while normalizing Unicode and unordered collections.

### Scenarios

1. A new release makes the search respond with a same-host redirect and the stored listings still look healthy. Describe how the worker responds and what you would verify before changing its redirect policy.
2. Two operators start an Immoland collection at once. Explain how the host lock relates to HTTP pacing, the listing identity key and the listing transaction.

### Independent coding exercise

Use the sanitized Immoland exercise HTML to implement a typed summary parser with Beautiful Soup, a dictionary of fact labels, Decimal pricing and pytest cases for missing and ambiguous values. [Requirements and expected output](docs/learning/p0.2-python-worker.md#independent-exercise)

## P0.3

1. **What made the existing PHP runner reusable?** Its loop already needed only discovery, detail and mapping. Replacing the concrete Vinci type hints with small interfaces made that boundary explicit.
2. **Why does relative XPath matter?** `.//` restricts selection to the current card, preventing a parser from reading another card's URL or price.
3. **How did structured data supplement visible facts?** The URL-matched property JSON-LD supplied zoned dates and the monthly price unit. Visible fields carried the price qualifiers and commercial reference.
4. **Can a price inquiry button mean the listing has no public price?** On the inspected Century 21 sale, the button coexisted with a visible amount. Treat the amount and action as separate evidence.
5. **How do you catch a markup regression when HTTP still returns 200?** Test the required result envelope and actual field extraction against focused markup variations. Keep optional fields nullable and surface required structure failures.

### Scenarios

1. A card heading moves its detail link but keeps an unrelated agency link nearby. How would you scope the selector and verify the correct link survives the change?
2. The detail URI is valid, but its body reveals a different listing ID. Describe the rejection and how to distinguish it from a legitimate slug change.
3. A structured date includes a timezone and the SEO graph supplies a different timestamp. Which source would you use for publication and why?

### Independent coding exercise

Diagnose a changed link layout, update the relative XPath and add a regression test. [Exercise and expected behavior](docs/learning/p0.3-adapter-reusability.md#independent-exercise)

## P0.4

1. **How did you identify the frontend listing request?** The browser document had an empty root. DevTools showed a same-origin JSON POST carrying the visible search filters and returning matching records under `value[].content`.
2. **How did you decide which browser headers to reproduce?** Start from the observed method, path, body and media type. A clean cURL POST worked with JSON headers and a descriptive client identity, without a preload, session cookie, Origin or Referer.
3. **Why use one HTTPX Client?** It pools connections and keeps matching cookies. It also gives separate timeout controls for connection establishment, socket activity, and waiting for a connection.
4. **How did you verify pagination?** Two live requests with `skip=0` and `skip=2` and a shared `top=2` returned distinct IDs. Mocked tests cover repeated and overlapping pages, empty results, and limits.
5. **How do you detect an undocumented response change?** Check response Content-Type before decoding, validate required wire keys and types, and separate schema errors from a genuinely empty result envelope.

### Scenarios

1. A frontend release renames the `value` array and the HTTP response remains 200. Which validation should fail and what would you check in Chrome?
2. A new result appears between two offset requests. Which duplicate defenses still work, and which records could the scraper still miss?

### Independent coding exercise

Implement the fictional cursor parser and diagnose the controlled HTTP 200 HTML response. [Inputs and expected behavior](docs/learning/p0.4-network-extraction.md#scenarios-and-independent-exercise)

## P0.5

1. **Where does ChromeDriver execute when the PHP worker calls `get()`?** In Selenium's browser node. The worker sends an HTTP WebDriver command identified by its session ID.
2. **Why did a completed HTML document have no Tecnocasa cards?** Frontend initialization was still mounting its result component. The adapter waits for visible Grand Tunis result cards and the active page number.
3. **How do you know an action populated a fresh batch?** Track distinct source IDs across batches. For Tecnocasa also check the numbered active marker and exact destination URL.
4. **Why can `close()` leave memory allocated?** The command closes one browsing context. Other tabs and the browser session can remain active. The worker calls `quit()` from `finally`.
5. **How would you investigate a slow browser scrape?** Separate session setup, navigation, readiness waits, remote element commands, local parsing and database writes. Check browser resource timings and the node's memory.

### Scenarios

1. The second index returns the first page's IDs while its active marker says page 2. What should discovery report, and how would you check whether the source changed or the selector is too broad?
2. A bounded job logs a selector timeout and the Selenium slot remains occupied. Which log entry and server evidence would let you distinguish a hung command from a missing cleanup path?

### Independent coding exercise

Implement the unsolved WebDriver listing exercise and diagnose the stale-element case. [Instructions and expected behavior](docs/learning/p0.5-browser-automation.md#independent-exercises)

## P0.6 reliability and proxies

1. **Who resolves the destination through Squid?** The worker resolves the Squid service name. Squid resolves the allowed origin and opens the upstream socket.
2. **Why keep the HTTP clients open?** The connection pool can reuse idle TCP and TLS connections. The session also preserves cookies within the collection.
3. **Why did the Chromium test receive 407?** The browser session's manual W3C proxy capability provided the proxy host and port without supplying credentials to the Basic challenge.
4. **When should a 429 be retried?** For a replay-safe operation with available attempts and enough budget to respect the server's minimum wait. An excessive delay ends the bounded run.
5. **How can you test transaction atomicity?** Force the snapshot insertion to fail after a listing update. The rollback assertion checks for the original price, original hash and a single original snapshot.

**Scenario 1.** A pool route fails at TCP connection but another responds. Explain when fallback is valid, what cooldown changes, and how a subsequent probe restores the first route.

**Scenario 2.** A search returns HTTP 200 and all expected prices are null. Explain what source evidence distinguishes on-request prices from a broken parser and which data-quality counts would help.

**Unsolved exercise.** Implement the bounded Python retry function and deterministic pytest cases, then compare failure semantics with the PHP transport. [Exercises and debugging case](docs/learning/p0.6-exercises.md) · [Full interview set](docs/learning/p0.6-reliability-and-proxies.md#fifteen-technical-interview-questions)

## P1.1 — RabbitMQ and worker orchestration

1. **When does the publisher report success?** After a broker confirm and a mandatory routing check. Scraping and its business outcome happen later.
2. **What does prefetch one control?** The number of unacknowledged deliveries held by each worker. It gives other available consumers a chance to receive jobs.
3. **Why issue a manual ACK after persistence?** A crash before persistence then leaves a delivery that RabbitMQ can recover. A crash after persistence can cause duplicate execution, so listing writes must be idempotent.
4. **Which durability controls survive a restart?** The durable exchange and queue recover with the persistent accepted messages in the retained broker volume.
5. **Why does a job ID differ from a run ID?** Redelivery preserves the command identity while execution has its own run identity. The source-scoped listing identity survives across jobs observing the same property.

**Scenario 1.** The PHP queue shows 60 Ready and one Unacked. Explain how the queue counters, consumer prefetch, execution timing and MySQL outcomes distinguish backlog from a stuck consumer.

**Scenario 2.** The publisher gets an ACK and a mandatory return. Trace both protocol responses and explain what the producer should report. Then describe how the investigation differs when the command was routed but the worker is absent.

**Unsolved exercise.** Build a Python producer and consumer for fictional property-processing work. Handle a duplicate after committing the result and before ACK, then diagnose an independently misconfigured route or unreachable broker. [Full interview set and exercise](docs/learning/p1.1-message-queues.md)


## P1.2 — Autonomous execution and recovery

1. **How does cron avoid duplicate job creation?** A unique source-plus-UTC-minute key and the source mutex serialize occurrence registration.
2. **What happens if MySQL commits a run before the worker crashes?** Recovery finds its persisted run ID and finalizes the existing outcome before settling a redelivery.
3. **Why does the retry scheduler store an eligibility time?** It enforces the delay after restarts and handles Retry-After values longer than the TTL tiers.
4. **What can happen after a broker confirm and before the database marker is written?** Reconciliation can publish another copy. Only one claim for that attempt can run.
5. **Why process jobs outside the consumer's AMQP loop?** The connection owner can service heartbeats and safely settle its original delivery tag while the child is busy.

**Scenario 1.** A competing source job remains Unacked for eight seconds while another worker finishes. Explain how you would verify mutual exclusion, distinguish it from a heartbeat timeout and identify the eventual owner.

**Scenario 2.** The database says a retry is due and there is no ready message. Which records tell you whether the TTL transfer was lost, the source is still active or the first publisher never recorded a confirm?

**Independent work.** Implement the cron/Bash producer wrapper and deterministic retry classifier. Analyze the fictional job table and the unsolved redelivery debugging case. [Fifteen answered questions, five scenarios and exercises](docs/learning/p1.2-autonomous-execution.md)

## P1.4 — Playwright interview practice

| Question | Answer |
| --- | --- |
| How does the Python worker communicate with Chromium? | The Python Playwright runtime starts a local driver that launches and controls the browser. |
| What is the boundary between a context and page? | A context provides isolated session state and configuration. A page represents one tab inside it. |
| Why can a locator survive a rerender? | It resolves against the current DOM when used. A cached ElementHandle points to the previous node. |
| What does a navigation timeout tell you? | The configured document readiness signal was not reached before the deadline. Inspect application readiness separately. |
| How does Playwright coexist with the blocking RabbitMQ consumer? | The current execution child runs Playwright while the parent maintains AMQP heartbeats and settles the delivery after execution completes. |

1. A redirected site returns HTTP 200 with a new title and zero cards. Identify the scope and readiness checks to inspect before changing any selector.
2. A failed detail is followed by a successful one. Explain which rows and snapshots the repository writes and how the run reports a partial result.

**Independent exercise.** Add the fictional disabled-pagination regression in the [walkthrough](docs/learning/p1.4-playwright.md). The walkthrough has fifteen answered questions and five debugging scenarios.

## P1.5 — Operations dashboard

1. **What does a confirmed publication establish?** RabbitMQ acknowledged the mandatory publish and the producer did not receive a routing return. Execution still needs a consumer, a claim and an attempt outcome.
2. **Why can dead-letter message depth exceed the number of dead-lettered jobs?** The broker can hold delivery failures such as invalid commands outside the MySQL job registry. The dashboard reads each count from its own system.
3. **How do you paginate a mutable listing table predictably?** Use an allowlisted sort expression and a unique ID as a tie-breaker. Fetch the count and rows in one read transaction. Offset pagination can still shift between requests if new rows arrive.
4. **What makes a replay auditable?** The operator verifies the fix, the existing recovery command checks the confirmed terminal state, and a new job preserves the parent link and correlation ID.
5. **Why calculate schedule previews with the existing cron evaluator?** It preserves accepted syntax, day-of-month and weekday matching, and timezone behavior across the scheduler and API. The configured slot can be skipped because of overlap or an operational outage.

**Scenario 1.** An operator publishes two bounded jobs and sees the ready depth grow while execution stays at zero. Compare consumer subscriptions, persisted publication timestamps and the requested routing language to identify where delivery paused.

**Scenario 2.** A source's validation failure rate is low while its rejection count rises. Compare the parsed denominator with the run's transport, parsing and schema indicators. Open affected attempts and inspect the classification and aggregate HTTP statuses.

**Unsolved exercise.** Replace offset pagination for the last-seen listing sort with an opaque cursor over the UTC timestamp and listing ID. Handle equal timestamps and show how the UI can page backward without introducing duplicate rows.
