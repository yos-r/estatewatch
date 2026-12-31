<?php

declare(strict_types=1);

namespace EstateWatch\Http;

use EstateWatch\Persistence\Database;
use InvalidArgumentException;
use PDO;

final class ProxyPools
{
    public const LIVE_POOL = 'live-abc';

    /** @return list<ProxyConfig> */
    public static function routes(string $pool, string $source, ?PDO $db = null): array
    {
        $fixtures = getenv('ESTATEWATCH_FIXTURES') === '1';
        $liveSources = json_decode(file_get_contents(__DIR__ . '/../../../../shared/source-configs/live-proxy-sources.json'),
            true, flags: JSON_THROW_ON_ERROR);
        if (!$fixtures && !isset($liveSources[$source])) {
            throw new InvalidArgumentException('source_proxy_pool_unsupported');
        }
        $db ??= Database::connect();
        $statement = $db->prepare('SELECT route_ids FROM managed_proxy_pools WHERE pool_id = ?');
        $statement->execute([$pool]);
        $managed = $statement->fetchColumn();
        $statement->closeCursor();
        $webdriver = $source === 'tecnocasa';
        if ($webdriver && ($pool !== self::LIVE_POOL || $managed === false)) {
            throw new InvalidArgumentException('source_proxy_pool_unsupported');
        }
        if ($managed !== false) {
            if (!$fixtures && $pool !== self::LIVE_POOL) {
                throw new InvalidArgumentException('fixture_proxy_pool_requires_fixture_mode');
            }
            $endpoints = [];
            foreach (json_decode($managed, flags: JSON_THROW_ON_ERROR) as $id) {
                if (!in_array($id, ['proxy-a', 'proxy-b', 'proxy-c'], true)) {
                    throw new InvalidArgumentException('invalid_proxy_configuration');
                }
                $endpoints[$id] = 'http://' . $id . ($webdriver ? ':3129' : ':3128');
            }
        } else {
            $pools = json_decode(getenv('ESTATEWATCH_PROXY_POOLS') ?: '{}');
            $poolConfig = $pools instanceof \stdClass ? ($pools->{$pool} ?? null) : null;
            $endpoints = $poolConfig instanceof \stdClass ? (array) $poolConfig : [];
        }
        if (count($endpoints) < 2 || count($endpoints) > 8) {
            throw new InvalidArgumentException('proxy_pool_not_configured');
        }
        $routes = [];
        foreach ($endpoints as $id => $endpoint) {
            if (!is_string($endpoint)) {
                throw new InvalidArgumentException('invalid_proxy_configuration');
            }
            $routes[] = $webdriver ? new ProxyConfig($endpoint, (string) $id) : ProxyConfig::fromEndpoint($endpoint, (string) $id);
        }
        return $routes;
    }

    public static function select(PDO $db, array $context): ?ProxyConfig
    {
        $routes = self::routes($context['proxy_pool'], $context['source_code'], $db);
        $statement = $db->prepare('CALL ew_proxy_route(?, ?, ?)');
        $statement->execute([$context['job_id'], $context['proxy_pool'], count($routes)]);
        try {
            $start = (int) $statement->fetchColumn();
        } finally {
            $statement->closeCursor();
        }
        foreach ([$routes[$start], $routes[($start + 1) % count($routes)]] as $route) {
            $parts = parse_url($route->url);
            $socket = @stream_socket_client('tcp://' . $parts['host'] . ':' . $parts['port'], timeout: 1.0);
            if ($socket !== false) {
                fclose($socket);
                return $route;
            }
        }
        return null;
    }
}
