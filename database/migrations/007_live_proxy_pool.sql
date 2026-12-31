INSERT IGNORE INTO managed_proxy_pools (pool_id, route_ids)
VALUES ('live-abc', JSON_ARRAY('proxy-a', 'proxy-b', 'proxy-c'));
