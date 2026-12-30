<?php

declare(strict_types=1);

use EstateWatch\Normalization\ListingContract;
use EstateWatch\Persistence\Database;
use EstateWatch\Persistence\ListingRepository;
use PHPUnit\Framework\Attributes\Group;
use PHPUnit\Framework\TestCase;

#[Group('mysql')]
final class PersistenceTest extends TestCase
{
    public function testSnapshotFailureRollsBackListingUpdate(): void
    {
        $db = Database::connect();
        $source = 'test_' . bin2hex(random_bytes(6));
        $db->prepare('INSERT INTO sources (code, display_name) VALUES (?, ?)')->execute([$source, 'Rollback fixture']);
        try {
            $db->exec('CREATE TEMPORARY TABLE listing_snapshots (
                id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, listing_id BIGINT UNSIGNED NOT NULL,
                seen_at DATETIME(6) NOT NULL, content_hash CHAR(64) NOT NULL,
                amount DECIMAL(16,3), record JSON NOT NULL, CHECK (amount <> 280000.000)
            ) ENGINE=InnoDB');
            $repository = new ListingRepository($db);
            $record = VinciTest::record();
            $record['source']['code'] = $source;
            $record['pricing']['amount'] = '300000.000';
            $record['metadata']['content_hash'] = ListingContract::hash($record);
            self::assertSame('inserted', $repository->save($record));
            $originalHash = $record['metadata']['content_hash'];
            $record['pricing']['amount'] = '280000.000';
            $record['metadata']['content_hash'] = ListingContract::hash($record);
            try {
                $repository->save($record);
                self::fail('The temporary snapshot constraint must reject the update');
            } catch (PDOException $failure) {
                self::assertSame(3819, $failure->errorInfo[1]);
            }
            $listing = $db->prepare('SELECT amount, content_hash FROM listings WHERE source_code = ?');
            $listing->execute([$source]);
            self::assertSame(['amount' => '300000.000', 'content_hash' => $originalHash], $listing->fetch());
            self::assertSame('300000.000', $db->query('SELECT amount FROM listing_snapshots')->fetchColumn());
            self::assertFalse($db->inTransaction());
        } finally {
            $db->exec('DROP TEMPORARY TABLE IF EXISTS listing_snapshots');
            $db->prepare('DELETE FROM listings WHERE source_code = ?')->execute([$source]);
            $db->prepare('DELETE FROM sources WHERE code = ?')->execute([$source]);
        }
    }

    public function testIdempotencyAndHistoryInMySql(): void
    {
        $db = Database::connect();
        $source = 'test_' . bin2hex(random_bytes(6));
        $db->prepare('INSERT INTO sources (code, display_name) VALUES (?, ?)')->execute([$source, 'Test source']);
        try {
            $repository = new ListingRepository($db);
            $record = VinciTest::record();
            $record['source']['code'] = $source;
            $record['source']['external_id'] = null;
            $record['metadata']['content_hash'] = ListingContract::hash($record);
            self::assertSame('inserted', $repository->save($record));
            $select = $db->prepare('SELECT id, amount, first_seen_at, last_seen_at, record FROM listings WHERE source_code = ?');
            $select->execute([$source]);
            $first = $select->fetch();
            self::assertSame('1200.375', $first['amount']);
            self::assertSame('unchanged', $repository->save($record));
            $record['pricing']['amount'] = '1300.125';
            $record['metadata']['content_hash'] = ListingContract::hash($record);
            self::assertSame('updated', $repository->save($record));

            $select->execute([$source]);
            $rows = $select->fetchAll();
            self::assertCount(1, $rows);
            self::assertSame($first['first_seen_at'], $rows[0]['first_seen_at']);
            self::assertGreaterThanOrEqual($first['last_seen_at'], $rows[0]['last_seen_at']);
            self::assertSame('1300.125', json_decode($rows[0]['record'], true)['pricing']['amount']);
            $snapshots = $db->prepare('SELECT amount FROM listing_snapshots WHERE listing_id = ? ORDER BY id');
            $snapshots->execute([$first['id']]);
            self::assertSame(['1200.375', '1300.125'], $snapshots->fetchAll(PDO::FETCH_COLUMN));
        } finally {
            $db->prepare('DELETE s FROM listing_snapshots s JOIN listings l ON l.id = s.listing_id WHERE l.source_code = ?')->execute([$source]);
            $db->prepare('DELETE FROM listings WHERE source_code = ?')->execute([$source]);
            $db->prepare('DELETE FROM sources WHERE code = ?')->execute([$source]);
        }
    }
}
