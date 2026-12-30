<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use DateTimeImmutable;
use InvalidArgumentException;
use PDO;
use PDOException;
use Psr\Log\LoggerInterface;
use Throwable;

final class Lifecycle
{
    public function __construct(
        public readonly PDO $db,
        private readonly Policy $policy,
        private readonly LoggerInterface $log,
    ) {}

    public function query(string $sql, array $arguments = []): \PDOStatement
    {
        $statement = $this->db->prepare($sql);
        $statement->execute($arguments);
        return $statement;
    }

    public function lock(string $name, int $timeout = 0): bool
    {
        return (int) $this->query('SELECT GET_LOCK(?, ?)', [$name, $timeout])->fetchColumn() === 1;
    }

    public function unlock(string $name): void
    {
        $this->query('SELECT RELEASE_LOCK(?)', [$name])->closeCursor();
    }

    public static function sourceLock(string $code): string
    {
        return 'estatewatch:source:' . $code;
    }

    public function register(object $job, bool $publish = false, ?string $occurrence = null): void
    {
        $this->db->beginTransaction();
        try {
            $known = $this->query('SELECT command FROM scrape_jobs WHERE id = ? FOR UPDATE', [$job->job_id])->fetchColumn();
            if ($known === false) {
                if ($job->attempt !== 1) {
                    throw new InvalidArgumentException('unknown_retry_job');
                }
                $this->query('INSERT INTO scrape_jobs (id, correlation_id, source_code, worker_language, requested_at, command)
                    VALUES (?, ?, ?, ?, ?, ?)', [$job->job_id, $job->correlation_id, $job->source_code, $job->worker_language,
                    self::sqlTime($job->requested_at), json_encode($job, JSON_THROW_ON_ERROR)]);
            } else {
                $original = json_decode($known, true, flags: JSON_THROW_ON_ERROR);
                $incoming = json_decode(json_encode($job, JSON_THROW_ON_ERROR), true, flags: JSON_THROW_ON_ERROR);
                foreach (['attempt', 'schema_version'] as $key) {
                    unset($original[$key], $incoming[$key]);
                }
                if ($original != $incoming) {
                    throw new InvalidArgumentException('job_id_conflict');
                }
            }
            if (!$this->query('SELECT 1 FROM scrape_job_state WHERE job_id = ?', [$job->job_id])->fetchColumn()) {
                $state = $publish ? 'created' : 'queued';
                if ($known !== false) {
                    $oldStatus = $this->query("SELECT status FROM scrape_runs WHERE source_code = ?
                        AND metrics->>'$.job_id' = ? ORDER BY finished_at DESC LIMIT 1",
                        [$job->source_code, $job->job_id])->fetchColumn();
                    $state = match ($oldStatus) {
                        'success' => 'succeeded', 'partial' => 'partial', 'blocked' => 'blocked',
                        'failed' => 'dead_lettered', default => $state,
                    };
                }
                $this->query('INSERT INTO scrape_job_state (job_id, state, occurrence, parent_job_id, scheduled_at, dispatch)
                    VALUES (?, ?, ?, ?, ?, ?)', [$job->job_id, $state, $occurrence, $job->replay_of ?? null,
                    isset($job->scheduled_at) ? self::sqlTime($job->scheduled_at) : null, $publish ? 'main' : null]);
            }
            $this->db->commit();
        } catch (Throwable $failure) {
            if ($this->db->inTransaction()) {
                $this->db->rollBack();
            }
            throw $failure;
        }
    }

    public function work(object $job, array $context, callable $execute, ?string $invalidSource = null): array
    {
        $lock = self::sourceLock($job->source_code);
        if (!$this->lock($lock)) {
            return ['action' => 'wait', 'reason' => 'source_busy'];
        }
        try {
            $this->register($job);
            $token = bin2hex(random_bytes(16));
            $claim = $this->procedure('CALL ew_claim(?, ?, ?, ?)',
                [$job->job_id, $job->attempt, $token, $context['consumer_id']]);
            if ($claim['action'] === 'recover') {
                $this->recover($job->job_id, $claim);
                return ['action' => 'duplicate'];
            }
            if ($claim['action'] !== 'execute') {
                return $claim;
            }
            $context += ['run_id' => $token, 'attempt' => (int) $claim['attempt']];
            $this->log->info('job_claimed', $context);
            self::fixturePause('after_claim');
            $clock = hrtime(true);
            try {
                $result = $invalidSource === null ? $execute($context, $this->db, fn(float $seconds) => $this->recordRetryAfter($token, $seconds))
                    : ['status' => 'failed', 'failure_category' => $invalidSource];
            } catch (PDOException $failure) {
                $result = ['status' => 'failed', 'failure_category' => Policy::databaseFailure((int) ($failure->errorInfo[1] ?? 0))];
            } catch (InvalidArgumentException) {
                $result = ['status' => 'failed', 'failure_category' => 'invalid_configuration'];
            } catch (Throwable $failure) {
                $this->log->error('job_execution_exception', $context + ['type' => $failure::class]);
                $result = ['status' => 'failed', 'failure_category' => 'unexpected_failure'];
            }
            self::fixturePause('after_run');
            $state = $this->finish($job->job_id, $context['attempt'], $token, $result);
            self::fixturePause('after_finish');
            return ['action' => 'complete', 'state' => $state, 'run_id' => $token, 'outcome' => $result['status'],
                'execution_ms' => (int) round((hrtime(true) - $clock) / 1e6)];
        } finally {
            $this->unlock($lock);
        }
    }

    public function recover(string $jobId, array $claim): void
    {
        $metrics = $this->query('SELECT metrics FROM scrape_runs WHERE id = ?', [$claim['run_id']])->fetchColumn();
        $result = $metrics === false ? ['status' => 'interrupted', 'failure_category' => 'interrupted']
            : json_decode($metrics, true, flags: JSON_THROW_ON_ERROR);
        $state = $this->finish($jobId, (int) $claim['attempt'], $claim['run_id'], $result);
        $this->log->info('job_recovered', ['job_id' => $jobId, 'state' => $state,
            'outcome' => $result['status'], 'run_id' => $claim['run_id']]);
    }

    private function finish(string $jobId, int $attempt, string $token, array $result): string
    {
        $result['failure_category'] = Policy::category($result['failure_category'] ?? null);
        $remaining = $this->query('SELECT TIMESTAMPDIFF(MICROSECOND, UTC_TIMESTAMP(6), retry_not_before)
            FROM scrape_job_attempts WHERE run_id = ?', [$token])->fetchColumn();
        $result['retry_after_seconds'] = max($result['retry_after_seconds'] ?? 0, (float) $remaining / 1e6);
        [$delay, $tier] = $this->policy->delay($result, $attempt);
        $row = $this->procedure('CALL ew_finish(?, ?, ?, ?, ?, ?)',
            [$jobId, $token, $result['status'], $result['failure_category'], $delay, $tier]);
        $this->log->info('job_attempt_finished', ['job_id' => $jobId, 'attempt' => $attempt, 'run_id' => $token,
            'status' => $result['status'], 'category' => $result['failure_category'], 'state' => $row['state']]);
        if ($row['state'] === 'dead_lettered' && $attempt > count($this->policy->tiers)
            && in_array($result['failure_category'], $this->policy->topology['retryable'], true)) {
            $this->log->warning('job_retry_exhausted', ['job_id' => $jobId, 'attempt' => $attempt, 'run_id' => $token,
                'category' => $result['failure_category']]);
        }
        return $row['state'];
    }

    private function recordRetryAfter(string $token, float $seconds): void
    {
        $delay = (int) ceil($seconds * 1e6);
        $this->query('UPDATE scrape_job_attempts SET retry_not_before =
            GREATEST(COALESCE(retry_not_before, UTC_TIMESTAMP(6)), TIMESTAMPADD(MICROSECOND, ?, UTC_TIMESTAMP(6)))
            WHERE run_id = ? AND outcome = \'running\'', [$delay, $token]);
        self::fixturePause('after_retry_after');
    }

    public function dispatch(string $jobId, Broker $broker, int $lockTimeout = 0): array
    {
        $lock = 'estatewatch:dispatch:' . $jobId;
        if (!$this->lock($lock, $lockTimeout)) {
            return ['job_id' => $jobId, 'outcome' => 'dispatch_busy'];
        }
        try {
            $row = $this->query('SELECT j.command, s.*, UTC_TIMESTAMP(6) >= s.next_at AS due
                FROM scrape_job_state s JOIN scrape_jobs j ON j.id = s.job_id WHERE s.job_id = ?', [$jobId])->fetch();
            if (!$row || $row['dispatch'] === null) {
                return ['job_id' => $jobId, 'outcome' => isset($row['published_at']) ? 'already_confirmed' : 'no_pending_publication'];
            }
            if ($row['dispatch'] === 'main' && $row['next_at'] !== null && !$row['due']) {
                return ['outcome' => 'deferred_until_due'];
            }
            $original = json_decode($row['command'], flags: JSON_THROW_ON_ERROR);
            $job = clone $original;
            $job->attempt = (int) $row['attempt'];
            if ($job->attempt > 1) {
                $job->schema_version = '1.1';
            }
            self::fixturePause('before_dispatch');
            $receipt = $broker->send($job, $row['dispatch'], (int) $row['tier_ms'], $row['category'], $row['finished_at'], $original);
            self::fixturePause('after_dispatch');
            $this->query("UPDATE scrape_job_state SET dispatch = NULL, tier_ms = NULL, published_at = UTC_TIMESTAMP(6),
                state = IF(state = 'created', 'queued', state)
                WHERE job_id = ? AND attempt = ? AND (dispatch = ? OR dispatch IS NULL)",
                [$jobId, $row['attempt'], $row['dispatch']]);
            return $receipt;
        } finally {
            $this->unlock($lock);
        }
    }

    private function procedure(string $sql, array $arguments): array
    {
        $statement = $this->query($sql, $arguments);
        try {
            return $statement->fetch();
        } finally {
            $statement->closeCursor();
        }
    }

    private static function sqlTime(string $date): string
    {
        return (new DateTimeImmutable($date))->format('Y-m-d H:i:s.u');
    }

    public static function fixturePause(string $point): void
    {
        if (getenv('ESTATEWATCH_FIXTURES') === '1' && getenv('ESTATEWATCH_FIXTURE_PAUSE') === $point) {
            sleep(30);
        }
    }
}
