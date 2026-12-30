# Known limitations

- Vinci, Immoland, Century 21, RE/MAX and Tecnocasa support bounded live collection. Century 21 is scoped to the approved unfiltered public search and its published same-origin pagination and detail routes.
- Century 21 keeps generic area and unit prices as raw evidence. The two sampled details did not establish a dedicated amenity section, and support for alternate live layouts remains unverified.
- Vinci uses public loader internals. Its fixtures cover the currently supported literal shape. New syntax or selectors may require a parser update. PHP uses the configured read-timeout value as Guzzle's total deadline.
- Immoland uses public result cards, the observed next link, visible detail fields and a subset of JSON-LD. Empty-result and alternate layouts have limited live coverage. A missing result envelope raises a parse error. A zero-record run is reported as failed.
- Immoland stores unqualified area and timezone-free `datePosted` values as raw evidence. Bathroom zeros in JSON-LD are treated as unverified. Unmapped categories and conflicting counts or prices produce warnings. Amenity recognition uses standalone labels. Rental period, negotiability, advertiser details and full free-text extraction remain incomplete.
- The RE/MAX JSON POST is undocumented and limited to the supplied Tunisia and transaction scope. Offset pages are sorted by a mutable update timestamp and can drift between requests. French public links and titles are required. Area units, media URLs, agency names, publication dates and status-code mappings remain unverified. Hidden price, address, and coordinate values are excluded. An unexpected search envelope, redirect, denial or rate limit terminates the run. Individually malformed rows can be rejected when the surrounding envelope and remaining records are valid.
- The direct HTTP adapters fail closed on redirects. Tecnocasa checks the final browser URL against the expected route after navigation. The Python worker uses separate network timeout phases. Origin 401, 403 and 451 stop collection. HTTP 429 can be replayed for a safe operation within its retry budget. The runtime has no automated robots or terms monitor. Review conditions before live operation.
- Vinci, Immoland and Century 21 refetch the selected details. RE/MAX uses the index response to avoid per-listing requests. Cache validation, longitudinal source health, full inventory reconciliation and advanced reliability are deferred. A bounded collection never infers inactivity.
- Python dependency ranges are declared in `pyproject.toml`, without a transitive lockfile. The demo records the installed direct runtime and test versions.
- The two original Immoland live runs preceded the fixture-tested adjustment that makes first-seen equal last-seen at insertion. Existing first-seen values are preserved. The replay count was computed using the initial snapshot time.
- Tecnocasa has live coverage for the first two numbered Grand Tunis result pages and a bounded sample of details. In early probes the index and a terrain detail showed a footer before the listing components mounted. The adapter waits up to 12 seconds by default. A new layout, unexpected empty result or visible denial stops the bounded run.
- Tecnocasa has sparse live evidence for bathrooms, residential subtype, specialized amenities and scope variants. Generic surfaces are preserved as raw evidence, and unknown fields remain null. The diagnostics retain an HTML outline and severity counts from live pages. Screenshots are limited to the local playground.
- The browser comparisons are single-machine samples. Resource Timing can omit requests and counts transferred bytes differently from a direct cURL body. The live smoke only measured top-level navigations and worker timings, and the browser resource sample is a post-run measurement.

## P0.6 limits

- Proxy availability is demonstrated with local Squid and an in-process Python pool. Production workers accept one explicit proxy. SOCKS, commercial gateways, shared health state and public IP rotation are outside this milestone.
- The Chromium W3C proxy capability sent no authentication credentials in the tested setup. It uses a Docker-only, destination-restricted proxy for the working browser demo.
- Requests and HTTPX phase timers cannot preempt every blocking DNS call, trickled stream or already-running library operation. The job budget gates retries and caps supported timeouts. Browser cleanup and database reporting can finish after that HTTP budget.
- Empty-run detection uses historical presence by source. Null and duplicate thresholds are heuristics that need same-scope historical tuning. Browser resource requests and origin traffic inside CONNECT are not counted in worker HTTP metrics. Snapshot diff output describes observed historical changes.
- The general circuit breaker and distributed pacing were deferred. No external site was contacted for P0.6 verification.

