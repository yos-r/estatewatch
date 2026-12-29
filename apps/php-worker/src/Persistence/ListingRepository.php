<?php

declare(strict_types=1);

namespace EstateWatch\Persistence;

use DateTimeImmutable;
use DateTimeZone;
use EstateWatch\Normalization\ListingContract;
use GuzzleHttp\Psr7\Uri;
use PDO;
use Throwable;

final class ListingRepository
{
    public function __construct(private readonly PDO $database) {}

    public function save(array $record): string
    {
        $source = $record['source'];
        $identity = $source['external_id'] !== null ? 'id:' . $source['external_id'] : $this->urlIdentity($source['url']);
        $hash = $record['metadata']['content_hash'];
        $amount = $record['pricing']['amount'];
        $this->database->beginTransaction();
        try {
            // The unique key makes concurrent inserts acquire the same row lock.
            $recordTime = gmdate('Y-m-d H:i:s');
            $insert = $this->database->prepare(
                'INSERT INTO listings (source_code, identity_key, external_id, reference, url, title, amount, currency,
                    content_hash, first_seen_at, last_seen_at, record)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                 ON DUPLICATE KEY UPDATE id = id'
            );
            $insert->execute([$source['code'], $identity, $source['external_id'], $source['reference'],
                $source['url'], $record['title'], $amount, $record['pricing']['currency'], $hash,
                $recordTime, $recordTime, ListingContract::json($record)]);
            $inserted = $insert->rowCount() === 1;
            $select = $this->database->prepare(
                'SELECT id, content_hash, first_seen_at, GREATEST(last_seen_at, UTC_TIMESTAMP(6)) AS seen_at
                 FROM listings WHERE source_code = ? AND identity_key = ? FOR UPDATE'
            );
            $select->execute([$source['code'], $identity]);
            $row = $select->fetch();
            $record['lifecycle']['first_seen_at'] = $this->isoTime($inserted ? $row['seen_at'] : $row['first_seen_at']);
            $record['lifecycle']['last_seen_at'] = $this->isoTime($row['seen_at']);
            $json = ListingContract::json($record);
            $update = $this->database->prepare(
                'UPDATE listings SET external_id = ?, reference = ?, url = ?, title = ?, amount = ?, currency = ?,
                    content_hash = ?, first_seen_at = ?, last_seen_at = ?, record = ? WHERE id = ?'
            );
            $update->execute([$source['external_id'], $source['reference'], $source['url'], $record['title'],
                $amount, $record['pricing']['currency'], $hash, $inserted ? $row['seen_at'] : $row['first_seen_at'],
                $row['seen_at'], $json, $row['id']]);
            $changed = $row['content_hash'] !== $hash;
            if ($inserted || $changed) {
                $snapshot = $this->database->prepare(
                    'INSERT INTO listing_snapshots (listing_id, seen_at, content_hash, amount, record) VALUES (?, ?, ?, ?, ?)'
                );
                $snapshot->execute([$row['id'], $row['seen_at'], $hash, $amount, $json]);
            }
            $this->database->commit();
            return $inserted ? 'inserted' : ($changed ? 'updated' : 'unchanged');
        } catch (Throwable $error) {
            if ($this->database->inTransaction()) {
                $this->database->rollBack();
            }
            throw $error;
        }
    }

    private function isoTime(string $value): string
    {
        return (new DateTimeImmutable($value, new DateTimeZone('UTC')))->format('Y-m-d\TH:i:s.u\Z');
    }

    private function urlIdentity(string $url): string
    {
        $uri = (new Uri($url))->withFragment('');
        $uri = $uri->withPath($uri->getPath() ?: '/');
        return 'url:' . hash('sha256', (string) $uri);
    }
}
