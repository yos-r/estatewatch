<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use DateTimeImmutable;
use EstateWatch\Persistence\Database;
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

    public function create(array $source, int $pages, int $listings): object
    {
        $job = (object) [
            'schema_version' => '1.0',
            'job_id' => self::uuid(),
            'correlation_id' => self::uuid(),
            'source_code' => $source['code'],
            'worker_language' => $source['worker_language'],
            'job_type' => 'scrape_source',
            'trigger' => 'manual',
            'requested_at' => self::timestamp(microtime(true)),
            'attempt' => 1,
            'limits' => (object) ['max_pages' => $pages, 'max_listings' => $listings],
        ];
        $this->validate($job);
        return $job;
    }

    public function decode(string $body): object
    {
        if (strlen($body) > self::MAX_BYTES) {
            throw new InvalidArgumentException('message_too_large');
        }
        try {
            $job = json_decode($body, depth: 16, flags: JSON_THROW_ON_ERROR);
        } catch (JsonException) {
            throw new InvalidArgumentException('invalid_json');
        }
        $this->validate($job);
        return $job;
    }

    public function validate(mixed $job): array
    {
        if (!$this->validator->validate($job, $this->schema)->isValid()
            || !is_int($job->attempt)
            || !is_int($job->limits->max_pages)
            || !is_int($job->limits->max_listings)
            || !checkdate((int) substr($job->requested_at, 5, 2), (int) substr($job->requested_at, 8, 2), (int) substr($job->requested_at, 0, 4))) {
            throw new InvalidArgumentException('invalid_job_contract');
        }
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
        if (getenv('ESTATEWATCH_FIXTURES') === '1' && !in_array($job->source_code, ['vinci', 'immoland'], true)) {
            throw new InvalidArgumentException('no_local_fixture_for_source');
        }
        return $source;
    }

    public static function record(object $job): void
    {
        $db = Database::connect();
        $statement = $db->prepare('INSERT INTO scrape_jobs
            (id, correlation_id, source_code, worker_language, requested_at, command)
            VALUES (?, ?, ?, ?, ?, ?) ON DUPLICATE KEY UPDATE id = id');
        $requested = new DateTimeImmutable($job->requested_at);
        $statement->execute([$job->job_id, $job->correlation_id, $job->source_code, $job->worker_language,
            $requested->format('Y-m-d H:i:s.u'), json_encode($job, JSON_THROW_ON_ERROR)]);
        $statement = $db->prepare('SELECT command FROM scrape_jobs WHERE id = ?');
        $statement->execute([$job->job_id]);
        if (json_decode($statement->fetchColumn(), true, flags: JSON_THROW_ON_ERROR) != json_decode(json_encode($job), true)) {
            throw new InvalidArgumentException('job_id_conflict');
        }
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
