import re
from datetime import UTC, datetime
from decimal import Decimal

from estatewatch.config import Source
from estatewatch.contracts import ListingContract
from estatewatch.normalization import Terms, absolute_url, area, key, money, plain_money, typology
from estatewatch.sources.immoland.parser import Card, Detail


def _object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _count(value: object, minimum: int = 0, maximum: int = 100_000) -> int | None:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,6}", value):
        number = int(value)
    else:
        return None
    return number if minimum <= number <= maximum else None


def _structured_price(offer: dict) -> Decimal | None:
    value = offer.get("price")
    if offer.get("priceCurrency") != "TND" or type(value) not in (str, int, Decimal):
        return None
    return plain_money(str(value))


def _posted(value: str) -> str | None:
    try:
        date = datetime.fromisoformat(value)
        return date.astimezone(UTC).isoformat().replace("+00:00", "Z") if date.tzinfo else None
    except (ValueError, OverflowError):
        return None


class Mapper:
    def __init__(self, contract: ListingContract, terms: Terms, source: Source) -> None:
        self.contract = contract
        self.terms = terms
        self.source = source

    def map(self, card: Card, detail: Detail) -> dict:
        record = self.contract.blank()
        raw = record["metadata"]["raw_attributes"]
        warnings = list(detail.warnings)

        def ambiguous(name: str, value: object, warning: str) -> None:
            raw[name] = value
            warnings.append(warning)

        def reconcile(name: str, *values):
            present = [value for value in values if value is not None]
            if any(value != present[0] for value in present[1:]):
                ambiguous(name, present, f"conflicting_{name}")
                return None
            return present[0] if present else None

        record["source"].update(
            code=self.source.code, external_id=card.external_id,
            reference=reconcile("reference", detail.reference, card.reference), url=card.url,
        )
        record["title"] = detail.title
        record["description"] = detail.description
        transaction = detail.transaction or card.transaction
        record["transaction_type"] = reconcile(
            "transaction_type", self.terms.lookup("transaction_type", detail.transaction),
            self.terms.lookup("transaction_type", card.transaction),
        )
        if transaction and self.terms.lookup("transaction_type", transaction) is None:
            ambiguous("transaction_label", transaction, "unmapped_transaction")
        category = self.terms.lookup("property_type", detail.category)
        if category is None and detail.category and "/" in detail.category and detail.title:
            alternatives = [key(part) for part in detail.category.split("/")]
            title = key(detail.title)
            match = next((part for part in alternatives if title == part or title.startswith(part + " ")), None)
            category = self.terms.lookup("property_type", match)
        record["property_type"] = category
        if detail.category and category is None:
            ambiguous("property_category", detail.category, "unmapped_property_category")

        offer = _object(detail.structured.get("offers"))
        offer_price = _structured_price(offer)
        price_label = detail.price or card.price
        display_price, card_price = money(detail.price), money(card.price)
        on_request = bool(price_label and key(price_label) in self.terms.on_request)
        prices = [value for value in (display_price, card_price, offer_price) if value is not None]
        if (on_request and prices) or len(set(prices)) > 1 or (detail.price and not on_request and display_price is None):
            ambiguous(
                "price", {"detail": detail.price, "card": card.price,
                          "structured": str(offer["price"]) if "price" in offer else None},
                "ambiguous_price",
            )
            on_request = False
        elif prices and (not price_label or display_price is not None or card_price is not None):
            record["pricing"]["amount"] = prices[0]
            record["pricing"]["price_on_request"] = False
        elif price_label and not on_request:
            ambiguous("price", price_label, "ambiguous_price")
        if on_request:
            record["pricing"]["price_on_request"] = True

        location = {**card.location, **detail.location}
        record["location"]["raw_location"] = ", ".join(location.values()) or None
        for name, label in location.items():
            record["location"][name] = self.terms.lookup("locations", label) or label

        entity = _object(detail.structured.get("mainEntity"))
        size = _object(entity.get("floorSize"))
        if detail.facts.get("surface") or card.surface or "value" in size:
            ambiguous("surface", {
                "detail": detail.facts.get("surface"), "card": card.surface,
                "structured_value": str(size["value"]) if "value" in size else None,
                "structured_unit": size.get("unitCode"),
            }, "unqualified_surface")
        for field, label in {
            "total_area_m2": "surface totale", "living_area_m2": "surface habitable",
            "land_area_m2": "surface du terrain", "built_area_m2": "surface bâtie",
        }.items():
            value = detail.facts.get(label)
            if value:
                record["dimensions"][field] = area(value)
                if record["dimensions"][field] is None:
                    ambiguous(field, value, f"invalid_{field}")

        record["composition"]["typology"] = typology(detail.title)
        bedroom_values = (detail.facts.get("chambres"), card.bedrooms, entity.get("numberOfBedrooms"))
        if any(value is not None and _count(value) is None for value in bedroom_values):
            ambiguous("bedroom_labels", [str(value) for value in bedroom_values if value is not None],
                      "invalid_bedroom_count")
        record["composition"]["bedrooms"] = reconcile("bedrooms", *map(_count, bedroom_values))
        bedrooms = record["composition"]["bedrooms"]
        type_label = record["composition"]["typology"]
        if bedrooms is not None and type_label and bedrooms != int(type_label[2:]):
            ambiguous("title_vs_bedrooms", {"typology": type_label, "bedrooms": bedrooms}, "conflicting_bedrooms")
            record["composition"]["bedrooms"] = None
        structured_baths = entity.get("numberOfBathroomsTotal")
        if structured_baths is not None and _count(structured_baths, 1) is None:
            ambiguous("structured_bathrooms", str(structured_baths), "unverified_bathroom_count")
        visible_baths = detail.facts.get("salles de bain")
        if visible_baths is not None and _count(visible_baths) is None:
            ambiguous("bathroom_label", visible_baths, "invalid_bathroom_count")
        record["composition"]["bathrooms"] = reconcile(
            "bathrooms", _count(visible_baths), _count(structured_baths, 1),
        )
        floor = detail.facts.get("étage")
        record["composition"]["floor"] = _count(floor, -100, 1000)
        if floor is not None and record["composition"]["floor"] is None:
            ambiguous("floor", floor, "invalid_floor")

        record["amenities"] = sorted({
            code for label in detail.amenity_labels if (code := self.terms.lookup("amenities", label))
        })
        raw_images = detail.structured.get("image")
        if isinstance(raw_images, str):
            raw_images = [raw_images]
        images = detail.images or [
            url for image in (raw_images if isinstance(raw_images, list) else [])
            if isinstance(image, str) and (url := absolute_url(card.url, image))
        ] or ([card.image] if card.image else [])
        record["media"]["image_urls"] = list(dict.fromkeys(images))
        record["media"]["cover_image_url"] = images[0] if images else None

        date_posted = detail.structured.get("datePosted")
        if isinstance(date_posted, str) and date_posted:
            record["lifecycle"]["published_at"] = _posted(date_posted)
            if record["lifecycle"]["published_at"] is None:
                ambiguous("date_posted", date_posted, "unverified_publication_timezone")
        record["lifecycle"]["status"] = "active"
        record["metadata"].update(
            worker_language=self.source.worker_language, scraper_version=self.source.parser_version,
            extraction_strategy=self.source.extraction_strategy, validation_warnings=list(dict.fromkeys(warnings)),
        )
        return self.contract.serialize(record)
