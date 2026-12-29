<?php

declare(strict_types=1);

use EstateWatch\Http\Transport;
use EstateWatch\Normalization\ListingContract;
use EstateWatch\Normalization\Terms;
use EstateWatch\Sources\Century21\Adapter;
use EstateWatch\Sources\Century21\Mapper;
use EstateWatch\Sources\Century21\Parser;
use GuzzleHttp\Client;
use GuzzleHttp\Handler\MockHandler;
use GuzzleHttp\HandlerStack;
use GuzzleHttp\Middleware;
use GuzzleHttp\Psr7\Response;
use PHPUnit\Framework\TestCase;

final class Century21Test extends TestCase
{
    private const SHARED = __DIR__ . '/../../../shared';
    private const ORIGIN = 'https://century21.tn';
    private const INDEX = self::ORIGIN . '/search-results/';
    private const DETAIL = self::ORIGIN . '/property/example/';

    public function testIndexXPathExtractsScopedCardAndPublishedNextLink(): void
    {
        $result = (new Parser())->index($this->fixture('index'), self::INDEX);
        self::assertCount(1, $result['items']);
        $card = $result['items'][0];
        self::assertSame(self::DETAIL, $card['url']);
        self::assertSame('1001', $card['id']);
        self::assertSame('TEST-01', $card['reference']);
        self::assertSame('Location', $card['transaction']);
        self::assertSame(['3'], $card['facts']['pièces']);
        self::assertSame(['2'], $card['facts']['chambres']);
        self::assertSame('1 234,567 TND', $card['price']['label']);
        self::assertSame('/ TTC', $card['price']['suffix']);
        self::assertSame(self::INDEX . 'page/2/', $result['next']);
    }

    public function testDetailMapsCanonicalFieldsAndStructuredMetadata(): void
    {
        $record = $this->record();
        self::assertSame('1001', $record['source']['external_id']);
        self::assertSame(self::DETAIL, $record['source']['url']);
        self::assertSame('1234.567', $record['pricing']['amount']);
        self::assertSame('monthly', $record['pricing']['rental_period']);
        self::assertSame('apartment', $record['property_type']);
        self::assertSame('rent', $record['transaction_type']);
        self::assertSame('S+2', $record['composition']['typology']);
        self::assertSame(3, $record['composition']['rooms']);
        self::assertSame(2, $record['composition']['bedrooms']);
        self::assertSame(1, $record['composition']['bathrooms']);
        self::assertSame(98.5, $record['dimensions']['built_area_m2']);
        self::assertNull($record['dimensions']['total_area_m2']);
        self::assertSame(['terrace'], $record['amenities']);
        self::assertSame('La Marsa', $record['location']['locality']);
        self::assertSame('Agence Exemple', $record['advertiser']['name']);
        self::assertSame('2026-01-02T09:00:00.000000Z', $record['lifecycle']['published_at']);
        self::assertSame([self::ORIGIN . '/images/example.jpg', self::ORIGIN . '/images/example-2.jpg'], $record['media']['image_urls']);
        self::assertStringNotContainsString('@', $record['description']);
    }

    public function testRedesignKeepsCardExtractionThroughChangedHeadingAndWrapper(): void
    {
        $parser = new Parser();
        foreach (['index', 'index-redesign'] as $fixture) {
            $result = $parser->index($this->fixture($fixture), self::INDEX);
            self::assertSame(self::DETAIL, $result['items'][0]['url']);
        }
        self::assertNull($result['items'][0]['price']['label']);
        self::assertNull($result['items'][0]['reference']);
        self::assertNull($result['next']);
    }

    public function testBrokenResultsEnvelopeFailsLoudly(): void
    {
        $this->expectExceptionMessage('Missing Century 21 results container');
        (new Parser())->index(str_replace('listing-view', 'redesigned-results', $this->fixture('index')), self::INDEX);
    }

    public function testPaginationDeduplicatesUrlsBeforeDetailFetch(): void
    {
        $history = [];
        $adapter = $this->adapter([$this->fixture('index'), $this->fixture('detail'), $this->fixture('page2')], $history);
        $cards = [];
        foreach ($adapter->discover(2) as $card) {
            $cards[] = $card;
            if ($card['id'] === '1001') {
                self::assertSame('1001', $adapter->detail($card)['id']);
            }
        }
        self::assertSame(['1001', '1002'], array_column($cards, 'id'));
        self::assertSame([self::INDEX, self::DETAIL, self::INDEX . 'page/2/'],
            array_map(static fn (array $item): string => (string) $item['request']->getUri(), $history));
    }

    public function testNextLinkCannotLoopOrExpandSearchScope(): void
    {
        foreach (['/search-results/', '/search-results/?sortby=price', 'https://example.invalid/search-results/page/2/'] as $next) {
            $history = [];
            $adapter = $this->adapter([str_replace('/search-results/page/2/', $next, $this->fixture('index'))], $history);
            try {
                iterator_to_array($adapter->discover(2));
                self::fail('Expected a scope or pagination error');
            } catch (UnexpectedValueException $error) {
                self::assertStringContainsString('Century 21', $error->getMessage());
                self::assertCount(1, $history);
            }
        }
    }

