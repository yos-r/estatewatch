<?php

declare(strict_types=1);

use EstateWatch\Normalization\{ListingContract, Terms};
use EstateWatch\Sources\Tecnocasa\{Mapper, Parser};
use PHPUnit\Framework\TestCase;

final class TecnocasaTest extends TestCase
{
    private const ROOT = __DIR__ . '/../../../shared';
    private const URL = 'https://www.tecnocasa.tn';
    private const SOURCE = ['code' => 'tecnocasa', 'extraction_strategy' => 'browser', 'worker_language' => 'php', 'parser_version' => '1.0.0'];

    public function testMapRenderedCardAndDetail(): void
    {
        $parser = new Parser();
        [$card] = $parser->index(self::fixture('index'), self::URL . Parser::INDEX_PATH);
        self::assertSame('910001', $card['id']);
        self::assertSame(self::URL . '/vendre/appartement/grand-tunis/ariana/910001.html', $card['url']);
        $detail = $parser->detail(self::fixture('detail'), $card['url']);
        $contract = new ListingContract(self::ROOT . '/schemas/listing.schema.json');
        $mapper = new Mapper($contract, new Terms(self::ROOT . '/dictionaries/normalization.json'));
        $record = $mapper->map($detail + ['card' => $card], $card['url'], self::SOURCE);
        $contract->validate($record);
        self::assertSame('910001', $record['source']['reference']);
        self::assertSame('apartment', $record['property_type']);
        self::assertSame('385500.125', $record['pricing']['amount']);
        self::assertSame('400000.000', $record['pricing']['previous_amount']);
        self::assertSame('sale', $record['transaction_type']);
        self::assertSame('S+2', $record['composition']['typology']);
        self::assertSame(3, $record['composition']['rooms']);
        self::assertNull($record['composition']['bedrooms']);
        self::assertSame(87.0, $record['dimensions']['living_area_m2']);
        self::assertSame(95.0, $record['dimensions']['total_area_m2']);
        self::assertSame(['elevator'], $record['amenities']);
        self::assertSame('Agence fictive', $record['advertiser']['name']);
        self::assertSame(self::URL . '/images/fictional-cover.jpg', $record['media']['cover_image_url']);
        self::assertSame(ListingContract::hash($record), $record['metadata']['content_hash']);

        $detail['price'] = '4 000 DT/m²';
        $record = $mapper->map($detail + ['card' => $card], $card['url'], self::SOURCE);
        self::assertNull($record['pricing']['amount']);
        self::assertContains('missing_or_ambiguous_price', $record['metadata']['validation_warnings']);
    }

    public function testMissingOptionalFieldsAndDuplicateIdentityAcrossPages(): void
    {
        $parser = new Parser();
        [$first] = $parser->index(self::fixture('index'), self::URL . Parser::INDEX_PATH);
        [$duplicate, $second] = $parser->index(self::fixture('page2'), self::URL . Parser::INDEX_PATH . '/pag-2');
        self::assertSame($first['id'], $duplicate['id']);
        self::assertSame($first['url'], $duplicate['url']);
        self::assertNull($duplicate['price']);
        $detail = $parser->detail(self::fixture('detail2'), $second['url']);
        self::assertNull($detail['description']);
        self::assertSame([], $detail['images']);
    }

    public function testChangedCardMarkupFailsClosed(): void
    {
        $this->expectException(UnexpectedValueException::class);
        $this->expectExceptionMessage('missing its title or detail link');
        (new Parser())->index(str_replace('estate-card-title', 'changed-title', self::fixture('index')), self::URL . Parser::INDEX_PATH);
    }

    public function testOutOfScopeLinkFailsClosed(): void
    {
        $this->expectExceptionMessage('outside Grand Tunis sale scope');
        (new Parser())->index(str_replace('/ariana/910001.html', '/ariana/910001.html?filter=outside', self::fixture('index')),
            self::URL . Parser::INDEX_PATH);
    }

    public function testChangedDetailCanonicalFailsClosed(): void
    {
        $this->expectExceptionMessage('canonical URL differs');
        (new Parser())->detail(self::fixture('detail'), self::URL . '/vendre/appartement/grand-tunis/ariana/910003.html');
    }

    private static function fixture(string $name): string
    {
        return file_get_contents(self::ROOT . '/fixtures/tecnocasa/' . $name . '.html');
    }
}
