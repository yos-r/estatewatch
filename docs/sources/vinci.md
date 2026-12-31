# VINCI Real Estate

| Item | Finding |
| --- | --- |
| Investigation date | 2026-12-29 |
| Entry point | [Public property index](https://vincigroup.io/proprietes) |
| Scope | Bounded sale and rental results from the unfiltered Tunisian index |
| Rendering | HTTP 200 returned pre-rendered cards and embedded TanStack Router loader records. Interactive navigation uses JavaScript. |
| Strategy | `static_html` using Guzzle and DomCrawler. Read the embedded literals without running scripts. |
| Index selectors and paths | `article` cards contained `h3` titles and images. There were no property-detail anchors in the inspected index HTML. `script.$tsr` (CSS-escaped as `script.\$tsr`) holds the serialized router matches. The index loader contains `result.items` and `result.total`. The adapter ignores the separate map-pin array. |
| Detail route | The public frontend route asset links to `/proprietes/$slug`. The worker constructs that path from the validated index slug. Detail HTML includes an `h1`, a `RealEstateListing` JSON-LD object and a router loader containing `property`. |
| Pagination | A direct request with `?page=2` returned a different set of 12 loader items than the unparameterized entry point. Both local inspection responses reported 381 total. |
| Ordering | Creation timestamps descended across the 24 observed loader items. Publication dates and ongoing sort guarantees remain unverified. |
| Identity | The numeric loader `id` matched between index and detail and is stored as a string. `reference` is retained separately. The slug supplies the navigation URL and may change. |
| Access conditions | [robots.txt](https://vincigroup.io/robots.txt) allowed the collection paths for the wildcard agent and disallowed `/admin`. Public HTML returned without authentication. No collection restriction was located in the inspected pages and footer. The smoke is scoped to public index and detail pages. |

On 2026-12-31 the robots file again returned HTTP 200 and the same wildcard rules. The optional `live-abc` job pool forwards authenticated HTTPS CONNECT to `vincigroup.io:443` with the existing adapter scope and pacing.
| Implementation | Verified in two bounded live runs. See [progress](../../PROGRESS.md) for counts. |

## Source to canonical mapping

| Observed field | Canonical handling |
| --- | --- |
| `id`, `reference`, `slug` | Source ID, reference and property URL |
| `title`, `description` | Copy with whitespace normalization and common contact patterns filtered from descriptions |
| `usage`, `property_type` | Explicit French and Arabic dictionary mappings |
| `price_final` | Advertised numeric price as exact TND string. A zero or unparseable value generates a warning. Differing discount values are retained in raw attributes pending verification of their meaning. |
| `city`, `address`, `zip_code`, coordinates | Preserve the combined location and use the right-hand locality segment when available. Leave administrative levels null. |
| `surface`, `superficie_terrain` | Generic surface remains raw since the field does not distinguish total, living or built area. Use explicit land area unless a recognized conflicting description value appears. |
| Title typology, `rooms`, `bathrooms` | Normalize S+N. The card asset labels `rooms` as bedrooms. On a typology conflict keep the raw value and leave bedrooms null. Total rooms remain null. |
| `salon`, `suite`, `floor_number`, `parking_spots`, `is_furnished` | Corresponding explicit fields when present and valid |
| `amenities`, `images` | Known dictionary labels and URLs. Relative image paths use `https://api.vincigroup.io/` as observed in detail markup. No image downloads. |
| `created_at`, `updated_at`, `agency_id` | Source timestamp strings do not include an offset and creation has no verified publication semantics. Preserve timestamps in raw attributes. Advertiser is the public agency brand. Branch remains unknown. |

## Failure modes

A changed loader marker, unsupported literal syntax or missing ID raises a parsing failure. The parser handles the observed subset of TanStack serialization. Reference reuse without an inline value would require a verified parser update. A detail ID mismatch rejects that candidate. Unexpected empty results produce a failure and leave inventory state alone. Explicit denial stops collection. Rate limiting can stop the run after the bounded retry policy is exhausted.

The current strategy uses public HTML only. An underlying API contract and a reliable detail refresh indicator have yet to be verified.
