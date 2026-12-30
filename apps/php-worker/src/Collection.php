<?php

declare(strict_types=1);

namespace EstateWatch;

use EstateWatch\Browser\BrowserException;
use EstateWatch\Browser\BrowserSession;
use EstateWatch\Http\FetchFailure;
use EstateWatch\Http\Transport;
use EstateWatch\Normalization\ListingContract;
use EstateWatch\Normalization\Quality;
use EstateWatch\Persistence\ListingRepository;
use EstateWatch\Queue\Policy;
use EstateWatch\Sources\ListingAdapter;
use EstateWatch\Sources\ListingMapper;
use DomainException;
use JsonException;
use PDO;
use PDOException;
use Psr\Log\LoggerInterface;
use Throwable;
use UnexpectedValueException;

final class Collection
{
    private const BLOCKED = ['access_denied', 'authentication_failure'];
    private const HALT = ['access_denied', 'authentication_failure', 'rate_limit', 'proxy_authentication_failure', 'job_deadline'];
    public function __construct(
        private readonly PDO $database,
        private readonly ?Transport $http,
        private readonly ListingAdapter $adapter,
        private readonly ListingMapper $mapper,
        private readonly ListingContract $contract,
        private readonly LoggerInterface $log,
        private readonly ?BrowserSession $browser = null,
    ) {}

    public function run(array $source, int $pages, int $limit): int
    {
        return $this->runWithMetrics($source, $pages, $limit)['status'] === 'success' ? 0 : 1;
    }

    public function runWithMetrics(array $source, int $pages, int $limit, array $jobContext = [], ?\Closure $retryAfter = null): array
    {
        $lock = $this->database->prepare('SELECT GET_LOCK(?, 0)');
        $name = 'estatewatch:' . parse_url($source['base_url'], PHP_URL_HOST);
        $sourceLock = 'estatewatch:source:' . $source['code'];
        $lock->execute([$sourceLock]);
        if ((int) $lock->fetchColumn() !== 1) {
            throw new \RuntimeException('A collection is already running for this source');
        }
        try {
            $lock->execute([$name]);
            if ((int) $lock->fetchColumn() !== 1) {
                throw new \RuntimeException('A collection is already running for this host');
            }
            try {
                return $this->runLocked($source, $pages, $limit, $jobContext, $retryAfter);
            } finally {
                $this->database->prepare('SELECT RELEASE_LOCK(?)')->execute([$name]);
            }
        } finally {
            $this->database->prepare('SELECT RELEASE_LOCK(?)')->execute([$sourceLock]);
        }
    }

