<?php

declare(strict_types=1);

namespace EstateWatch\Normalization;

final class Quality
{
    private array $missing = [];
    private int $warned = 0;
    private int $unexplainedPrices = 0;

    public function __construct(private readonly array $thresholds) {}

    public function observe(array $record): void
    {
        $fields = ['price' => $record['pricing']['amount'], 'property_type' => $record['property_type'],
            'locality' => $record['location']['locality'], 'external_id' => $record['source']['external_id']];
        foreach ($fields as $key => $value) {
            if ($value === null) {
                $this->missing[$key] = ($this->missing[$key] ?? 0) + 1;
            }
        }
        $this->unexplainedPrices += (int) ($fields['price'] === null && !$record['pricing']['price_on_request']);
        $this->warned += (int) ($record['metadata']['validation_warnings'] !== []);
    }

    public function metrics(array $counts, bool $hadInventory): array
    {
        $warnings = [];
        if ($counts['discovered'] === 0 && $hadInventory) {
            $warnings[] = 'unexpected_empty';
        }
        if ($counts['validated'] < ($this->thresholds['min_listings'] ?? 0)) {
            $warnings[] = 'low_listing_count';
        }
        if ($counts['validated'] && $this->unexplainedPrices / $counts['validated'] > ($this->thresholds['max_missing_price_rate'] ?? 0.8)) {
            $warnings[] = 'high_missing_price_rate';
        }
        if ($counts['discovered'] && $counts['duplicates'] / $counts['discovered'] > ($this->thresholds['max_duplicate_rate'] ?? 0.5)) {
            $warnings[] = 'high_duplicate_rate';
        }
        return ['missing_fields' => (object) $this->missing, 'quality_warnings' => $warnings, 'warned_listings' => $this->warned];
    }
}
