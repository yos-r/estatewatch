<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use DateTimeImmutable;
use EstateWatch\Http\ProxyPools;
use EstateWatch\Scrape;
use InvalidArgumentException;
use JsonException;
use Opis\JsonSchema\Validator;

final class Jobs
{
    public const MAX_BYTES = 4096;
    private object $schema;
    private Validator $validator;

    public function __construct(string $root, private readonly array $sources)
    {
        $this->schema = json_decode(file_get_contents($root . '/shared/schemas/scrape-job.schema.json'), flags: JSON_THROW_ON_ERROR);
        $this->validator = new Validator();
    }

    public function create(array $source, int $pages, int $listings, array $metadata = []): object
    {
        $job = (object) ($metadata + [
            'schema_version' => '1.1',
            'job_id' => self::uuid(),
            'correlation_id' => self::uuid(),
            'source_code' => $source['code'],
            'worker_language' => $source['worker_language'],
            'job_type' => 'scrape_source',
            'trigger' => 'manual',
            'requested_at' => self::timestamp(microtime(true)),
            'attempt' => 1,
            'limits' => (object) ['max_pages' => $pages, 'max_listings' => $listings],
        ]);
        $this->validate($job);
        return $job;
    }

    public function decode(string $body, bool $checkSource = true): object
    {
        if (strlen($body) > self::MAX_BYTES) {
            throw new InvalidArgumentException('message_too_large');
        }
        try {
            $job = json_decode($body, depth: 16, flags: JSON_THROW_ON_ERROR);
        } catch (JsonException) {
            throw new InvalidArgumentException('invalid_json');
        }
        $this->validateContract($job);
        if ($checkSource) {
            $this->validate($job);
        }
        return $job;
    }

    public function validateContract(mixed $job): void
    {
        if (!$this->validator->validate($job, $this->schema)->isValid()
            || !is_int($job->attempt)
            || !is_int($job->limits->max_pages)
            || !is_int($job->limits->max_listings)
            || !checkdate((int) substr($job->requested_at, 5, 2), (int) substr($job->requested_at, 8, 2), (int) substr($job->requested_at, 0, 4))) {
            throw new InvalidArgumentException('invalid_job_contract');
        }
        if (isset($job->scheduled_at) && !checkdate((int) substr($job->scheduled_at, 5, 2),
            (int) substr($job->scheduled_at, 8, 2), (int) substr($job->scheduled_at, 0, 4))) {
            throw new InvalidArgumentException('invalid_job_contract');
        }
    }

    public function validate(mixed $job): array
    {
        $this->validateContract($job);
        try {
            $source = Scrape::source($this->sources, $job->source_code, verifiedOnly: true);
        } catch (InvalidArgumentException) {
            throw new InvalidArgumentException('unsupported_source');
        }
        if ($job->worker_language !== $source['worker_language']) {
            throw new InvalidArgumentException('source_worker_mismatch');
        }
        if ($job->limits->max_pages > $source['max_pages'] || $job->limits->max_listings > $source['max_listings']) {
            throw new InvalidArgumentException('limits_exceed_source_scope');
        }
        if (isset($job->proxy_pool) && $source['code'] === 'tecnocasa' && $job->proxy_pool !== ProxyPools::LIVE_POOL) {
            throw new InvalidArgumentException('source_proxy_pool_unsupported');
        }
        if (($job->proxy_pool ?? null) === 'local-lab' && getenv('ESTATEWATCH_FIXTURES') !== '1') {
            throw new InvalidArgumentException('fixture_proxy_pool_requires_fixture_mode');
        }
        if (getenv('ESTATEWATCH_FIXTURES') === '1' && !in_array($job->source_code, ['vinci', 'immoland', 'mubawab'], true)) {
            throw new InvalidArgumentException('no_local_fixture_for_source');
        }
        return $source;
    }

    public static function timestamp(float $seconds): string
    {
        return (new DateTimeImmutable(sprintf('@%.6F', $seconds)))->format('Y-m-d\TH:i:s.u\Z');
    }

    private static function uuid(): string
    {
        $hex = bin2hex(random_bytes(16));
        return sprintf('%s-%s-4%s-%x%s-%s', substr($hex, 0, 8), substr($hex, 8, 4), substr($hex, 13, 3),
            (hexdec($hex[16]) & 3) | 8, substr($hex, 17, 3), substr($hex, 20));
    }
}
