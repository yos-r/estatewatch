# Mubawab Tunisia

**Status** Verified through a bounded, operator-requested live sample. Cron schedules the live job daily at 19:00 Europe/Paris with caps of two result pages and ten unique listings. The local fixture remains the automated test path.

[Exact sale search](https://www.mubawab.tn/fr/cc/immobilier-a-vendre:tw:74639,76008,95367)

## Access and scope

The initial access investigation received HTTP 200 to HEAD and stopped at the site's wildcard restriction on colon-bearing paths and published terms restricting extraction. The operator later directed a bounded live run. Chromium received HTTP 200 without a challenge on the search and the sampled detail routes. The site's published rules remain in effect. [Robots rules](https://www.mubawab.tn/robots.txt) · [Usage terms](https://www.mubawab.tn/fr/privacy)

On 2026-12-31 the wildcard rules still disallowed colon-bearing paths, and section 5.1 of the terms still restricted software extraction. The operator subsequently confirmed permission to collect Mubawab data. The `live-abc` pool now forwards authenticated HTTPS CONNECT to `www.mubawab.tn:443` for EstateWatch's existing scoped search and discovered details. The adapter retains its verified filters, collection limits and stop-on-denial behavior.

After deployment, the Python consumer validated the pooled source and Chromium fetched the site's crawler rules through authenticated proxy B with HTTP 200. Playwright verified that the running dashboard offers `live-abc` for Mubawab. This check measured connectivity and configuration.

The combined result heading displays **Les Berges Du Lac 2, Tunis (et 2 autres lieux)**. The hidden `#townIds` value is `[74639, 76008, 95367]`. A read-only inspection on 2026-12-31 narrowed the sale search to each selected ID individually and confirmed that each response echoed only that ID in `#townIds`. Its heading verified the filter label.

| ID | Sale search heading label | Accepted detail location |
| --- | --- | --- |
| 74639 | Les Berges Du Lac 2, Tunis | Les Berges Du Lac 2 à Tunis |
| 76008 | Tunis Ville, Tunis | Tunis Ville à Tunis |
| 95367 | La Perle du Lac 1, Tunis | La Perle du Lac 1 à Tunis |

## Observed live contract

| Evidence | Observed behavior |
| --- | --- |
| Initial response and rendering | The HTTP 200 document contained 33 result headings before JavaScript. The browser rendered controls and enhanced image carousels. |
| Results | `#adList .listingBox`, with `h2.listingTit a[href]`, `.priceTag`, `.listingH3` and `.sPremium` on promoted cards. |
| Promoted content | The page included rental promotions and project links. The collector requires explicit sale wording on both the card and detail, and accepts only individual `/fr/a/<numeric-id>/<slug>` routes. |
| Pagination | The published `a#nextPage` led to the same scoped path with `:p:2`. That URL returned HTTP 200 and 33 listing links. The adapter verifies the town IDs again before reading cards. |
| Detail | `h1.searchTitle`, `h3.orangeTit`, `h3.greyTit` and `.adDetailFeature` were observed. One promoted detail redirected to `/fr/pa/`. That route is excluded. |
| Images | Listing carousels exposed URLs on `img.sliderImage` via `data-lazy` and related attributes. The manual run kept image URLs and filtered image requests. |
| Network and structured metadata | The browser observed document, script, style, font, image and fetch responses. The initial index had no JSON-LD and one inspected detail had a JSON-LD block. No listing API has been verified. The adapter uses the browser DOM. |
| Other states | No challenge appeared during the successful sample. Consent behavior and a valid live empty state remain unverified. |

The parser maps the visible price and the phrase *Prix à consulter*, a category when the title explicitly starts with one, room and bathroom counts, generic area as raw evidence, the display location as a raw label and public image URLs. Description, advertiser/contact details, geographic hierarchy, coordinates, timestamps, and specific area categories stay unset. The collector requires explicit sale wording and one of the three verified detail location labels.

Run `e4f6f541b5c2458d80961761c20d782b` was partial after two inserts and nine unchanged observations. A bounded read-only replay matched the listing between the third and fifth logged IDs to `8062640`. The result card showed Tunis Ville, Tunis and the detail showed Tunis Ville à Tunis. The index still exposed the three selected IDs with no verified mapping from Tunis Ville to an ID. The run's rejection is a location scope check. Subsequent Python attempts report `detail_location_not_verified_in_scope` and include the source listing ID in the rejection log.

Run `cc8628cf05d0463087f930943e46ced3` logged location rejections for `8062640`, `8448304`, and `8133182`. A read-only replay verified sale wording on each detail and found **Tunis Ville à Tunis**, **La Perle du Lac 1 à Tunis**, and **Tunis Ville à Tunis**, respectively. The updated parser accepts all three labels in the table. The combined search URL, pagination and listing limits are unchanged.

The first run discovered, validated and inserted three listings and created three initial snapshots. The run ID was `f965fcfa81144c03b68e35bf5a5688f4`. All three amounts were null with `price_on_request=true`. A one-record CLI replay returned one unchanged listing and added no snapshot.

## Automated fixture contract

The fictional playground serves the same path on a Docker-only origin. A delayed local response renders `main[data-demo-results]` with `data-ready=true`. Fixture cards use `article[data-id]` and `h2 a[href]`. The fixture publishes a **Page suivante** link with `?step=2`, which belongs only to the exercise. Fixture detail IDs use a separate namespace and the tests run in a disposable project.

```sh
make scrape SOURCE=mubawab MAX_PAGES=1 MAX_LISTINGS=3
make logs SOURCE=mubawab
make listings
ESTATEWATCH_QUEUE_TEST_PORT=15737 make test-playwright-job
```

## Daily RabbitMQ schedule

The existing UTC cron process evaluates the registry every minute. Mubawab's `0 19 * * *` expression is evaluated in `Europe/Paris`, which is 18:00 UTC during standard time and 17:00 UTC during daylight saving time. Occurrence keys stay in UTC. The publisher uses `scrape.python` and the `estatewatch.scrape.python` queue. The local scheduler, RabbitMQ and a Playwright-enabled Python consumer must remain running.
