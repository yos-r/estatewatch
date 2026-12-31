# RE/MAX Tunisia

**Investigation date** 2026-12-29

**Status** Verified through bounded live collection and replay on 2026-12-29.

[Supplied listing entry point](https://www.remax.com.tn/listings?Country=Tunisie&CountryId=1048&ListingClass=-1&TransactionTypeUID=261)

## Scope and access

- **Verified** The document was accessible to a plain, unauthenticated curl GET with the four supplied query parameters intact. The inspection made one request to that URL.
- **Verified** The public robots file returned HTTP 200 and `text/plain`. Its generic crawler group allows `/` and disallows several paths including `/api/`. No rule in that group disallows the supplied listing URL. Any candidate request needs a separate scope and access review. [robots.txt](https://www.remax.com.tn/robots.txt)
- **Verified** The observed request path is on the same public host and outside the generic robots exclusions. A clean bounded request succeeded without authentication or a session bootstrap. The public site advertises privacy and legal links. No published API contract or express authorization for broader automated use was established. The sample was restricted to the public UI filter and project limits.
- **Scope** Retain the supplied query as the collection boundary. Filter and sorting changes in the browser walkthrough are diagnostic and do not change that boundary.
- On 2026-12-31 the wildcard robots rules still disallowed `/api/`. The optional `live-abc` job pool forwards authenticated HTTPS CONNECT to `www.remax.com.tn:443`. The worker keeps the reviewed request path and its single-attempt POST policy.

## Initial document

| Observation | Result | Status |
| --- | --- | --- |
| Request | GET over HTTPS to `www.remax.com.tn` on default port 443. No request body, cookie jar, or authorization header supplied. | Verified |
| Status and redirects | HTTP/2 200. No HTTP redirect status or `Location` header. curl redirect following was disabled. | Verified |
| Content type and encoding | `text/html; charset=utf-8`, `Content-Encoding: gzip`, `Vary: Accept-Encoding`. No `Content-Length` observed on this response. | Verified |
| Cache and session headers | `Cache-Control: no-cache`. No `ETag`, `Last-Modified`, or `Set-Cookie` observed on this response. | Verified for this response |
| Body and size | HTML with an empty `<div id="root"></div>`, 849 compressed body bytes and 2,602 decoded body bytes. Time to first byte 0.391 s, total 0.391 s in one probe. | Verified |
| Listing content | No listing records, visible text, inline scripts, embedded JSON state, or JSON-LD in the document. | Verified |
| Script resources | 20 same-origin external scripts referenced under `/static/js/`, including a runtime, vendor bundles, and main bundles. Two other script tags reference external jQuery and Swiper assets. | Verified as HTML references |
| Rendering | The shell mounts a client-rendered application, whose browser traffic includes a JSON listing POST. | Verified from document and operator capture |
| Listing session | The first document load did not require a supplied cookie. The clean cURL POST succeeded with no prior document or cookie jar. Other application actions may have separate session requirements. | Verified for listing retrieval |

## Query parameters

| Parameter | Supplied value | Interpretation |
| --- | --- | --- |
| `Country` | `Tunisie` | Verified document literal. No separate text country filter in the captured search body. Inferred display label. |
| `CountryId` | `1048` | Verified document literal and matching `content/MacroRegionId eq 1048` clause. Captured records identify their country as `TN`. |
| `ListingClass` | `-1` | Verified document literal. No class predicate in this search body and the operator's sample had class 2. The full UI meaning of `-1` remains unknown. |
| `TransactionTypeUID` | `261` | Verified document literal, matching JSON filter and response field. The sampled listing had French `vente` and English `for-sale` links. All four collected records mapped to sale using their French route. |

## Request inventory

| Purpose | Method | Path or URL | Response format | Required parameters | Pagination | Relevant response fields | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Published crawler policy | GET | `/robots.txt` | Plain text | None | Not applicable | Generic crawler rules | Verified HTTP 200 |
| Initial listing document | GET | `/listings` with supplied query | HTML, gzip | All four supplied. Individual necessity unknown. | No pagination markup in the response | Empty root and script references | Verified HTTP 200 |
| Referenced frontend bundles | Unknown until observed in Network | `/static/js/` bundle references | Unknown response MIME | Unknown | Not applicable to the references | Unknown until runtime traffic is inspected | References verified, requests unverified |
| Listing load and subsequent pages | POST | `/search/listing-search/docs/search` | `application/json; charset=utf-8`, gzip | No query string. JSON body with the observed filter, search options, `skip`, and `top`. Individual necessity of the unchanged search options is untested. | Browser sent `skip=0, top=24`. HTTPX verified offsets 0 and 2 with `top=2`. | `@odata.count`, `value[].content`, `@search.facets`, `@search.coverage` | Verified in Chrome, cURL, and HTTPX |
| Listing detail route | Not requested by collector | Same-origin relative `ShortLinks[].ShortLink` in French | Unknown detail document format | Not applicable to URL extraction | Not applicable | Observed path contains the category, transaction and published listing reference | Route verified in response. Detail traffic uninspected. |

## POST reproduction

The Chrome capture shows a JSON POST carrying `count`, `skip`, `top`, `searchMode`, `queryType`, `scoringProfile`, `search`, `searchFields`, `filter`, `orderby`, `minimumCoverage`, and `facets`. The filter combines tenant 6, macro-region 1048, transaction 261, `IsViewable eq true`, `OnHoldListing eq false`, and `IsRegionalOffice eq false`. The three visibility clauses appear twice in the capture and are preserved. The order is `content/LastUpdatedOnWeb desc`. The sample contains no cursor or next URL. Count 607 was observed at inspection time.

The cURL reproduction kept the JSON options and reduced `top` to 2. It used a generic User-Agent, `Accept: application/json`, `Content-Type: application/json`, and compression negotiation. It did not require Origin, Referer, browser client hints, browser language headers, cookies, authorization, or redirects. JSON Content-Type describes the submitted body. Independent necessity of Accept, the descriptive User-Agent, and each search option was not tested. The response was HTTP/2 200, 6,293 compressed body bytes, 25,945 decoded bytes, and 0.271 s total with two records. The links inside OData and storage metadata are ancillary response data. The collector stays on the published same-origin route.

## Response mapping

Representative values below are minimized. Listing identifiers and location examples are fictional.

| Source field path | Observed type | Example | Canonical field | Rule | Nullable or ambiguity |
| --- | --- | --- | --- | --- | --- |
| `@odata.count`, `value[].content` | integer, array of nested objects | `607`, `[{content: …}]` | Pagination and raw hits | Use count as a bound and advance the request offset by requested page size. | Required. Count can drift. |
| `content.ListingKey` | UUID string | `10000000-0000-4000-8000-000000000001` | `source.external_id` | Normalize UUID case, then use the existing source-scoped identity. | Required. Persistence and replay verified. Global permanence is unknown. |
| `content.ListingReference`, `content.MLSID` | string | `""`, `90000001-1` | `source.reference` | Use a nonblank listing reference with MLSID as display fallback. | Nullable. The integer `ListingId` is unsuitable as a verified source-wide identity. |
| `content.ShortLinks[].{LanguageCode,ShortLink}` | array of objects with strings | `fr-TN`, `fr-tn/biens/appartement/vente/exemple/90000001-1` | `source.url`, `property_type`, `transaction_type` | Resolve the French link on the source origin. Normalize category and transaction labels from the observed public route through shared dictionaries. | French URL required. Unknown slug mappings remain null and generate a warning. |
| `content.ListingDescriptions[].{LanguageCode,DescriptionTypeUID,Description}` | array of objects with strings | `fr-TN`, `1113`, fictional title | `title`, `description` | French type `1113` supplies title, `629` description. Extract plain text and strip contact links and contact patterns. | Title required. Other language and description type mappings are unverified. |
| `content.{ListingPrice,ListingCurrency,HidePricePublic}` | JSON number, string, boolean | `792000`, `TND`, `false` | `pricing.amount`, `pricing.currency`, `pricing.price_on_request` | Exact Decimal and three-place JSON representation for explicitly public positive TND prices. | Amount nullable. Zero and hidden prices do not establish price on request. |
| `content.{Province,City,ListingCountryCode}` | strings | `Ariana`, `Quartier Exemple`, `TN` | `location.governorate`, `location.locality`, `location.country_code` | Normalize labels through shared terms, keep unknown display labels. | Region labels nullable. Street address and coordinates are excluded, including when indexed metadata contains them. |
| `content.{TotalArea,LivingArea,BuiltArea,LotSize,LotSize2}` | numbers or null | `198`, `null`, `172` | Raw attributes | Preserve observed numbers as strings. | Canonical dimensions remain null because units are unverified. |
| `content.{TotalNumOfRooms,NumberOfBedrooms,NumberOfBathrooms,NumberOfFloors,ParkingSpaces}` | integers or null | `4`, `4`, `3`, `1`, `null` | `composition` | Separate room and bedroom counts. Accept positive integers and leave zero or incompatible values unknown with a warning. | Nullable. Zero sentinel semantics are unknown. |
| `content.YearBuilt`, `content.ListingFeatures[].FeatureName` | string, nested strings | `"2026"`, `PropertyFeatures_Balcony` | `characteristics`, `amenities`, `usage_type` | Map the supported observed labels via the shared terms, deduplicate amenities, and parse a plausible four-digit year. | Nullable. Unmapped features do not imply absence. |
| `content.LastUpdatedOnWeb`, `content.FirstUpdatedToWeb`, `content.OrigListingDate`, `content.ListingStatusUID` | integers | Unix-second-scale timestamps, `160` | `lifecycle.source_updated_at` | Convert the explicitly named web update time to UTC. | Publication rules and status codes unverified. Publication and status remain unknown. |
| `content.ListingImages[].{FileName,Order}`, advertiser identifiers | strings, integers | filename and string sort order | No canonical values | Full image URLs and public agency names were not established. | Media and advertiser stay at canonical defaults. |

## Pagination and extraction strategy

Use one synchronous HTTPX client and the original scope and ordering. With two pages and four listings, requests carry `(skip=0, top=2)` and `(skip=2, top=2)`. Both succeeded with disjoint listing UUIDs in the first live run. The collector checks count consistency, limits pages and records, and stops at empty, short, final, or repeated pages. Duplicates across pages are skipped. Offset boundaries can drift when listings are edited between requests. Browser controls for sorting and changing filters beyond this supplied search were not exercised.

The structured records hold enough information for the shared contract without follow-up detail calls. One collection request returned two records in the measured sample. The adapter never infers inactivity from absence. The endpoint is undocumented and may change its URL, filters, scope markers, locales, or response schema. See the [learning walkthrough](../learning/p0.4-network-extraction.md) and [reproduction](../../DEMO.md#p04-remax-live-verification).
