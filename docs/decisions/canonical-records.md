# Canonical records, identities and snapshots

The draft 2020-12 schema requires every named key. Unknown scalar fields are explicitly nullable except fixed defaults such as TND and TN. The PHP worker constructs a complete record using schema defaults before strict validation. The worker additionally requires a source code, public URL and title before persistence.

JSON prices are fixed three-place strings with at most thirteen integer digits. PHP builds them from lexical digits and PDO sends strings into `DECIMAL(16,3)`. Future Python code can use `Decimal` with string serialization and must preserve all three fractional digits.

The hash uses SHA-256 over the following deterministic UTF-8 JSON.

1. Omit the entire execution metadata and lifecycle objects. All other keys and explicit nulls participate.
2. Normalize string values to NFC and sort object keys by UTF-8 byte order. The schema defines fixed ASCII object keys in the hashed portion.
3. Sort and deduplicate normalized amenities and image URLs by UTF-8 byte order. The separate cover image URL remains significant.
4. Keep prices as their schema-defined strings. Convert numeric coordinates and dimensions to six-place decimal strings with midpoint rounding away from zero and serialize zero without a sign. Keep counts as JSON integers.
5. Use no extra whitespace, unescaped Unicode and unescaped slashes. Encode the resulting JSON as UTF-8.

Source and database timestamps use UTC RFC 3339 values ending in Z when their semantics and timezone are established. Database observation timestamps are recorded with six fractional digits. Excluding lifecycle timestamps from the hash lets repeated observations advance last-seen without creating history entries. Source timestamp strings whose timezone is unknown remain raw.

The unique identity is the pair of source code and `id:<external ID>` when the source provides a stable ID. Otherwise use `url:<SHA-256>` over the absolute canonical listing URL with lowercase scheme and host, default port elided, fragment removed, and empty path represented by `/`. Preserve its query and other path components. The adapter is responsible for providing a clean canonical route. Cross-source property matching is outside P0.1.

The initial observation creates a snapshot. Each subsequent content change creates another, including a change back to an earlier value. The listing and its snapshot commit together under the identity row lock. A bounded discovery miss does not alter an existing listing.
