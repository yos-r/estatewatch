<?php

declare(strict_types=1);

namespace EstateWatch;

use EstateWatch\Http\FetchFailure;
use EstateWatch\Http\Transport;
use EstateWatch\Normalization\ListingContract;
use EstateWatch\Persistence\ListingRepository;
use EstateWatch\Sources\ListingAdapter;
use EstateWatch\Sources\ListingMapper;
use DomainException;
use JsonException;
use PDO;
use PDOException;
use Psr\Log\LoggerInterface;
use UnexpectedValueException;

final class Collection
{
    public function __construct(
        private readonly PDO $database,
        private readonly Transport $http,
        private readonly ListingAdapter $adapter,
        private readonly ListingMapper $mapper,
        private readonly ListingContract $contract,
        private readonly LoggerInterface $log,
    ) {}

    public function run(array $source, int $pages, int $limit): int
    {
        $lock = $this->database->prepare('SELECT GET_LOCK(?, 0)');
        $lock->execute(['estatewatch:' . parse_url($source['base_url'], PHP_URL_HOST)]);
        if ((int) $lock->fetchColumn() !== 1) {
            throw new \RuntimeException('A collection is already running for this host');
        }
        // MySQL releases the advisory lock when the CLI connection closes.
        $run = bin2hex(random_bytes(16));
        $context = ['source' => $source['code'], 'run_id' => $run, 'correlation_id' => $run,
            'worker_language' => $source['worker_language'], 'strategy' => $source['extraction_strategy']];
        $start = $this->database->query('SELECT UTC_TIMESTAMP(6)')->fetchColumn();
        $clock = hrtime(true);
        $this->log->info('collection_started', $context + ['max_pages' => $pages, 'max_listings' => $limit]);
        $repository = new ListingRepository($this->database);
        $counts = array_fill_keys(['discovered', 'parsed', 'validated', 'inserted', 'updated', 'unchanged', 'duplicates', 'errors', 'validation_failures'], 0);
        $seen = [];
        $blocked = false;
        try {
            foreach ($this->adapter->discover($pages) as $candidate) {
                $counts['discovered']++;
                if (isset($seen[$candidate['id']])) {
                    $counts['duplicates']++;
                    continue;
                }
                $seen[$candidate['id']] = true;
                try {
                    $detail = $this->adapter->detail($candidate);
                    $counts['parsed']++;
                    $record = $this->mapper->map($detail, $candidate['url'], $source);
                    $this->contract->validate($record);
                    $counts['validated']++;
                    $counts[$repository->save($record)]++;
                    if ($record['metadata']['validation_warnings'] !== []) {
                        $this->log->warning('listing_quality', $context + [
                            'external_id' => $candidate['id'], 'warnings' => $record['metadata']['validation_warnings'],
                        ]);
                    }
                } catch (FetchFailure $failure) {
                    if (in_array($failure->category, ['access_denied', 'authentication_failure', 'rate_limit'], true)) {
                        throw $failure;
                    }
                    $counts['errors']++;
                    $this->log->warning('listing_fetch_failed', $context + ['external_id' => $candidate['id'], 'category' => $failure->category, 'status' => $failure->status]);
                } catch (DomainException|UnexpectedValueException|JsonException $failure) {
                    $counts['errors']++;
                    $counts['validation_failures'] += (int) ($failure instanceof DomainException);
                    $this->log->warning('listing_rejected', $context + ['external_id' => $candidate['id'], 'reason' => $failure->getMessage()]);
                }
                if (count($seen) >= $limit) {
                    break;
                }
            }
        } catch (FetchFailure|UnexpectedValueException|JsonException|PDOException $failure) {
            $counts['errors']++;
            $blocked = $failure instanceof FetchFailure && in_array($failure->category, ['access_denied', 'authentication_failure', 'rate_limit'], true);
            $reason = $failure instanceof PDOException ? 'persistence_failure' : $failure->getMessage();
            $this->log->error('collection_interrupted', $context + ['reason' => $reason]);
        }
        $stored = $counts['inserted'] + $counts['updated'] + $counts['unchanged'];
        $status = $blocked ? 'blocked' : ($stored === 0 ? 'failed' : ($counts['errors'] === 0 ? 'success' : 'partial'));
        $metrics = $context + $counts + $this->http->metrics() + [
            'status' => $status, 'duration_ms' => (int) round((hrtime(true) - $clock) / 1e6),
        ];
        $statement = $this->database->prepare(
            'INSERT INTO scrape_runs (id, source_code, started_at, finished_at, status, metrics) VALUES (?, ?, ?, UTC_TIMESTAMP(6), ?, ?)'
        );
        $statement->execute([$run, $source['code'], $start, $status, ListingContract::json($metrics)]);
        $this->log->info('collection_finished', $metrics);
        return $status === 'success' ? 0 : 1;
    }
}
