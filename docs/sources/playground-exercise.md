# Dynamic listings exercise

The fictional Compose page at `http://playground:8000/dynamic-listings/exercise` returned HTTP 200 without authentication. The response contains an empty result section and inline JavaScript. The browser mounts the cards after a 450 ms delay. The click handler uses the same delay to append each subsequent batch without making a separate data request.

| Rendered selector | Meaning |
| --- | --- |
| `#property-results[aria-busy="false"]` | The current batch has finished rendering. |
| `#property-results article[data-reference]` | Each card's `data-reference` supplies its playground-scoped ID. |
| `h2` within each card | Listing title. |
| `.asking-price` within each card | Displayed DT price, converted to a three-place decimal string. Unparseable prices yield null. |
| `#property-results + button[type="button"]` | Load-more control. The page disables it during each render. |

The first two cards carry `ex-01` and `ex-02`. The first click appends `ex-02`, `ex-03`, and `ex-04`. The second click appends `ex-04` again. The script keys records by ID, keeps the first occurrence, and stops on that duplicate-only batch. The script allows up to three clicks. Its three-field output is a display projection for the exercise.

## Stale-element debugging page

The fictional `/dynamic-listings/` page returned HTTP 200 without authentication. The browser mounts cards under `#listings article[data-id]` and enables the `#replace` button. The button replaces the first card with a clone, which preserves its `data-id`, heading, and displayed price. WebDriver invalidates its reference to the detached card. The debugging script waits for that invalidation before locating the visible replacement.