    private function runLocked(array $source, int $pages, int $limit, array $jobContext, ?\Closure $retryAfter): array
    {
        $run = $jobContext['run_id'] ?? bin2hex(random_bytes(16));
        $context = $jobContext + ['source' => $source['code'], 'run_id' => $run, 'correlation_id' => $run,
            'worker_language' => $source['worker_language'], 'strategy' => $source['extraction_strategy']];
        $start = $this->database->query('SELECT UTC_TIMESTAMP(6)')->fetchColumn();
        $clock = hrtime(true);
        $this->log->info('collection_started', $context + ['max_pages' => $pages, 'max_listings' => $limit]);
        $repository = new ListingRepository($this->database);
        $quality = new Quality($source['quality'] ?? []);
        $this->http?->observe($this->log, $context, $retryAfter);
        $this->browser?->setDeadline(hrtime(true) / 1e9 + ($source['retry']['max_elapsed_seconds'] ?? 300));
        $counts = array_fill_keys(['discovered', 'parsed', 'validated', 'inserted', 'updated', 'unchanged', 'duplicates', 'errors', 'validation_failures', 'rejected'], 0);
        $seen = [];
        $blocked = false;
        $persistenceMs = 0.0;
        $failureCategory = null;
        try {
            $this->browser?->start();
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
                    $quality->observe($record);
                    $persistStarted = hrtime(true);
                    try {
                        $counts[$repository->save($record)]++;
                    } finally {
                        $persistenceMs += BrowserSession::elapsed($persistStarted);
                    }
                    if ($record['metadata']['validation_warnings'] !== []) {
                        $this->log->warning('listing_quality', $context + [
                            'external_id' => $candidate['id'], 'warnings' => $record['metadata']['validation_warnings'],
                        ]);
                    }
                } catch (FetchFailure $failure) {
                    $counts['rejected']++;
                    if (in_array($failure->category, self::HALT, true)) {
                        throw $failure;
                    }
                    $counts['errors']++;
                    $failureCategory = $failure->category;
                    $this->log->warning('listing_fetch_failed', $context + ['external_id' => $candidate['id'], 'category' => $failure->category, 'status' => $failure->status]);
                } catch (DomainException|UnexpectedValueException|JsonException $failure) {
                    $counts['errors']++;
                    $counts['rejected']++;
                    $counts['validation_failures'] += (int) ($failure instanceof DomainException);
                    $failureCategory = match (true) {
                        $failure instanceof DomainException => 'validation_failure',
                        $failure instanceof JsonException => 'invalid_json',
                        default => 'parsing_failure',
                    };
                    $this->capture($context, $failureCategory, 'listing');
                    $this->log->warning('listing_rejected', $context + [
                        'external_id' => $candidate['id'], 'category' => $failureCategory, 'reason' => $failure->getMessage(),
                    ]);
                }
                if (count($seen) >= $limit) {
                    break;
                }
            }
        } catch (Throwable $failure) {
            $counts['errors']++;
            $blocked = $failure instanceof BrowserException ? $failure->isBlocked()
                : ($failure instanceof FetchFailure && in_array($failure->category, self::BLOCKED, true));
            $failureCategory = match (true) {
                $failure instanceof BrowserException, $failure instanceof FetchFailure => $failure->category,
                $failure instanceof PDOException => Policy::databaseFailure((int) ($failure->errorInfo[1] ?? 0)),
                $failure instanceof JsonException => 'invalid_json',
                $failure instanceof UnexpectedValueException => 'parsing_failure',
                default => 'unexpected_failure',
            };
            $this->capture($context, $failureCategory,
                $failure instanceof BrowserException ? $failure->operation : 'collection',
                $failure instanceof BrowserException ? $failure->condition : null);
            $this->log->error('collection_interrupted', $context + [
                'category' => $failureCategory,
                'reason' => $failure instanceof PDOException || $failureCategory === 'unexpected_failure'
                    ? $failureCategory : $failure->getMessage(),
            ]);
        } finally {
            try {
                $this->browser?->quit();
            } catch (Throwable $cleanup) {
                $counts['errors']++;
                $failureCategory ??= 'browser_cleanup_failed';
                $this->log->error('browser_cleanup_failed', $context + ['type' => $cleanup::class]);
            }
        }
        $hadInventory = false;
        if ($counts['discovered'] === 0 && $counts['errors'] === 0) {
            try {
                $inventory = $this->database->prepare('SELECT 1 FROM listings WHERE source_code = ? LIMIT 1');
                $inventory->execute([$source['code']]);
                $hadInventory = $inventory->fetchColumn() !== false;
            } catch (PDOException $failure) {
                $counts['errors']++;
                $failureCategory = 'database_failure';
                $this->log->error('collection_interrupted', $context + ['category' => $failureCategory, 'operation' => 'inventory_read']);
            }
        }
        $qualityMetrics = $quality->metrics($counts, $hadInventory);
        if ($qualityMetrics['quality_warnings'] !== []) {
            $this->log->warning('collection_quality', $context + $qualityMetrics);
        }
        if (in_array('unexpected_empty', $qualityMetrics['quality_warnings'], true)) {
            $counts['errors']++;
            $failureCategory = 'unexpected_empty';
        }
        $counts['snapshots'] = $counts['inserted'] + $counts['updated'];
        $stored = $counts['inserted'] + $counts['updated'] + $counts['unchanged'];
        $status = $blocked ? 'blocked' : ($stored === 0 ? 'failed' : ($counts['errors'] === 0 ? 'success' : 'partial'));
        $transportMetrics = $this->http?->metrics() ?? $this->browser?->metrics() ?? [];
        if ($this->http !== null) {
            $transportMetrics['statuses'] = (object) $transportMetrics['statuses'];
            $transportMetrics['error_categories'] = (object) $transportMetrics['error_categories'];
        }
        $metrics = $context + $counts + $qualityMetrics + $transportMetrics + [
            'status' => $status, 'failure_category' => $failureCategory, 'duration_ms' => (int) round((hrtime(true) - $clock) / 1e6),
        ];
        if ($this->browser !== null) {
            $metrics['persistence_ms'] = round($persistenceMs, 2);
        }
        $statement = $this->database->prepare(
            'INSERT INTO scrape_runs (id, source_code, started_at, finished_at, status, metrics) VALUES (?, ?, ?, UTC_TIMESTAMP(6), ?, ?)'
        );
        $statement->execute([$run, $source['code'], $start, $status, ListingContract::json($metrics)]);
        $this->log->info('collection_finished', $metrics);
        return $metrics;
    }

    private function capture(array $context, string $category, string $operation, ?string $condition = null): void
    {
        try {
            $this->browser?->diagnostics($context, $category, $operation, $condition);
        } catch (Throwable $failure) {
            $this->log->warning('browser_diagnostics_failed', $context + ['type' => $failure::class]);
        }
    }
}
