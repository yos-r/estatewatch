# P0.6 fictional reliability playground

The HTTP playground is served by `apps/playground/router.php` at `http://playground:8000` or host loopback port 8095. It contains fictional data. An optional local TLS origin at `https://tls-origin:8443` echoes a response connection ID and whether it received a proxy authorization header. Its name appears in the TLS certificate SAN and the generated CA is installed explicitly in the test clients.

| Route | Evidence and mapping |
| --- | --- |
| `/health` | Exact plain body `ok`. Squid health checks perform real authenticated forwarding. |
| `/reliability/{transient,rate,reset}?case=KEY` | Isolate a run by alphanumeric/hyphen key. Reset before replay. Transient returns 500 twice and then HTML 200. Rate returns 429 with one second of Retry-After, then 200. Counters are locked, container-local files. |
| `/reliability/{ok,403,404,503,504,slow,redirect,payload}` | Deterministic HTML success, denial, absence, server failure, delayed response, redirect or bandwidth fixture. |
| `/reliability/{invalid-json,html-instead,empty-json,missing-fields}` | Malformed JSON, wrong media type, valid empty search envelope or incomplete fictional record. |
| `/reliability/collection/KEY/CASE` | KEY is 12 digits starting with 8. The Immoland adapter reads `.im-results article.immoland-property-card`, `.card-title a[href]` and `.im-property-actions[data-property-id]`. Cases include transient, base, duplicate, changed, redesign, empty, partial, missing and no-price. The namespace represents an independent collection state. There is no next page. |
| `/bien/details/KEY1-fictional` and `/bien/details/KEY2-fictional` | Route and action IDs agree. Title is under `.im-detail-heading h1`, transaction/category in `.im-kicker`, amount in `.im-detail-price`. Unset optional fields remain null. Price is 300000.000 TND at baseline, then 280000.000 TND in the changed and partial cases. |
| `/reliability/browser` and `/reliability/pixel` | HTML marker `#browser-proxy` and one browser-generated resource. Verified in separate Squid access events. |

A unique namespace keeps local MySQL fixtures isolated. Integration tests delete their fictional rows, snapshots and run records. Playground temp files disappear when its container is replaced. The production source entry points, field mapping and access notes remain in the individual source files.
