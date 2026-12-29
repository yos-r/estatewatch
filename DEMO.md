# P0.1 live demo

Start MySQL, build the worker and apply the migrations from the repository root.

```sh
make up
make migrate
make sources
make test
```

Review [Vinci's investigation](docs/sources/vinci.md) before running the bounded live smoke. Repeat the same command while the first three results are stable.

```sh
make scrape SOURCE=vinci MAX_PAGES=1 MAX_LISTINGS=3
make scrape SOURCE=vinci MAX_PAGES=1 MAX_LISTINGS=3
make listings
make runs
```

On 2026-12-29 the first run inserted three records and the second reported three unchanged. Both fetched one index and three detail pages, all HTTP 200. A later rerun may see different listings, or report updates if the site changes them.

| Vinci ID | Reference | TND | Stored detail URL |
| --- | --- | ---: | --- |
| 944 | REF-758BA7 | 1500.000 | [Detail](https://vincigroup.io/proprietes/a-louer-s2-a-riadh-andalous) |
| 945 | REF-A42672 | 1350.000 | [Detail](https://vincigroup.io/proprietes/appartement-s4-a-louer-a-riadh-andalous) |
| 946 | REF-A34377 | 845000.000 | [Detail](https://vincigroup.io/proprietes/a-vendre-villa-a-riadh-andalous-1) |

Inspect the baseline snapshots and first-seen versus last-seen in MySQL. The recorded run produced one snapshot per ID and advanced all three last-seen values.

```sh
docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u"$MYSQL_USER" "$MYSQL_DATABASE"' <<'SQL'
SELECT l.external_id, l.reference, l.amount, COUNT(h.id) AS snapshots,
       l.last_seen_at > l.first_seen_at AS seen_twice
FROM listings l
LEFT JOIN listing_snapshots h ON h.listing_id = l.id
WHERE l.source_code = 'vinci'
GROUP BY l.id
ORDER BY l.external_id;
SQL
```

For a reproducible example of a price change, run `make test-db`. It exercises a synthetic listing written at 1200.375 TND and then 1300.125 TND and verifies the two snapshot values. Its synthetic test source is cleaned up afterward.
