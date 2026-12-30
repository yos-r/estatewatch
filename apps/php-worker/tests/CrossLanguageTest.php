<?php

declare(strict_types=1);

use EstateWatch\Normalization\ListingContract;
use EstateWatch\Normalization\Terms;
use GuzzleHttp\Psr7\Uri;
use PHPUnit\Framework\TestCase;

final class CrossLanguageTest extends TestCase
{
    private const SHARED = __DIR__ . '/../../../shared';

    public function testSharedNormalizationCases(): void
    {
        $cases = $this->fixture('cases');
        $terms = new Terms(self::SHARED . '/dictionaries/normalization.json');
        foreach ($cases['money'] as [$label, $value]) {
            self::assertSame($value, Terms::money($label));
        }
        foreach ($cases['area'] as [$label, $value]) {
            self::assertSame($value === null ? null : (float) $value, Terms::area($label));
        }
        foreach ($cases['typology'] as [$label, $value]) {
            self::assertSame($value, Terms::typology($label));
        }
        foreach ($cases['dictionary'] as [$group, $label, $value]) {
            self::assertSame($value, $terms->lookup($group, $label));
        }
    }

    public function testSharedCanonicalVector(): void
    {
        $fixture = $this->fixture('record');
        $contract = new ListingContract(self::SHARED . '/schemas/listing.schema.json');
        $record = array_replace_recursive($contract->blank(), $fixture['patch']);
        $contract->validate($record);
        self::assertSame($fixture['hash'], ListingContract::hash($record));
        $url = (new Uri($record['source']['url']))->withFragment('');
        self::assertSame($fixture['identity'], 'url:' . hash('sha256', (string) $url));
        $record['amenities'] = array_reverse($record['amenities']);
        $record['media']['image_urls'] = array_reverse($record['media']['image_urls']);
        $record['metadata']['worker_language'] = 'php';
        self::assertSame($fixture['hash'], ListingContract::hash($record));
        $original = $record;
        foreach ($fixture['price_hashes'] as $price => $hash) {
            $record['pricing']['amount'] = $price;
            $record['lifecycle']['last_seen_at'] = '2026-12-30T00:00:00Z';
            $record = array_reverse($record, true);
            self::assertSame($hash, ListingContract::hash($record));
        }
        self::assertSame(['pricing.amount'], ListingContract::changedFields($original, $record));
        $record = $original;
        $this->expectException(DomainException::class);
        $contract->validate(array_replace_recursive($record, $fixture['invalid_patch']));
    }

    private function fixture(string $name): array
    {
        return json_decode(
            file_get_contents(self::SHARED . "/fixtures/normalization/$name.json"),
            true,
            flags: JSON_THROW_ON_ERROR
        );
    }
}
