from collections import Counter


class Quality:
    def __init__(self, *, min_listings: int, max_missing_price_rate: float, max_duplicate_rate: float):
        self.minimum = min_listings
        self.max_missing_price_rate = max_missing_price_rate
        self.max_duplicate_rate = max_duplicate_rate
        self.missing = Counter()
        self.warned = 0
        self.unexplained_prices = 0

    def observe(self, record):
        fields = {
            "price": record["pricing"]["amount"], "property_type": record["property_type"],
            "locality": record["location"]["locality"], "external_id": record["source"]["external_id"],
        }
        self.missing.update(key for key, value in fields.items() if value is None)
        self.unexplained_prices += fields["price"] is None and not record["pricing"]["price_on_request"]
        self.warned += bool(record["metadata"]["validation_warnings"])

    def metrics(self, counts, *, had_inventory=False):
        warnings = []
        if counts["discovered"] == 0 and had_inventory:
            warnings.append("unexpected_empty")
        if counts["validated"] < self.minimum:
            warnings.append("low_listing_count")
        if counts["validated"] and self.unexplained_prices / counts["validated"] > self.max_missing_price_rate:
            warnings.append("high_missing_price_rate")
        if counts["discovered"] and counts["duplicates"] / counts["discovered"] > self.max_duplicate_rate:
            warnings.append("high_duplicate_rate")
        return {"missing_fields": dict(self.missing), "quality_warnings": warnings, "warned_listings": self.warned}
