<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use PDO;
use PDOException;

final class ScheduleSettings
{
    public function __construct(private readonly PDO $db) {}

    public function apply(array $sources): array
    {
        try {
            $rows = $this->db->query('SELECT source_code, enabled, cron, max_pages, max_listings FROM source_schedule_overrides');
        } catch (PDOException $failure) {
            if ((int) ($failure->errorInfo[1] ?? 0) === 1146) {
                return $sources;
            }
            throw $failure;
        }
        foreach ($rows as $row) {
            $code = $row['source_code'];
            if (isset($sources[$code])) {
                $sources[$code]['schedule'] = array_replace($sources[$code]['schedule'] ?? [], [
                    'enabled' => (bool) $row['enabled'],
                    'cron' => $row['cron'],
                    'max_pages' => (int) $row['max_pages'],
                    'max_listings' => (int) $row['max_listings'],
                    'overridden' => true,
                ]);
            }
        }
        return $sources;
    }

    public function observe(array $result): void
    {
        // Only cron calls record ticks. A dry run or a developer CLI call cannot impersonate cron.
        if (getenv('ESTATEWATCH_CRON_TICK') !== '1') {
            return;
        }
        $mode = getenv('ESTATEWATCH_FIXTURES') === '1' ? 'fixture'
            : (($result['outcome'] ?? null) === 'live_scheduling_disabled' ? 'disabled' : 'live');
        try {
            $this->db->beginTransaction();
            $event = $this->db->prepare('INSERT IGNORE INTO scheduler_observations (occurrence, source_code, outcome) VALUES (?, ?, ?)');
            foreach ($result['occurrences'] as $row) {
                $event->execute([$row['occurrence'] . '/' . $row['outcome'], $row['source_code'], $row['outcome']]);
            }
            $tick = $this->db->prepare('INSERT INTO scheduler_status (id, observed_at, mode)
                VALUES (1, UTC_TIMESTAMP(6), ?) AS tick ON DUPLICATE KEY UPDATE observed_at = tick.observed_at, mode = tick.mode');
            $tick->execute([$mode]);
            $this->db->commit();
        } catch (PDOException $failure) {
            if ($this->db->inTransaction()) {
                $this->db->rollBack();
            }
            if ((int) ($failure->errorInfo[1] ?? 0) !== 1146) {
                throw $failure;
            }
        }
    }
}
