"""Map fictional observations through the shared contract and dictionaries."""
import re

from estatewatch.normalization import key, money, typology
from estatewatch.sources.mubawab.parser import ParseError


class Mapper:
    def __init__(self, contract, terms, source):
        self.contract, self.terms, self.source = contract, terms, source

    def map(self, card, detail):
        fields = detail.fields
        row = self.contract.blank()
        raw = row["metadata"]["raw_attributes"]
        warnings = row["metadata"]["validation_warnings"]
        transaction = self.terms.lookup("transaction_type", fields.get("transaction"))
        if transaction != "sale":
            raise ParseError("detail_sale_scope_unconfirmed")
        row["source"].update(code=self.source.code, external_id=card.external_id,
                             url=card.url, reference=fields.get("reference"))
        row["title"] = fields.get("title") or card.title
        row["description"] = fields.get("description")
        row["transaction_type"] = transaction
        row["property_type"] = self.terms.lookup("property_type", fields.get("category"))
        if fields.get("category") and row["property_type"] is None:
            raw["property_category"] = fields["category"]
            warnings.append("unmapped_property_category")

        prices = [label for label in (fields.get("price"), card.price) if label]
        values = {money(label) for label in prices}
        if prices:
            if all(key(label) in self.terms.on_request for label in prices):
                row["pricing"]["price_on_request"] = True
            elif None not in values and len(values) == 1:
                row["pricing"].update(amount=values.pop(), price_on_request=False)
            else:
                raw["price"] = prices
                warnings.append("ambiguous_price")

        if location := fields.get("raw_location"):
            row["location"]["raw_location"] = location
        if locality := fields.get("locality"):
            row["location"].update(raw_location=locality,
                                   locality=self.terms.lookup("locations", locality) or locality)
        if "surface" in fields:
            raw["surface"] = fields["surface"]
            warnings.append("unqualified_surface")
        row["composition"]["typology"] = typology(row["title"])
        for name in ("rooms", "bedrooms", "bathrooms"):
            if (label := fields.get(name)) is not None:
                if re.fullmatch(r"[0-9]{1,5}", label):
                    row["composition"][name] = int(label)
                else:
                    raw[name] = label
                    warnings.append(f"invalid_{name}")
        row["amenities"] = sorted({code for label in detail.amenities
                                   if (code := self.terms.lookup("amenities", label))})
        media = list(detail.images) or ([card.image] if card.image else [])
        row["media"].update(image_urls=media, cover_image_url=media[0] if media else None)
        row["lifecycle"]["status"] = "active"
        if card.promoted:
            raw["promoted"] = True
        row["metadata"].update(worker_language=self.source.worker_language,
                               scraper_version=self.source.parser_version,
                               extraction_strategy=self.source.extraction_strategy)
        return self.contract.serialize(row)
