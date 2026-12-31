# Century 21 Tunisia

Investigated on 2026-12-29. The scope is the [supplied public search](https://century21.tn/search-results/), its path-based next page and property pages on the same origin.

## Access and result

The [robots file](https://century21.tn/robots.txt) returned HTTP 200, `text/plain`. The wildcard rules disallow query-filtered search, sorting, account and backend paths. The unfiltered entry, published path-based next page and queried property paths were outside the applicable disallows. The [site terms](https://century21.tn/conditions-generales-dutilisation/) limit display and downloads to consultation, require consent for reuse of site content and prohibit commercial use. Live ingestion was initially disabled. The project operator confirmed approval before enabling bounded collection on 2026-12-29. A fresh robots check returned HTTP 200 and confirmed the same search restrictions. Collection uses only the unfiltered entry and published in-scope links. See the [demo](../../DEMO.md#p03-century-21-live-verification) for measured results.

On 2026-12-31 the wildcard rules still disallowed query-based results, sorting and account routes. The optional `live-abc` job pool forwards authenticated HTTPS CONNECT to `century21.tn:443` within the previously reviewed collection scope.

| Consultation GET | Status | Body |
| --- | ---: | --- |
| `/search-results/` | 200 | `text/html; charset=UTF-8`, 497,618 bytes, 9 cards |
| Published `/search-results/page/2/` | 200 | Same content type, 497,591 bytes, 9 different IDs |
| One rental detail | 200 | Same content type, 639,567 bytes |
| One sale detail with a price inquiry action | 200 | Same content type, 659,984 bytes |

The pages identify WordPress and Houzez through body classes, and Yoast through the schema graph. The HTML already contains cards, detail facts and schema scripts. Direct GET plus DOMXPath is sufficient. JavaScript powers UI interactions such as the gallery, comparison buttons and inquiry dialog.

## Verified extraction evidence

| Field | Observed selector or path | Interpretation |
| --- | --- | --- |
| Listing cards | `.listing-view .c21-card-wrap`, with `data-hz-id` and `data-c21-seen-id` | Matching numeric IDs within each sampled card. Detail body class `postid-<id>` matched and is used for corroboration |
| Detail URL and title | `.c21-card__title a[href]`, under `/property/<slug>/`; detail `.c21p-header h1` | Keep the discovered absolute URL with fragment removed. Detail `link[rel=canonical]` corroborates it. Slug wording can be stale |
| Pagination | `.pagination-wrap a[aria-label="Next"][href]` | Follow the published path. Page 2 had zero ID overlap with page 1 |
| Reference | `.c21-card__ref`, detail `.c21p-header .item-ref` | Visible reference differs from the numeric page ID |
| Transaction and category | `.c21-card__badge`, category variant `.c21-card__badge--light`; detail `.c21p-facts` label `Type` | Observed sale, rental, apartment, villa, villa floor and mixed land labels. Shared terms plus scoped aliases for compound labels |
| Price | `.c21-card__price .price`, `.c21p-header .property-price-wrap .price` and `.price-postfix`; property JSON-LD `offers.price` / `priceCurrency` | Grouped TND, tax qualifiers and per-m² suffixes. A `.c21-card__ask` and detail `[data-c21-ask-price]` action can coexist with a visible amount. The observed sale had a visible price on both pages and no JSON-LD offer. The inquiry action alone does not override a visible amount |
| Room counts | `.c21-card__facts li`; `.c21p-facts > li`; `#property-detail-wrap .list-lined-item` | Card labels `pcs.`, `ch.`, `sdb.` explicitly distinguish counts. Detail labels `Chambres`, `Salles de bain`, `Pièces` corroborate them. Schema fields `numberOfBedrooms`, `numberOfBathroomsTotal` may supply or corroborate counts |
| Surfaces | Same fact containers, including explicit `Surface bâtie`; JSON-LD `floorSize` | Only explicitly qualified detail values map to canonical area fields. Generic `Surface` / `Superficie`, card area and schema floor size are preserved as evidence |
| Location | `.c21-card__place`, `.c21p-header .item-address`; JSON-LD `address.addressLocality`, `addressRegion`, `postalCode` | Structured region/locality carry separate keys. Visible full label remains raw |
| Agency | `.c21-card__agency`, `.c21p-agent__name`; JSON-LD `offers.seller.name` | Agency name only; agent contacts are excluded |
| Description and amenities | `#property-description-wrap .c21p-desc__body` | No dedicated amenity list was confirmed in the two details. Exact standalone shared amenity labels can be recognized from description list items. Free-text inference is out of scope |
| Media | `.c21p-gallery img[src]`; JSON-LD `image`; Open Graph `og:image` | Scoped primary property URLs, with JSON-LD gallery preferred and visible gallery / Open Graph as fallbacks |
| Publication | Property JSON-LD `datePosted`, `dateModified`; index `data-c21-pub` | Sampled property timestamps carried an explicit UTC offset. Use the property's explicit dates. SEO graph dates describe a page, and the index timestamp is unused |

Detail pages contain a Yoast `@graph` with a `WebPage` / `RealEstateListing` node plus a separate typed property object such as `House` or `LandParcel`. The property node is tied to the detail URL. The rental node agreed with visible price and bedroom/bathroom counts, and supplied a monthly price unit. Open Graph describes the page and can supply a cover URL. UI configuration scripts were present and are outside the extraction paths.

Expected failure modes include a missing result envelope, a changed card shape, mismatched IDs, invalid JSON-LD and pagination leaving the unfiltered search. The fixture suite tests those boundaries without hitting the source.
