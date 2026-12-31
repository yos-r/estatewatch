CREATE TABLE IF NOT EXISTS managed_proxy_pools (
    pool_id VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    route_ids JSON NOT NULL,
    revision INT UNSIGNED NOT NULL DEFAULT 1,
    CHECK (JSON_SCHEMA_VALID(
        '{"type":"array","minItems":2,"maxItems":3,"uniqueItems":true,"items":{"enum":["proxy-a","proxy-b","proxy-c"]}}',
        route_ids
    ))
) ENGINE=InnoDB;
