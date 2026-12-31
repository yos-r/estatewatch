# Immoland

Investigation on 2026-12-29 used direct HTTP GET requests against the supplied [public search](https://www.immoland.tn/recherche?vocation=&location_id=&reference=&chambres=&max_price=&min_price=&min_surface=&max_surface=&sdb=). Scope is this exact set of nine blank filters and its published next links. The filter names are visible in the search form. Their behavior with nonempty values was outside this investigation.

The [robots file](https://www.immoland.tn/robots.txt) returned HTTP 200, `text/plain; charset=UTF-8`, with `Allow: /` and disallows for `/application/` and `/vendor/` under `User-agent: *`. No terms link was visible in the inspected navigation/footer, and a site-restricted terms search returned no results. The footer reserved copyright and offered cookie settings. The sampled GET pages required no login or challenge. Requests are sequential, separated by at least one second by default. Scope excludes forms, favorite/compare endpoints, image downloads and blocked routes. The worker stops on 401, 403, 429 or 451 and declines redirects.

On 2026-12-31 the robots file again returned HTTP 200 with the same disallows. The optional `live-abc` job pool forwards authenticated HTTPS CONNECT to `www.immoland.tn:443`. The search parameters and request bounds are unchanged.

| Probe | Result |
| --- | --- |
| Supplied search | HTTP 200, `text/html; charset=UTF-8`, 99,724 bytes, 12 cards |
| Published next link | HTTP 200, same media type, 99,766 bytes, 12 distinct card IDs, zero overlap |
| Rental detail, ID 143261 | HTTP 200, same media type, 69,114 bytes |
| Sale detail, ID 141977 | HTTP 200, same media type, 73,059 bytes |

Direct static HTML with embedded JSON-LD is sufficient. The index only provided agency-level JSON-LD. Do not assume index ordering is chronological. Page 1 displays `nav.im-pagination [aria-current="page"]`. `nav.im-pagination a[rel~="next"][href]` published an ordinary link with all nine filters and `&page=2`; it also has `data-ci-pagination-page="2"`. Follow the published link and verify its filter scope instead of constructing pages.

| Field | Observed selector or response path | Mapping |
| --- | --- | --- |
| Cards | `.im-results article.immoland-property-card`, `.card-title a[href]` | Title and public detail URL, with `/bien/details/<numeric-id>-<slug>` |
| Identity | `.im-property-actions[data-property-id]` in the card and under `.im-detail-top` | Numeric source-scoped external ID, corroborated by route; URL fallback when no ID exists |
| Reference | `.im-card-reference`, `.im-detail-heading p` | Remove the visible `Réf.` prefix, keep separate from ID |
| Classification | `.property-badge`, `.im-detail-heading .im-kicker` | Shared terms for `Location`, `Vente`, `Appartement`. `Maison / Villa` is a broad source category, resolved only when the title starts with a matching category |
| Title and description | `.im-detail-heading h1`, `.property-description` | Visible listing text; strip contact details |
| Price | `.card-bottom strong`, `.im-detail-price`, `RealEstateListing.offers.price` and `.priceCurrency` | TND display values included `1 650 DT` and `890 000 DT`; typed JSON number can corroborate display |
| Geography | `.im-location-links a[href]` inside the card or heading | Public route prefixes `/gouvernorat/`, `/delegation/`, `/localite/` identify administrative levels; normalize known aliases |
| Counts and area | `.property-meta > span`, `.property-facts > div` with `strong` and `span` | Cards show `2 ch.` and `89 m²`. Detail labels include `Chambres`, `Surface`, `Étage`. Generic `Surface` is ambiguous: rental prose calls 89 m² habitable and 123 m² total, while the villa shows 490 m² alongside 260 m² of land |
| Structured attributes | `script[type="application/ld+json"]` with `@type: RealEstateListing`; `mainEntity.numberOfBedrooms`, `numberOfBathroomsTotal`, `floorSize.value/unitCode` | Bedrooms corroborate visible facts. Both sampled bathroom totals are zero despite bathroom prose, so zero remains unknown. `floorSize` mirrors the generic card area in both probes |
| Amenities | `.property-description li` and description line breaks | Recognize standalone positive dictionary labels such as `Chauffage central` and `Terrasse`. Free-form prose and qualified list items do not imply canonical amenities |
| Images | `.card-image img[src]`, `.im-detail-gallery a[data-fancybox="gallery"][href]`, JSON-LD `image` | Resolve absolute URLs and deduplicate, with gallery links preferred |
| Publication | JSON-LD `datePosted` | Observed local-looking timestamps with no UTC offset. Keep raw and warn. Update timestamp, sorting, rental period metadata and negotiability remain unverified |

Markup changes, a route/attribute ID mismatch, looping pagination, invalid responses and changed JSON-LD are expected failure modes. Fixtures reproduce only the relevant verified shapes with synthetic data. See [the demo](../../DEMO.md) for worker verification.

Implementation status is verified. The bounded collection traversed both index pages and wrote 14 records. A separate three-listing repeat produced three unchanged observations. Both run summaries and database verification are recorded in the linked demo.
