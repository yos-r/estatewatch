<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Century21;

use DateTimeImmutable;
use DateTimeZone;
use EstateWatch\Normalization\ListingContract;
use EstateWatch\Normalization\Terms;
use EstateWatch\Sources\ListingMapper;

final class Mapper implements ListingMapper
{
    public function __construct(
        private readonly ListingContract $contract,
        private readonly Terms $terms,
    ) {}

    public function map(array $data, string $url, array $source): array
    {
        $record = $this->contract->blank();
        $card = $data['card'];
        $structured = $data['structured'];
        $facts = $data['facts'];
        $warnings = $data['warnings'];
        $raw = [];
        $reference = $this->agree('reference', [$data['reference'], $card['reference']], $raw, $warnings);
        $record['source'] = ['code' => $source['code'], 'external_id' => $data['id'], 'reference' => $reference, 'url' => $url];
        $record['title'] = $data['title'];
        $record['description'] = $data['description'];
        $record['lifecycle']['status'] = 'active';
        foreach (['published' => 'published_at', 'updated' => 'source_updated_at'] as $key => $field) {
            $stamp = $this->asText($structured[$key] ?? null);
            $record['lifecycle'][$field] = $this->timestamp($stamp);
            if ($stamp !== null && $record['lifecycle'][$field] === null) {
                $raw[$field] = $stamp;
                $warnings[] = 'unverified_' . $field;
            }
        }

        $categories = [...($facts['type'] ?? []), $card['category']];
        $record['property_type'] = $this->agree('property_type', array_map($this->propertyType(...), $categories), $raw, $warnings);
        $unmapped = array_values(array_filter($categories, fn (?string $value): bool => $value !== null && $this->propertyType($value) === null));
        if ($unmapped !== []) {
            $raw['property_labels'] = $unmapped;
            $warnings[] = 'unmapped_property_type';
        }
        $titleTransaction = preg_match('/\b[àa]\s+(louer|vendre)\b/iu', $data['title'], $match)
            ? $this->terms->lookup('transaction_type', 'à ' . $match[1]) : null;
        $cardTransaction = $this->terms->lookup('transaction_type', $card['transaction']);
        if ($card['transaction'] !== null && $cardTransaction === null) {
            $raw['transaction_label'] = $card['transaction'];
            $warnings[] = 'unmapped_transaction_label';
        }
        // A generic title can say “à louer” for a more specific seasonal listing.
        if ($cardTransaction === 'short_term_rent' && $titleTransaction === 'rent') {
            $titleTransaction = null;
        }
        $record['transaction_type'] = $this->agree('transaction_type', [$cardTransaction, $titleTransaction], $raw, $warnings);
        $this->pricing($record, $data, $raw, $warnings);

        foreach (['locality' => 'locality', 'governorate' => 'region'] as $field => $metadata) {
            $value = $this->asText($structured[$metadata] ?? null);
            $record['location'][$field] = $this->terms->lookup('locations', $value) ?? $value;
        }
        $postCode = $this->asText($structured['postal_code'] ?? null);
        $record['location']['postal_code'] = $postCode !== null && preg_match('/^[0-9]{4}$/D', $postCode) ? $postCode : null;
        $record['location']['raw_location'] = $data['place'] ?? $card['place'];
        if ($record['location']['locality'] === null) {
            $record['location']['locality'] = $this->terms->lookup('locations', $record['location']['raw_location']);
        }

        $typologyValues = [$record['title'], $card['title'], ...($facts['pièces'] ?? [])];
        $record['composition']['typology'] = $this->agree('typology', array_map(Terms::typology(...), $typologyValues), $raw, $warnings);
        foreach (['rooms' => 'pièces', 'bedrooms' => 'chambres', 'bathrooms' => 'salles de bain',
            'living_rooms' => 'salons / séjour', 'suites' => 'suites parentales'] as $field => $label) {
            $evidence = [...($facts[$label] ?? []), ...($card['facts'][$label] ?? []), $structured[$field] ?? null];
            $counts = [];
            foreach ($evidence as $value) {
                if ($value === null) {
                    continue;
                }
                $number = $this->count($this->asText($value), $field === 'rooms');
                if ($number === null) {
                    $raw[$field . '_labels'][] = $this->asText($value);
                    $warnings[] = 'invalid_' . $field;
                } else {
                    $counts[] = $number;
                }
            }
            $record['composition'][$field] = $this->agree($field, $counts, $raw, $warnings);
        }
        foreach (['built_area_m2' => 'surface bâtie', 'living_area_m2' => 'surface habitable',
            'total_area_m2' => 'surface totale', 'land_area_m2' => 'surface du terrain'] as $field => $label) {
            $surfaces = $facts[$label] ?? [];
            $normalized = array_map(Terms::area(...), $surfaces);
            if (in_array(null, $normalized, true)) {
                $raw[$field . '_labels'] = $surfaces;
                $warnings[] = 'invalid_' . $field;
            }
            $record['dimensions'][$field] = $this->agree($field, $normalized, $raw, $warnings);
        }
        $surfaceEvidence = [...($facts['surface'] ?? []), ...($facts['superficie'] ?? []), ...($card['facts']['surface'] ?? [])];
        if ($surfaceEvidence !== [] || isset($structured['floor_size'])) {
            $raw['generic_surface'] = ['labels' => array_values(array_unique($surfaceEvidence)),
                'floor_size' => is_numeric($structured['floor_size'] ?? null) ? (string) $structured['floor_size'] : null, 'unit' => $this->asText($structured['floor_unit'] ?? null)];
            $warnings[] = 'unqualified_surface';
        }

        $agency = $data['agency'] ?? $card['agency'] ?? $this->asText($structured['agency'] ?? null);
        if ($agency !== null) {
            $record['advertiser']['type'] = 'agency';
            $record['advertiser']['name'] = $agency;
        }
        foreach ($data['amenities'] as $label) {
            $amenity = $this->terms->lookup('amenities', $label);
            if ($amenity !== null) {
                $record['amenities'][] = $amenity;
            }
        }
        $record['amenities'] = array_values(array_unique($record['amenities']));
        $record['media']['image_urls'] = $data['images'];
        $record['media']['cover_image_url'] = $data['images'][0] ?? null;
        $record['metadata']['extraction_strategy'] = $source['extraction_strategy'];
        $record['metadata']['worker_language'] = $source['worker_language'];
        $record['metadata']['scraper_version'] = $source['parser_version'];
        $record['metadata']['validation_warnings'] = array_values(array_unique($warnings));
        $record['metadata']['raw_attributes'] = (object) $raw;
        $record['metadata']['content_hash'] = ListingContract::hash($record);
        return $record;
    }

