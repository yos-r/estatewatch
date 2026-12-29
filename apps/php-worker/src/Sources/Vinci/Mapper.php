<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Vinci;

use EstateWatch\Normalization\ListingContract;
use EstateWatch\Normalization\Terms;
use GuzzleHttp\Psr7\Uri;
use GuzzleHttp\Psr7\UriResolver;

final class Mapper
{
    public function __construct(private readonly ListingContract $contract, private readonly Terms $terms) {}

    public function map(array $data, string $url, array $source): array
    {
        $record = $this->contract->blank();
        $record['source'] = [
            'code' => $source['code'],
            'external_id' => $data['id'],
            'reference' => Terms::text($data['reference'] ?? null),
            'url' => $url,
        ];
        $record['title'] = Terms::text($data['title']);
        $description = Terms::text($data['description'] ?? null);
        $record['description'] = $description === null ? null : preg_replace(
            '/[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)(?:\+216[ .-]*)?[24579]\d(?:[ .-]*\d{2}){3}(?!\d)/iu',
            '[contact removed]',
            $description
        );
        $raw = array_intersect_key($data, array_flip([
            'property_type', 'usage', 'property_category', 'floor_number', 'surface', 'superficie_terrain',
            'rooms', 'bathrooms', 'washrooms', 'salon', 'suite', 'parking_spots', 'is_furnished',
            'price_final', 'discounted_price', 'price_discount', 'amenities', 'created_at', 'updated_at', 'vocation',
        ]));
        $warnings = [];
        foreach (['property_type' => 'property_type', 'transaction_type' => 'usage'] as $target => $key) {
            $record[$target] = $this->terms->lookup($target, $data[$key] ?? null);
            if ($record[$target] === null && Terms::text($data[$key] ?? null) !== null) {
                $warnings[] = 'unmapped_' . $key;
            }
        }

        $price = $data['price_final'] ?? null;
        $onRequest = $this->terms->priceOnRequest($price);
        $record['pricing']['price_on_request'] = $onRequest;
        $amount = $onRequest ? null : Terms::plainMoney($price);
        if ($onRequest === null && ($amount === null || $amount === '0.000')) {
            $warnings[] = 'missing_or_ambiguous_price';
            $amount = null;
        }
        $record['pricing']['amount'] = $amount;
        if (isset($data['discounted_price']) && Terms::plainMoney($data['discounted_price']) !== $amount) {
            $warnings[] = 'multiple_source_price_values';
        }

        $city = Terms::text($data['city'] ?? null);
        $record['location']['raw_location'] = $city;
        $parts = $city === null ? [] : explode(' - ', $city, 2);
        if (isset($parts[1])) {
            $record['location']['locality'] = $this->terms->lookup('locations', $parts[1]) ?? Terms::text($parts[1]);
        }
        $record['location']['address'] = Terms::text($data['address'] ?? null);
        $postalCode = $data['zip_code'] ?? '';
        $record['location']['postal_code'] = preg_match('/^\d{4}$/D', $postalCode) ? $postalCode : null;
        foreach (['latitude' => 90, 'longitude' => 180] as $key => $max) {
            $coordinate = $data[$key] ?? null;
            if (is_numeric($coordinate) && abs((float) $coordinate) <= $max) {
                $record['location'][$key] = round((float) $coordinate, 6);
            }
        }

        $landArea = Terms::area($data['superficie_terrain'] ?? null);
        if ($landArea !== null && preg_match('/terrain de (\d+(?:[.,]\d+)?)\s*m[²2]/iu', $description ?? '', $match)
            && Terms::area($match[1]) !== $landArea) {
            $raw['description_land_area'] = $match[1];
            $warnings[] = 'conflicting_land_area';
            $landArea = null;
        }
        $record['dimensions']['land_area_m2'] = $landArea;
        if (Terms::area($data['surface'] ?? null) !== null) {
            $warnings[] = 'unspecified_surface_kind';
        }

        $typology = Terms::typology($record['title']);
        $record['composition']['typology'] = $typology;
        foreach (['bedrooms' => 'rooms', 'bathrooms' => 'bathrooms', 'living_rooms' => 'salon',
            'suites' => 'suite', 'parking_spaces' => 'parking_spots', 'floor' => 'floor_number'] as $target => $key) {
            $value = $data[$key] ?? '';
            if (is_string($value) && preg_match($target === 'floor' ? '/^-?\d{1,3}$/D' : '/^\d{1,5}$/D', $value)) {
                $record['composition'][$target] = (int) $value;
            }
        }
        if ($typology !== null && $record['composition']['bedrooms'] !== null
            && $record['composition']['bedrooms'] !== (int) substr($typology, 2)) {
            $warnings[] = 'conflicting_bedroom_count';
            $record['composition']['bedrooms'] = null;
        }
        $record['characteristics']['furnished'] = is_bool($data['is_furnished'] ?? null) ? $data['is_furnished'] : null;
        foreach ($data['amenities'] ?? [] as $label) {
            $amenity = $this->terms->lookup('amenities', $label);
            if ($amenity !== null) {
                $record['amenities'][] = $amenity;
            } else {
                $warnings[] = 'unmapped_amenity';
            }
        }
        $record['amenities'] = array_values(array_unique($record['amenities']));
        foreach ($data['images'] ?? [] as $image) {
            if (!is_string($image) || trim($image) === '') {
                continue;
            }
            $uri = UriResolver::resolve(new Uri('https://api.vincigroup.io/'), new Uri($image));
            if (in_array($uri->getScheme(), ['http', 'https'], true) && $uri->getHost() !== '' && $uri->getUserInfo() === '') {
                $record['media']['image_urls'][] = (string) $uri->withFragment('');
            }
        }
        $record['media']['image_urls'] = array_values(array_unique($record['media']['image_urls']));
        $record['media']['cover_image_url'] = $record['media']['image_urls'][0] ?? null;
        $record['advertiser']['name'] = 'VINCI Real Estate';
        $record['advertiser']['type'] = 'agency';
        if (isset($data['created_at']) || isset($data['updated_at'])) {
            $warnings[] = 'source_timestamp_timezone_unverified';
        }
        $record['metadata']['extraction_strategy'] = $source['extraction_strategy'];
        $record['metadata']['worker_language'] = $source['worker_language'];
        $record['metadata']['scraper_version'] = $source['parser_version'];
        $record['metadata']['raw_attributes'] = (object) $raw;
        $record['metadata']['validation_warnings'] = array_values(array_unique($warnings));
        $record['metadata']['content_hash'] = ListingContract::hash($record);
        return $record;
    }
}
