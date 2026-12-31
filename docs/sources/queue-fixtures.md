# P1.1 queue fixture sources

The queue uses the existing verified source registry and each adapter's documented public scope. P1.1 had no external source requests. The disposable fixture project uses the original sanitized parser inputs and real HTTP requests through Guzzle and Requests.

| Source | Local entry and details | Identity and mapping | Pagination |
| --- | --- | --- | --- |
| Vinci | GET /proprietes, then /proprietes/appartement-exemple and /proprietes/appartement-lent | Embedded script.$tsr loader paths result.items and property. The second fictional listing uses ID 900002 and a seven-second detail response. The existing mapper and schema handle both fixture details. | The fixture replaces the repeated item with a second ID and reports both on the first page. The lab exercises one page. |
| Immoland | GET /recherche with the original nine blank parameters, then /bien/details/900101-fixture | The existing cards, linked detail and JSON-LD use fictional ID 900101. The existing mapper and schema handle price, areas and listing metadata. | The first page carries the source's next link. The lab publishes a one-page limit. |

Only the fixture Compose overlay sets fixture mode. It selects two fixed Docker DNS aliases and rejects other sources, so the tests cannot submit an arbitrary external endpoint. It uses an isolated MySQL database and broker volume. The production registry retains its prior scope and verification. [Vinci evidence](vinci.md) · [Immoland evidence](immoland.md) · [Century 21](century21.md) · [Tecnocasa](tecnocasa.md) · [RE/MAX](remax.md) · [Mubawab](mubawab.md)


## P1.2 scheduling and recovery lab

The fixture project enables an every-minute UTC schedule for Vinci and retains the one-page, one-listing scheduled bound. The runner changes a local mode file in the disposable fixture container to return HTTP 503, HTTP 429 with Retry-After, changed HTML or HTTP 403. Faults operate only on the existing index routes. PHP and Python reuse the existing parsers and fixture mappings. The delayed Vinci detail remains available to test overlap, an interrupted scrape and grace-period shutdown. There are no public source requests. [Autonomous execution reproductions](../../DEMO.md#p12-autonomous-execution-fixture-lab)

## P1.5 queued proxy pool lab

Authenticated Squid on A, B and C allows HTTP forwarding on port 8000 to the three existing queue fixture aliases for Vinci, Immoland and Mubawab. Squid's existing default denial and HTTPS fixture restrictions apply to other destinations. This lab reuses the entry, parser and pagination bounds above. Its pool uses the same Docker network for each route and public egress is outside the experiment. [Proxy pool reproduction](../../DEMO.md#publish-a-job-with-a-proxy-pool)

### Live pool routing verification

Migration 007 seeds `live-abc` in A → B → C order. The six configured domains are recorded in `shared/source-configs/live-proxy-sources.json`. Squid allows authenticated CONNECT to those domains on port 443. Its Docker-only WebDriver port permits live CONNECT to Tecnocasa and HTTP traffic to the local browser fixture. Mubawab was added after the operator confirmed permission for collection. [Mubawab access and scope](mubawab.md#access-and-scope)

`make test-php test-python` passed 39 PHP tests with 230 assertions and 144 Python tests. `npm run build --prefix apps/dashboard/web` passed. The deployed workers fetched `robots.txt` via Squid with verified TLS and HTTP 200 for each of the five live destinations. Both listener ports returned HTTP 403 for an unlisted host. Playwright verified the five source options in the running dashboard. No live listing jobs were published in this routing check.

`ESTATEWATCH_QUEUE_TEST_PORT=15740 python3 infrastructure/dashboard/test_job_proxies.py` passed. Selenium loaded the local browser fixture through proxy A on port 3129. The two workers rotated across A, B, and C, used one backup when A stopped, and stopped on a fixture HTTP 403 after one attempt.