    private function pricing(array &$record, array $data, array &$raw, array &$warnings): void
    {
        $detail = $data['price'];
        $card = $data['card']['price'];
        $structured = $data['structured'];
        $asks = $data['asks_price'] || $data['card']['asks_price'];
        $detailAmount = Terms::money($detail['label']);
        $cardAmount = Terms::money($card['label']);
        $unitPrices = preg_match('~(?:/|\bpar\s+)\s*m(?:²|2)|\bm(?:²|2)\b~iu',
            implode(' ', [$detail['suffix'], $card['suffix'], $detail['label'], $card['label']]));
        $explicit = $this->terms->priceOnRequest($detail['label'] ?? $card['label']);
        $structuredPrice = $structured['price'] ?? null;
        // The observed JSON-LD prices were integers. Visible decimal strings are parsed without float arithmetic.
        $structuredAmount = ($structured['currency'] ?? null) === 'TND'
            ? Terms::plainMoney($this->asText($structuredPrice)) : null;
        if ($unitPrices || $structuredPrice !== null || $detail['label'] !== null || $card['label'] !== null || $asks) {
            $raw['price_evidence'] = ['detail' => $detail, 'card' => $card,
                'structured' => $this->asText($structuredPrice), 'asks_price' => $asks];
        }

        if ($unitPrices) {
            $warnings[] = 'unit_price_not_listing_total';
        } elseif ($explicit || ($detail['label'] === null && $asks && $structuredAmount === null)) {
            $record['pricing']['price_on_request'] = true;
            if ($cardAmount !== null || $structuredAmount !== null) {
                $warnings[] = 'conflicting_price_on_request';
            }
        } elseif ($detail['label'] !== null && ($detailAmount === null || $detailAmount === '0.000')) {
            $warnings[] = 'ambiguous_price_label';
        } else {
            $amount = $this->agree('price', [$detailAmount, $cardAmount, $structuredAmount], $raw, $warnings);
            if ($amount !== null && $amount !== '0.000') {
                $record['pricing']['amount'] = $amount;
                $record['pricing']['price_on_request'] = false;
                if ($asks) {
                    $warnings[] = 'price_inquiry_action_with_visible_amount';
                }
            }
        }
        if ($structuredPrice !== null && $structuredAmount === null) {
            $warnings[] = 'unverified_structured_price';
        }
        if ($record['pricing']['amount'] === null && $record['pricing']['price_on_request'] === null) {
            $warnings[] = 'missing_or_ambiguous_price';
        }
        if (in_array($record['transaction_type'], ['rent', 'short_term_rent'], true) && ($structured['price_unit'] ?? null) === 'MON') {
            $record['pricing']['rental_period'] = 'monthly';
        }
    }

    private function agree(string $field, array $values, array &$raw, array &$warnings): string|int|float|null
    {
        $known = array_values(array_unique(array_filter($values, static fn ($value): bool => $value !== null)));
        if (count($known) > 1) {
            $raw[$field . '_values'] = $known;
            $warnings[] = 'conflicting_' . $field;
            return null;
        }
        return $known[0] ?? null;
    }

    private function propertyType(?string $label): ?string
    {
        return $this->terms->lookup('property_type', match (Terms::key($label ?? '')) {
            'étage de villa' => 'villa',
            'terrain mixte' => 'terrain',
            default => $label,
        });
    }

    private function count(?string $value, bool $rooms): ?int
    {
        if ($value === null) {
            return null;
        }
        if ($rooms && preg_match('/(?:^|\s)([0-9]{1,6})\s+(?:pièces?|pcs\.)$/iuD', $value, $match)) {
            $value = $match[1];
        }
        return preg_match('/^[0-9]{1,6}$/D', $value) && (int) $value <= 100000 ? (int) $value : null;
    }

    private function asText(mixed $value): ?string
    {
        return is_string($value) || is_int($value) ? Terms::text((string) $value) : null;
    }

    private function timestamp(?string $value): ?string
    {
        if ($value === null || !preg_match('/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/D', $value)) {
            return null;
        }
        try {
            $date = new DateTimeImmutable($value);
            $errors = DateTimeImmutable::getLastErrors();
            return $errors === false ? $date->setTimezone(new DateTimeZone('UTC'))->format('Y-m-d\TH:i:s.u\Z') : null;
        } catch (\Exception) {
            return null;
        }
    }
}
