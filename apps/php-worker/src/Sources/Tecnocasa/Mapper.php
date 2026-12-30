<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Tecnocasa;

use EstateWatch\Normalization\{ListingContract, Terms};
use EstateWatch\Sources\ListingMapper;

final class Mapper implements ListingMapper
{
    public function __construct(private readonly ListingContract $contract, private readonly Terms $terms) {}

    public function map(array $data, string $url, array $source): array
    {
        $card = $data['card'];
        $features = $data['features'];
        $record = $this->contract->blank();
        $warnings = [];
        $raw = array_intersect_key($features, array_flip(['catégorie', 'libre', 'étage', 'etage', 'chauffage']));
        $reference = $this->agree('reference', $features['ref'] ?? [], $raw, $warnings);
        if ($reference !== null && $reference !== $card['id']) {
            $warnings[] = 'reference_differs_from_url_id';
        }
        $record['source'] = ['code' => $source['code'], 'external_id' => $card['id'], 'reference' => $reference, 'url' => $url];
        $record['title'] = Terms::redactContacts($data['title']);
        $record['description'] = $data['description'];
        $record['transaction_type'] = $this->terms->lookup('transaction_type', 'vente');
        $record['property_type'] = $this->terms->lookup('property_type', str_replace('-', ' ', $card['category']));
        if ($record['property_type'] === null) {
            $raw['property_category'] = $card['category'];
            $warnings[] = 'unmapped_property_type';
        }
        $record['location']['raw_location'] = Terms::redactContacts($data['location'] ?? $card['location']);
        $locality = preg_split('/\s+-\s+|,\s*/u', $record['location']['raw_location'] ?? '', 2)[0];
        $record['location']['locality'] = $this->terms->lookup('locations', Terms::text($locality)) ?? Terms::text($locality);
        $record['composition']['typology'] = $this->agree('typology',
            [Terms::typology($data['title']), Terms::typology($card['title'])], $raw, $warnings);
        $record['composition']['rooms'] = $this->agree('rooms',
            [$this->rooms($data['rooms']), $this->rooms($card['rooms'])], $raw, $warnings);
        $floor = $this->agree('floor_label', [...($features['étage'] ?? []), ...($features['etage'] ?? [])], $raw, $warnings);
        if (preg_match('/^(-?[0-9]{1,3})(?:\s+\([^)]*\))?$/D', $floor ?? '', $match) && (int) $match[1] >= -100) {
            $record['composition']['floor'] = (int) $match[1];
        }
        if (in_array('oui', array_map(Terms::key(...), $features['ascenseur'] ?? []), true)) {
            $record['amenities'][] = $this->terms->lookup('amenities', 'ascenseur');
        }
        if (count(preg_grep('/^centrale\b/iu', $features['chauffage'] ?? [])) === 1 && count($features['chauffage']) === 1) {
            $record['amenities'][] = $this->terms->lookup('amenities', 'chauffage central');
        }

        $areas = array_values(array_unique(array_filter([$data['area'], $card['area']])));
        if ($areas !== []) {
            $raw['generic_surface'] = $areas;
            $warnings[] = count($areas) > 1 ? 'conflicting_generic_surface' : 'unqualified_surface';
        }
        foreach (['living_area_m2' => 'habitable', 'total_area_m2' => 'totale', 'built_area_m2' => 'bâtie'] as $field => $label) {
            preg_match_all('/\b(?:surface|superficie)\s+' . $label . '\s+(?:de\s+)?([0-9]+(?:[,.][0-9]+)?\s*m²)/iu',
                $data['description'] ?? '', $values);
            $record['dimensions'][$field] = $this->agree($field, array_map(Terms::area(...), $values[1]), $raw, $warnings);
        }
        if (isset($features['année de construction'])) {
            $raw['année de construction'] = $features['année de construction'];
            $year = $this->agree('construction_year', $features['année de construction'], $raw, $warnings);
            if ($record['property_type'] !== 'land' && preg_match('/^[12][0-9]{3}$/D', $year ?? '') && (int) $year <= 2200) {
                $record['characteristics']['construction_year'] = (int) $year;
            }
        }
        $this->pricing($record, $data, $card, $raw, $warnings);
        if ($data['agency'] !== null) {
            $record['advertiser']['type'] = 'agency';
            $record['advertiser']['name'] = Terms::redactContacts($data['agency']);
        }
        $record['media']['image_urls'] = $data['images'];
        $record['media']['cover_image_url'] = $data['images'][0] ?? null;
        $record['lifecycle']['status'] = 'active';
        $record['metadata']['extraction_strategy'] = $source['extraction_strategy'];
        $record['metadata']['worker_language'] = $source['worker_language'];
        $record['metadata']['scraper_version'] = $source['parser_version'];
        $record['metadata']['raw_attributes'] = (object) $raw;
        $record['metadata']['validation_warnings'] = array_values(array_unique($warnings));
        $record['metadata']['content_hash'] = ListingContract::hash($record);
        return $record;
    }

    private function pricing(array &$record, array $data, array $card, array &$raw, array &$warnings): void
    {
        $labels = array_values(array_unique(array_filter([$data['price'], $card['price']])));
        $amounts = array_map($this->dinarAmount(...), $labels);
        $asks = array_map($this->terms->priceOnRequest(...), $labels);
        if ($labels !== [] && !in_array(null, $asks, true)) {
            $record['pricing']['price_on_request'] = true;
        } elseif ($labels !== [] && !in_array(null, $amounts, true) && count(array_unique($amounts)) === 1) {
            $record['pricing']['amount'] = $amounts[0];
            $record['pricing']['price_on_request'] = false;
        } else {
            $raw['price_labels'] = $labels;
            $warnings[] = 'missing_or_ambiguous_price';
        }
        if ($data['previous_price'] !== null) {
            $previous = $this->dinarAmount($data['previous_price']);
            if ($previous === null) {
                $raw['previous_price_label'] = $data['previous_price'];
                $warnings[] = 'ambiguous_previous_price';
            }
            $record['pricing']['previous_amount'] = $previous;
        }
    }

    private function dinarAmount(string $label): ?string
    {
        $amount = preg_match('/\s(?:DT|TND)$/iuD', $label) ? Terms::money($label) : null;
        return $amount === '0.000' ? null : $amount;
    }

    private function rooms(?string $label): ?int
    {
        return preg_match('/^([1-9][0-9]{0,4})\s+pièces?$/iuD', $label ?? '', $matches) ? (int) $matches[1] : null;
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
}
