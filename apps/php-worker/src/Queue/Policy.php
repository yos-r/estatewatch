<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use InvalidArgumentException;

final class Policy
{
    public readonly array $topology;
    public readonly array $tiers;

    public function __construct(string $root)
    {
        $this->topology = json_decode(file_get_contents($root . '/shared/source-configs/queue-topology.json'),
            true, flags: JSON_THROW_ON_ERROR);
        $custom = getenv('ESTATEWATCH_RETRY_MS');
        $this->tiers = $custom ? array_map(static fn(string $value): int => ctype_digit($value) ? (int) $value : 0,
            explode(',', $custom)) : $this->topology['retry_ms'];
        if (count($this->tiers) !== 3 || $this->tiers[0] < 100 || $this->tiers[2] > 86400000
            || $this->tiers[0] >= $this->tiers[1] || $this->tiers[1] >= $this->tiers[2]) {
            throw new InvalidArgumentException('invalid_retry_tiers');
        }
    }

    public function delay(array $result, int $attempt): array
    {
        $category = $result['failure_category'] ?? null;
        $retryAfter = (float) ($result['retry_after_seconds'] ?? 0);
        if (!in_array($result['status'], ['failed', 'interrupted'], true)
            || !in_array($category, $this->topology['retryable'], true) || $attempt > count($this->tiers)
            || $retryAfter >= 1_000_000_000) {
            return [null, null];
        }
        $minimum = max($this->tiers[$attempt - 1], (int) ceil(1000 * $retryAfter));
        foreach ($this->tiers as $tier) {
            if ($tier >= $minimum) {
                return [$tier, $tier];
            }
        }
        return [$minimum, null];
    }

    public static function category(?string $code): ?string
    {
        return match ($code) {
            'selenium_unavailable', 'webdriver_transport_failure' => 'browser_unavailable',
            null => null,
            default => preg_match('/^[a-z_]{1,64}$/D', $code) ? $code : 'unexpected_failure',
        };
    }

    public static function databaseFailure(int $code): string
    {
        return in_array($code, [1040, 1042, 1053, 1205, 1213, 2002, 2003, 2006, 2013], true)
            ? 'database_unavailable' : 'database_failure';
    }
}