## P1.1 limits

- Broker integration used Vinci and Immoland over local HTTP fixtures. Century 21, Tecnocasa and RE/MAX use the same queue execution entry points and retain their existing adapter regression coverage. Their live queue execution was outside this verification.
- Job registration occurs on valid delivery, so unpublished or waiting commands have no MySQL job row. The existing run table keeps completed outcomes and associates them through its metrics JSON. A killed process can leave committed listings and no terminal run row.
- The job ID detects conflicts and links executions. Equivalent jobs and broker redeliveries may execute again. Listing and snapshot idempotency comes from the existing transaction, unique key and content hash.
- Terminal validation and unexpected failures use reject or NACK without requeue. With the current topology RabbitMQ discards those messages after settlement. Connection loss before settlement can redeliver. An outage can prevent the worker from recording a database row, leaving a structured failure log.
- The blocking clients share an I/O thread with execution. Overlong callbacks can miss heartbeats. PHP polls for normal interrupts between deliveries, and Python closes on KeyboardInterrupt. Reconnection, delayed retries, dead-letter queues, cron and advanced shutdown remain P1.2 work.
- RabbitMQ and MySQL each have one local node. The broker listeners and persistence were tested on ARM64 with a retained local volume. The restart test covers normal shutdown and startup. The management interface is loopback-only, and local credentials and plaintext AMQP are for the development deployment.


## P1.2 limits

- Verification used disposable RabbitMQ, MySQL and fictional HTTP sources with live scheduling disabled. Verification issued requests only to local fixture origins. Cron evaluates the current UTC minute, so downtime does not catch up missed slots.
- MySQL session ownership protects cooperating workers using one database instance. A hung session can delay recovery. Network operations from an old process may briefly outlive detected lock loss. The old session cannot continue persisting once it disconnects. There is no lease expiry, heartbeat-based database takeover or fencing at the external origins.
- Listing writes commit one at a time. Recovery can reuse a durable run outcome or perform another bounded attempt when the process died before recording the run. A Retry-After already stored with the attempt survives interruption. If the worker dies between receiving the response and recording the delay, recovery lacks that response evidence.
- RabbitMQ and MySQL can disagree during publication and settlement. Reconciliation can send duplicate copies. A retained classic-queue TTL can lose its best-effort DLX transfer, so reconciliation checks for overdue retries. Entire broker-volume loss or administrative removal can strand a confirmed main-queue job. A full append-only outbox, HA and a queue retention policy are outside the milestone.
- Malformed messages without a parseable identifier are visible in the broker quarantine queue as a fingerprint and diagnostic. The failed-jobs CLI covers database-backed jobs. Operator attestation is required for manual replay because the CLI cannot generically prove that an external defect was fixed.
- A child that overruns the drain deadline can be forcibly terminated. Its AMQP delivery remains recoverable. A remote browser session may then depend on Selenium's own session timeout. Worker reconnect uses a finite budget, after which a supervisor or operator can restart the service.
- P1.5 owns the operational dashboard. The P1.2 CLI exposes lifecycle, failure and attempt details.

## P1.4 limits

- Mubawab's wildcard robots rules disallow the exact colon-bearing entry path, and its usage terms restrict automated extraction. A later operator-directed manual sample verified individual sales, the page-two link and the Les Berges Du Lac 2 display label. The remaining location labels are unknown. The live adapter omits cards without explicit sale wording and accepts only the verified detail location. A scheduled run can return fewer than ten records.
- Playwright installs Chromium Headless Shell in the existing Python image. A headed debug session needs the full Chromium binary and a display. Local Squid tests establish routing and authentication. They do not establish public IP diversity or production proxy behavior.
