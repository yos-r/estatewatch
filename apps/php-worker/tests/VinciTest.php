<?php

declare(strict_types=1);

use EstateWatch\Normalization\ListingContract;
use EstateWatch\Normalization\Terms;
use EstateWatch\Sources\Vinci\Mapper;
use EstateWatch\Sources\Vinci\Parser;
use PHPUnit\Framework\TestCase;

final class VinciTest extends TestCase
{
    private const SHARED = __DIR__ . '/../../../shared';

    public function testDiscoverExtractsOnlyIndexItemsAndPreservesDuplicateIdentity(): void
    {
        $index = (new Parser())->index(file_get_contents(self::SHARED . '/fixtures/vinci/index.html'));
        self::assertSame(['id' => '900001', 'slug' => 'appartement-exemple'], $index['items'][0]);
        self::assertSame($index['items'][0], $index['items'][1]);
        self::assertSame(2, $index['total']);
    }

    public function testChangedSelectorFailsAndEmptyIndexIsDistinct(): void
    {
        $parser = new Parser();
        $empty = '<script class="$tsr">x={s:"success",l:$R[1]={result:$R[2]={items:$R[3]=[],total:0}}}</script>';
        self::assertSame(['items' => [], 'total' => 0], $parser->index($empty));
        $this->expectException(UnexpectedValueException::class);
        $parser->index(str_replace('$tsr', 'changed', $empty));
    }

    public function testParsesExactPriceAndNormalizesAmbiguities(): void
    {
        $listing = self::record();
        self::assertSame('1200.375', $listing['pricing']['amount']);
        self::assertSame('rent', $listing['transaction_type']);
        self::assertSame('S+2', $listing['composition']['typology']);
        self::assertNull($listing['composition']['rooms']);
        self::assertNull($listing['composition']['bedrooms']);
        self::assertNull($listing['dimensions']['total_area_m2']);
        self::assertNull($listing['dimensions']['land_area_m2']);
        self::assertNull($listing['source']['reference']);
        self::assertSame('375', $listing['metadata']['raw_attributes']->description_land_area);
        self::assertContains('conflicting_bedroom_count', $listing['metadata']['validation_warnings']);
        self::assertSame(['balcony', 'elevator'], $listing['amenities']);
        self::assertSame('https://api.vincigroup.io/uploads/example.webp', $listing['media']['cover_image_url']);
    }

    public function testMoneyLocaleAndFixedPrecision(): void
    {
        self::assertSame('12345.670', Terms::money("12\u{202f}345,67 DT"));
        self::assertSame('1234.125', Terms::money('١٬٢٣٤٫١٢٥ د.ت'));
        self::assertNull(Terms::money('1,234 TND'));
        self::assertNull(Terms::plainMoney('1.1234'));
        self::assertSame('9999999999999.999', Terms::plainMoney('9999999999999.999'));
    }

    public function testPriceOnRequestAndHashStableAcrossVolatileChanges(): void
    {
        $listing = self::record(['price_final' => 'Prix sur demande']);
        self::assertTrue($listing['pricing']['price_on_request']);
        self::assertNull($listing['pricing']['amount']);
        $hash = $listing['metadata']['content_hash'];
        $listing['metadata']['scraper_version'] = '1.0.1';
        $listing['lifecycle']['last_seen_at'] = '2026-12-29T15:10:00Z';
        $listing['amenities'] = array_reverse($listing['amenities']);
        self::assertSame($hash, ListingContract::hash(array_reverse($listing, true)));
        $listing['pricing']['price_on_request'] = null;
        $listing['pricing']['amount'] = '1200.000';
        self::assertNotSame($hash, ListingContract::hash($listing));
    }

    public function testRejectsFieldMissingFromRecord(): void
    {
        $record = self::record();
        unset($record['composition']['rooms']);
        $this->expectException(DomainException::class);
        (new ListingContract(self::SHARED . '/schemas/listing.schema.json'))->validate($record);
    }

    public static function record(array $overrides = []): array
    {
        $contract = new ListingContract(self::SHARED . '/schemas/listing.schema.json');
        $terms = new Terms(self::SHARED . '/dictionaries/normalization.json');
        $source = json_decode(file_get_contents(self::SHARED . '/source-configs/sources.json'), true)[0];
        $data = (new Parser())->detail(file_get_contents(self::SHARED . '/fixtures/vinci/detail.html'));
        $record = (new Mapper($contract, $terms))->map(array_replace($data, $overrides), 'https://vincigroup.io/proprietes/appartement-exemple', $source);
        $contract->validate($record);
        return $record;
    }
}