    public function testDetailIdMismatchIsRejected(): void
    {
        $history = [];
        $adapter = $this->adapter([$this->fixture('index'), str_replace('postid-1001', 'postid-1009', $this->fixture('detail'))], $history);
        $card = iterator_to_array($adapter->discover(1))[0];
        $this->expectExceptionMessage('Century 21 listing ID differs between index and detail');
        $adapter->detail($card);
    }

    public function testConflictingCardIdsAreRejected(): void
    {
        $this->expectExceptionMessage('Century 21 card IDs disagree');
        (new Parser())->index(str_replace('data-c21-seen-id="1001"', 'data-c21-seen-id="1002"', $this->fixture('index')), self::INDEX);
    }

    public function testPriceInquiryWithAmountAndUnitPriceAreDistinct(): void
    {
        $withInquiry = str_replace('</header>', '<a data-c21-ask-price>Le prix</a></header>', $this->fixture('detail'));
        $record = $this->record($withInquiry);
        self::assertSame('1234.567', $record['pricing']['amount']);
        self::assertContains('price_inquiry_action_with_visible_amount', $record['metadata']['validation_warnings']);

        $record = $this->record(str_replace('/ TTC</span>', '/ TTC/M²</span>', $this->fixture('detail')));
        self::assertNull($record['pricing']['amount']);
        self::assertContains('unit_price_not_listing_total', $record['metadata']['validation_warnings']);
    }

    public function testMissingPriceAndBedroomsDoNotBecomeZeroOrTotalRooms(): void
    {
        $minimal = '<body class="postid-1001"><header class="c21p-header"><h1>Appartement</h1></header></body>';
        $index = str_replace(['<span>2 ch.</span>', '<span class="price">1&#8239;234,567 TND</span>'], '', $this->fixture('index'));
        $record = $this->record($minimal, $index);
        self::assertNull($record['pricing']['amount']);
        self::assertNull($record['pricing']['price_on_request']);
        self::assertNull($record['composition']['bedrooms']);
        self::assertSame(3, $record['composition']['rooms']);
        $record = $this->record(str_replace('</header>', '<a data-c21-ask-price>Le prix</a></header>', $minimal), $index);
        self::assertTrue($record['pricing']['price_on_request']);
        self::assertNull($record['pricing']['amount']);
        $requestPrice = str_replace('1&#8239;234,567 TND', 'Prix sur demande', $this->fixture('index'));
        $record = $this->record($minimal, $requestPrice);
        self::assertTrue($record['pricing']['price_on_request']);
        self::assertNull($record['pricing']['amount']);
    }

    public function testMalformedJsonLdKeepsVisibleFieldsAndGallery(): void
    {
        $record = $this->record(str_replace('"@type": "Apartment",', 'broken,', $this->fixture('detail')));
        self::assertSame('1234.567', $record['pricing']['amount']);
        self::assertNull($record['lifecycle']['published_at']);
        self::assertSame([self::ORIGIN . '/images/thumb.jpg'], $record['media']['image_urls']);
        self::assertContains('invalid_json_ld', $record['metadata']['validation_warnings']);
    }

    public function testDeterministicReplayHasTheSameIdentityAndHash(): void
    {
        $first = $this->record();
        $second = $this->record();
        self::assertSame($first['source'], $second['source']);
        self::assertSame($first['metadata']['content_hash'], $second['metadata']['content_hash']);
        self::assertSame(ListingContract::hash($second), $second['metadata']['content_hash']);
    }

    private function record(?string $detail = null, ?string $index = null): array
    {
        $parser = new Parser();
        $contract = new ListingContract(self::SHARED . '/schemas/listing.schema.json');
        $terms = new Terms(self::SHARED . '/dictionaries/normalization.json');
        $history = [];
        $adapter = $this->adapter([$index ?? $this->fixture('index'), $detail ?? $this->fixture('detail')], $history);
        $card = iterator_to_array($adapter->discover(1))[0];
        $record = (new Mapper($contract, $terms))->map($adapter->detail($card), $card['url'], $this->source());
        $contract->validate($record);
        return $record;
    }

    private function adapter(array $responses, array &$history): Adapter
    {
        $source = $this->source();
        $source['request_delay_ms'] = 0;
        $handler = HandlerStack::create(new MockHandler(array_map(
            static fn (string $html): Response => new Response(200, ['Content-Type' => 'text/html; charset=UTF-8'], $html),
            $responses,
        )));
        $handler->push(Middleware::history($history));
        return new Adapter(new Parser(), new Transport(new Client(['handler' => $handler]), $source), $source);
    }

    private function source(): array
    {
        $registry = json_decode(file_get_contents(self::SHARED . '/source-configs/sources.json'), true, flags: JSON_THROW_ON_ERROR);
        return array_column($registry, null, 'code')['century21'];
    }

    private function fixture(string $name): string
    {
        return file_get_contents(self::SHARED . "/fixtures/century21/$name.html");
    }
}
