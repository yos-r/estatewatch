<?php

declare(strict_types=1);

namespace EstateWatch;

use EstateWatch\Browser\BrowserConfig;
use EstateWatch\Browser\BrowserSession;
use EstateWatch\Http\JobFault;
use EstateWatch\Http\Transport;
use EstateWatch\Http\ProxyConfig;
use EstateWatch\Http\ProxyPools;
use EstateWatch\Normalization\ListingContract;
use EstateWatch\Normalization\Terms;
use EstateWatch\Persistence\Database;
use EstateWatch\Sources\Century21;
use EstateWatch\Sources\Tecnocasa;
use EstateWatch\Sources\Vinci;
use GuzzleHttp\Client;
use InvalidArgumentException;
use Psr\Log\LoggerInterface;

final class Scrape
{
    public static function source(array $sources, string $code, bool $verifiedOnly = false): array
    {
        $source = $sources[$code] ?? null;
        if (($source['implementation_status'] ?? null) === 'blocked') {
            throw new InvalidArgumentException($source['display_name'] . ' live collection is blocked. See docs/sources/' . $code . '.md.');
        }
        $statuses = $verifiedOnly ? ['verified'] : ['implemented', 'verified'];
        if ($source === null || !$source['enabled'] || !in_array($source['implementation_status'], $statuses, true)) {
            throw new InvalidArgumentException('Select an enabled source with the required verification. See make sources.');
        }
        return $source;
    }

    public static function limit(string $name, int $maximum): int
    {
        $value = getenv($name);
        if ($value === false || $value === '') {
            return $maximum;
        }
        $integer = filter_var($value, FILTER_VALIDATE_INT, ['options' => ['min_range' => 1, 'max_range' => $maximum]]);
        if ($integer === false) {
            throw new InvalidArgumentException("$name must be between 1 and $maximum");
        }
        return $integer;
    }

    public static function execute(string $root, array $source, int $pages, int $listings, LoggerInterface $logger, array $context = [], ?\PDO $database = null, ?\Closure $retryAfter = null): array
    {
        if ($source['worker_language'] !== 'php') {
            throw new InvalidArgumentException('Use make scrape SOURCE=... to select the registered worker.');
        }
        if (getenv('ESTATEWATCH_FIXTURES') === '1') {
            if ($source['code'] !== 'vinci') {
                throw new InvalidArgumentException('no_local_fixture_for_source');
            }
            $source['base_url'] = 'http://queue-fixtures-vinci:8000';
            $source['entry_point'] = $source['base_url'] . '/proprietes';
        }
        $db = $database ?? Database::connect();
        $proxy = null;
        if (isset($context['proxy_pool'])) {
            $proxy = ProxyPools::select($db, $context);
            if ($proxy === null) {
                $logger->warning('proxy_pool_unreachable', $context);
                return ['status' => 'failed', 'failure_category' => 'proxy_connection_failure'];
            }
            $context['proxy_id'] = $proxy->id;
        }
        $fault = isset($context['proxy_fault']) ? new JobFault($context, $logger) : null;
        try {
            if ($fault !== null) {
                $proxy = $fault->start($root, $proxy);
                if ($proxy === null) {
                    $logger->warning('toxiproxy_setup_failed', $context);
                    return ['status' => 'failed', 'failure_category' => 'proxy_connection_failure'];
                }
            }
            return self::collect($root, $source, $pages, $listings, $logger, $context, $db, $retryAfter, $proxy);
        } finally {
            $fault?->close();
        }
    }

    private static function collect(string $root, array $source, int $pages, int $listings, LoggerInterface $logger,
        array $context, \PDO $db, ?\Closure $retryAfter, ?ProxyConfig $proxy): array
    {
        $contract = new ListingContract($root . '/shared/schemas/listing.schema.json');
        $terms = new Terms($root . '/shared/dictionaries/normalization.json');
        if ($source['code'] === 'tecnocasa') {
            $delayValue = getenv('BROWSER_DELAY_MS');
            $delay = $delayValue === false || $delayValue === '' ? $source['request_delay_ms']
                : filter_var($delayValue, FILTER_VALIDATE_INT, ['options' => ['min_range' => 1000, 'max_range' => 10000]]);
            if ($delay === false) {
                throw new InvalidArgumentException('BROWSER_DELAY_MS must be between 1000 and 10000');
            }
            $proxyParts = $proxy === null ? null : parse_url($proxy->url);
            $browserProxy = $proxyParts === null ? null : $proxyParts['host'] . ':' . $proxyParts['port'];
            $browser = new BrowserSession(BrowserConfig::environment($root . '/var/browser', $browserProxy));
            $adapter = new Tecnocasa\Adapter($browser, new Tecnocasa\Parser(), $source['entry_point'], $listings, $delay);
            $collection = new Collection($db, null, $adapter, new Tecnocasa\Mapper($contract, $terms),
                $contract, $logger, $browser);
            return $collection->runWithMetrics($source, $pages, $listings, $context, $retryAfter);
        }
        $rawDelay = getenv('HTTP_REQUEST_DELAY_MS');
        if ($rawDelay !== false && $rawDelay !== '') {
            $delay = filter_var($rawDelay, FILTER_VALIDATE_INT,
                ['options' => ['min_range' => $source['request_delay_ms'], 'max_range' => 60000]]);
            if ($delay === false) {
                throw new InvalidArgumentException('HTTP_REQUEST_DELAY_MS outside allowed range');
            }
            $source['request_delay_ms'] = $delay;
        }
        $proxy ??= ProxyConfig::environment();
        $http = new Transport(new Client(['headers' => [
            'User-Agent' => getenv('HTTP_USER_AGENT') ?: 'EstateWatchEngine/0.1 (bounded portfolio monitor)',
            'Accept' => 'text/html',
        ], 'cookies' => true]), $source, $proxy, getenv('ESTATEWATCH_CA_BUNDLE') ?: null);
        [$adapter, $mapper] = match ($source['code']) {
            'vinci' => [new Vinci\Adapter(new Vinci\Parser(), $http, $source), new Vinci\Mapper($contract, $terms)],
            'century21' => [
                new Century21\Adapter(new Century21\Parser(), $http, $source),
                new Century21\Mapper($contract, $terms),
            ],
            default => throw new InvalidArgumentException('No PHP adapter for the registered source.'),
        };
        $collection = new Collection($db, $http, $adapter, $mapper, $contract, $logger);
        return $collection->runWithMetrics($source, $pages, $listings, $context, $retryAfter);
    }
}
