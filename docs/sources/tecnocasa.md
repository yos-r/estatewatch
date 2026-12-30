# Tecnocasa Tunisia

Investigated 2026-12-30. The collection scope for this project is the properties for sale shown by the supplied Grand Tunis search. The adapter follows only the numbered result sequence for that search and the detail URLs discovered on those pages. Browser acquisition uses PHP Remote WebDriver. The defaults are two index pages, 20 unique listings, one session, and at least 1,500 ms between navigation starts. [Public search](https://www.tecnocasa.tn/vendre/immeubles/nord-est-ne/grand-tunis.html)

## Access and rendering evidence

- An independent cURL GET returned HTTP 200, `text/html; charset=UTF-8`, 134,929 body bytes, and no redirect for the entry point. The initial HTML contained 15 `estate-card` component templates, Vue-style `:estate` attributes with identifiers and detail routes, and pagination slots. The sampled terrain detail also returned HTTP 200 and server-provided title, description, feature and cost slots. No property JSON-LD was observed in the samples. Detail pages included Open Graph metadata and a canonical link.
- Chromium reported HTTP 200 and zero redirects for the sampled entry page. One early capture after `document.readyState === 'complete'` was 28,394 bytes with no listing heading or cards. Later rendered snapshots contained 15 clickable cards each on pages 1 and 2, with disjoint detail IDs. An early terrain detail probe timed out after six seconds, and the explicit heading probe later succeeded with a 12-second budget. The site is hybrid. The server supplies template data and the frontend mounts the browser-visible results and detail layout.
- The index loaded `/js/pages/estates/index.js` and details loaded `/js/pages/estates/show.js`. A bounded Chrome network capture observed same-origin XHRs to `/lang`, `/api/provinces/active`, `/api/cities/active`, `/api/estates/search-map-list` and `/api/estates/search` during the sampled navigations. It also observed map data, fonts and third-party analytics. The API response field paths were outside the browser extraction investigation. No API requests are replayed by the worker.
- The fetched robots response disallowed `/flush_all` for `User-agent: *`. The Grand Tunis routes did not appear in that directive. The visible footer linked the privacy and cookie notices. The privacy text mentions general conditions, but the inspected footer did not disclose a separate terms URL or blanket permission for automated collection. Recheck applicable conditions before future runs. [Robots file](https://www.tecnocasa.tn/robots.txt) · [Privacy notice](https://www.tecnocasa.tn/privacy/donnees-personnelles.html) · [Cookie notice](https://www.tecnocasa.tn/privacy/cookies.html)
- Public navigation required no login. No visible consent control blocked the sampled results or details. The browser observed `XSRF-TOKEN` and an HttpOnly `portale_tecnocasa_session`, both host-scoped with path `/`, SameSite Lax and roughly two-hour expiry. A detail visit exposed a secure `recent_estate` cookie. The worker uses the browser's normal cookie jar for the duration of the run. Each new session starts with its own profile.

## Verified rendered structure

| Evidence | Selector or path |
| --- | --- |
| Result envelope and scope heading | `.result-list`, `.result-list h1.estates-list-title`. The heading includes `en Vente` and `Grand Tunis`. |
| Cards and title link | `.result-list .estates-list > .estate-card`, `.estate-card-title` within a direct card child `a[href]`. A separate sibling anchor wraps the image. |
| Card price and location | `.estate-card-current-price`, `.estate-card-subtitle` |
| Card rooms and area | `.estate-card-rooms`, `.estate-card-surface`. Several cards omitted rooms. The sampled cards did not establish a bathroom value. |
| Card image | `.estate-carousel-image img[data-src]`. The adapter collects detail gallery URLs. |
| Search sequence | `.result-list ul.pagination a.active` and its immediate next numbered link in the following `li`. The link to page 2 ends in `.html/pag-2`. Arrow shortcuts also existed. No load-more button was observed in this result list. |
| Listing identity and property type | `/vendre/{category}/grand-tunis/{locality}/{numeric_id}.html`. The category slug and ID came from the rendered detail link. IDs agreed with the component template IDs in the samples. |
| Detail readiness | A visible `.estate-detail h1.estate-title` with text and a mounted `.estate-detail .estate-content`. Desktop and mobile title elements can coexist. |
| Detail fields | `.estate-detail h2.estate-subtitle`, `.estate-description-container`, `.card-sticky .estate-price .current-price`, `.card-sticky .estate-card-discount`, `.card-sticky .estate-card-rooms`, `.card-sticky .estate-card-surface`. The first summary block in the observed desktop layout excludes similar-property cards. |
| Reference and features | `.estate-detail .estate-features > .row` containing `.estate-features-title` and `.estate-features-value`. Sample rows included `REF.:`, floor, elevator, heating, availability, category and construction year. |
| Gallery and agency | `.estate-detail .estate-images img[data-src]`, and direct text of `.estate-detail .business-name`. Nested affiliate address and contact elements are omitted. |

The adapter waits for a visible card link in the scoped results and the expected active page number when pagination exists. It reads the next numbered link via CSS and relative XPath and navigates to that URL through WebDriver. An exact URL check, active page check, ID deduplication and the two-page budget bound the sequence. A repeated batch ends discovery. After discovery, the same browser tab visits only the selected detail URLs to obtain the public reference, description, current and prior price, features, gallery and agency.

## Field decisions and failure modes

- Keep the source-scoped URL ID separate from the displayed reference. The three sampled details had matching values. A differing reference produces a warning. A conflicting canonical URL or a detail outside the exact sale/region route is rejected.
- Use the shared property dictionary for the URL category and retain unmapped slugs as raw attributes. Keep the visible locality and raw location text. Unknown geographic components, precise coordinates, usage, subtype, bedroom and bathroom counts, publication dates and negotiability remain null.
- A clear full price in DT becomes a three-place TND decimal string. An explicit on-request label sets the flag. Conflicting prices, unsupported unit prices and ambiguous amounts retain source labels and a warning. The gallery uses lazy image URL attributes. Images are referenced by URL.
- A generic area stays in `raw_attributes`. Narrow French labels such as `superficie habitable de 103 m²` qualify an area. Room and floor values come from explicit facts, and the few mapped amenities come from labelled feature rows. A construction year on land is retained as raw evidence. Site availability labels do not support inventory reconciliation.
- A timeout can mean the application has not mounted, the layout changed, or the client-side dependencies failed. An unexpected active page, missing scoped card, or canonical mismatch fails collection and releases the session. Observed HTTP 401, 403, 429 or 451 and recognized denial titles stop collection. Empty-result and alternate layouts remain unverified.

The explicit two-listing live run inserted two records and its replay reported two unchanged. A separate browser discovery run followed page 2 and returned 16 unique candidates across two index visits without collecting their details. Synthetic fixtures reproduce the observed classes and link patterns with fictional values. [Verification](../../DEMO.md#p05-tecnocasa-and-selenium)
