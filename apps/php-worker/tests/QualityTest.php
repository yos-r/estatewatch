<?php

declare(strict_types=1);

use EstateWatch\Normalization\ListingContract;
use EstateWatch\Normalization\Quality;
use PHPUnit\Framework\TestCase;

final class QualityTest extends TestCase
{
    public function testAnomalyMetrics(): void
    {
        $quality = new Quality(['min_listings' => 2, 'max_duplicate_rate' => 0.4]);
        $quality->observe($this->contract()->blank());
        $metrics = $quality->metrics(['discovered' => 2, 'validated' => 1, 'duplicates' => 1], false);
        self::assertSame(['low_listing_count', 'high_missing_price_rate', 'high_duplicate_rate'], $metrics['quality_warnings']);
        self::assertSame(1, $metrics['missing_fields']->price);
        $empty = $quality->metrics(['discovered' => 0, 'validated' => 0, 'duplicates' => 0], true);
        self::assertContains('unexpected_empty', $empty['quality_warnings']);
    }

    public function testCredentialsInSourceUrlAreRejected(): void
    {
        $contract = $this->contract();
        $record = $contract->blank();
        $record['title'] = 'Fictional';
        $record['source']['url'] = 'https://fixture.test/';
        $record['source']['code'] = 'test';
        $contract->validate($record);
        $record['source']['url'] = 'https://user:secret@fixture.test/';
        $this->expectException(DomainException::class);
        $contract->validate($record);
    }

    private function contract(): ListingContract
    {
        return new ListingContract(__DIR__ . '/../../../shared/schemas/listing.schema.json');
    }
}
