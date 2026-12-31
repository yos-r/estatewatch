<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use DateInvalidTimeZoneException;
use DateTimeImmutable;
use DateTimeZone;
use EstateWatch\Http\ProxyPools;
use InvalidArgumentException;
use Psr\Log\LoggerInterface;

final class Operations
{
    public function __construct(
        private readonly Lifecycle $store,
        private readonly Jobs $jobs,
        private readonly Broker $broker,
        private readonly LoggerInterface $log,
    ) {}

    public function schedule(array $sources, DateTimeImmutable $now, bool $dryRun): array
    {
        $fixture = getenv('ESTATEWATCH_FIXTURES') === '1';
        if (!$dryRun && !$fixture && getenv('ESTATEWATCH_QUEUE_LIVE') !== '1') {
            return ['occurrences' => [], 'outcome' => 'live_scheduling_disabled'];
        }
        $now = $now->setTimezone(new DateTimeZone('UTC'));
        $results = [];
        $invalidSchedules = 0;
        foreach ($sources as $source) {
            $schedule = $source['schedule'] ?? [];
            $expression = $fixture ? ($schedule['fixture_cron'] ?? '') : ($schedule['cron'] ?? '');
            if ($expression === '' || (!$fixture && !($schedule['enabled'] ?? false))) {
                continue;
            }
            $key = $source['code'] . '/' . $now->format('Y-m-d\TH:i\Z');
            $result = ['source_code' => $source['code'], 'occurrence' => $key];
            try {
                if (!is_string($expression) || !$source['enabled'] || $source['implementation_status'] !== 'verified'
                    || !$this->boundedSchedule($source, $schedule)) {
                    throw new InvalidArgumentException('invalid_source_schedule');
                }
                $timezone = $fixture ? 'UTC' : ($schedule['timezone'] ?? 'UTC');
                if (!is_string($timezone)) {
                    throw new InvalidArgumentException('invalid_schedule_timezone');
                }
                try {
                    $zone = new DateTimeZone($timezone);
                } catch (DateInvalidTimeZoneException) {
                    throw new InvalidArgumentException('invalid_schedule_timezone');
                }
                if (!(new Cron($expression, $zone))->matches($now)) {
                    continue;
                }
                $lock = Lifecycle::sourceLock($source['code']);
                if ($dryRun) {
                    $result['outcome'] = 'would_schedule';
                } elseif (!$this->store->lock($lock)) {
                    $result['outcome'] = 'skipped_source_busy';
                } else {
                    try {
                        $result += $this->scheduleOne($source, $schedule, $key, $now);
                    } finally {
                        $this->store->unlock($lock);
                    }
                }
            } catch (InvalidArgumentException $invalid) {
                $invalidSchedules++;
                $result += ['outcome' => 'invalid_schedule', 'category' => $invalid->getMessage()];
            }
            $this->log->info('scheduler_occurrence', $result);
            $results[] = $result;
        }
        return ['occurrences' => $results, 'invalid_schedules' => $invalidSchedules] + ($dryRun ? [] : $this->reconcile());
    }

    private function boundedSchedule(array $source, array $schedule): bool
    {
        foreach (['max_pages', 'max_listings'] as $key) {
            $limit = $schedule[$key] ?? null;
            if (!is_int($limit) || $limit < 1 || $limit > $source[$key]) {
                return false;
            }
        }
        return true;
    }

    private function scheduleOne(array $source, array $schedule, string $key, DateTimeImmutable $now): array
    {
        $existing = $this->store->query('SELECT job_id FROM scrape_job_state WHERE occurrence = ?', [$key])->fetchColumn();
        if ($existing !== false) {
            return ['outcome' => 'duplicate_occurrence', 'job_id' => $existing];
        }
        $busy = $this->store->query("SELECT 1 FROM scrape_job_state s JOIN scrape_jobs j ON j.id = s.job_id
            WHERE j.source_code = ? AND state IN ('created','queued','running','retry_scheduled') LIMIT 1",
            [$source['code']])->fetchColumn();
        if ($busy !== false) {
            return ['outcome' => 'skipped_source_pending'];
        }
        $job = $this->jobs->create($source, $schedule['max_pages'], $schedule['max_listings'],
            ['trigger' => 'schedule', 'scheduled_at' => $now->format('Y-m-d\TH:i:00\Z'),
                'requested_at' => $now->format('Y-m-d\TH:i:s.u\Z')]);
        $this->store->register($job, publish: true, occurrence: $key);
        return ['outcome' => 'created', 'job_id' => $job->job_id];
    }

    public function reconcile(): array
    {
        $recovered = [];
        $rows = $this->store->query("SELECT j.source_code, s.job_id, s.attempt, a.run_id
            FROM scrape_job_state s JOIN scrape_jobs j ON j.id = s.job_id
            JOIN scrape_job_attempts a ON a.job_id = s.job_id AND a.attempt = s.attempt
            WHERE s.state = 'running' AND a.outcome = 'running' ORDER BY a.started_at LIMIT 100")->fetchAll();
        foreach ($rows as $row) {
            $lock = Lifecycle::sourceLock($row['source_code']);
            if (!$this->store->lock($lock)) {
                continue;
            }
            try {
                if ($this->store->query("SELECT 1 FROM scrape_job_state WHERE job_id = ? AND state = 'running' AND attempt = ?",
                    [$row['job_id'], $row['attempt']])->fetchColumn()) {
                    $this->store->recover($row['job_id'], $row);
                    $recovered[] = $row['job_id'];
                }
            } finally {
                $this->store->unlock($lock);
            }
        }

        // The classic-queue TTL transfer is best effort. A due retry can be republished safely using the same attempt.
        $this->store->query("UPDATE scrape_job_state SET dispatch = 'main'
            WHERE state = 'retry_scheduled' AND dispatch IS NULL AND next_at <= UTC_TIMESTAMP(6)
            AND published_at < UTC_TIMESTAMP(6) - INTERVAL 30 SECOND");
        $pending = $this->store->query("SELECT job_id FROM scrape_job_state
            WHERE dispatch IN ('retry', 'dead') OR (dispatch = 'main' AND (next_at IS NULL OR next_at <= UTC_TIMESTAMP(6)))
            ORDER BY COALESCE(next_at, '1970-01-01'), job_id LIMIT 100")->fetchAll();
        $failed = 0;
        foreach ($pending as $row) {
            try {
                $this->store->dispatch($row['job_id'], $this->broker);
            } catch (\Throwable $failure) {
                $failed++;
                $this->log->error('reconciliation_dispatch_pending', ['job_id' => $row['job_id'], 'type' => $failure::class]);
                // A common broker outage should not consume one connection timeout per pending job.
                break;
            }
        }
        return ['recovered' => $recovered, 'dispatch_errors' => $failed];
    }

    public function inspect(string $id): array
    {
        if (!preg_match('/^[0-9a-f-]{36}$/D', $id)) {
            throw new InvalidArgumentException('invalid_job_identifier');
        }
        $row = $this->store->query('SELECT j.id, j.source_code, j.worker_language, j.correlation_id, j.requested_at,
            j.command, s.* FROM scrape_jobs j LEFT JOIN scrape_job_state s ON s.job_id = j.id WHERE j.id = ?', [$id])->fetch();
        if (!$row) {
            throw new InvalidArgumentException('unknown_job_identifier');
        }
        $row['command'] = json_decode($row['command'], true, flags: JSON_THROW_ON_ERROR);
        $row['attempts'] = $this->store->query('SELECT * FROM scrape_job_attempts WHERE job_id = ? ORDER BY attempt', [$id])->fetchAll();
        return $row;
    }

    public function replay(string $id, bool $fixVerified): array
    {
        $original = $this->inspect($id);
        if ($original['state'] !== 'dead_lettered' || !$fixVerified || $original['dispatch'] !== null) {
            throw new InvalidArgumentException('replay_requires_confirmed_dead_letter_and_verified_fix');
        }
        $command = $this->jobs->decode(json_encode($original['command'], JSON_THROW_ON_ERROR));
        $source = $this->jobs->validate($command);
        $metadata = ['trigger' => 'replay', 'replay_of' => $id, 'correlation_id' => $command->correlation_id];
        if (isset($command->proxy_pool)) {
            ProxyPools::routes($command->proxy_pool, $command->source_code);
            $metadata['proxy_pool'] = $command->proxy_pool;
        }
        $job = $this->jobs->create($source, $command->limits->max_pages, $command->limits->max_listings,
            $metadata);
        $this->store->register($job, publish: true);
        $this->log->info('job_replayed', ['job_id' => $job->job_id, 'replay_of' => $id]);
        return $this->store->dispatch($job->job_id, $this->broker, lockTimeout: 2);
    }
}
