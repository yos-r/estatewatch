import re
from datetime import UTC, datetime
from decimal import Decimal
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup

from estatewatch.config import Source
from estatewatch.contracts import ListingContract
from estatewatch.normalization import Terms, absolute_url, text, typology
from estatewatch.sources.remax.parser import Listing, ParseError

_CONTACT = re.compile(r"(?:https?://\S+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\w)\+?(?:\d[ .()-]?){8,15}(?!\w))", re.I)
_FEATURES = {
    "Balcony": "balcon",
    "Lift/Elevator": "ascenseur",
    "Central Air": "climatisation",
    "Split Air Conditioning": "climatisation",
    "24/7 Security": "sécurité",
    "Security -  System": "sécurité",
    "Security - Surveillance": "sécurité",
    "Storage Room": "débarras",
    "Walk-In Closet": "dressing",
    "Double Glass Window": "double vitrage",
    "View - Open": "vue dégagée",
}


def _label(value: object) -> str | None:
    return text(value) if isinstance(value, str) else None


def _description(value: str) -> str | None:
    soup = BeautifulSoup(value, "lxml")
    for node in soup.select("script, style, a[href^='tel:'], a[href^='mailto:'], a[href*='wa.me/']"):
        node.decompose()
    return text(_CONTACT.sub("[contact removed]", soup.get_text(" ", strip=True)))


def _translations(value: object) -> dict[str, str]:
    if not isinstance(value, list):
        return {}
    return {
        item["DescriptionTypeUID"]: label
        for item in value
        if isinstance(item, dict) and item.get("LanguageCode") == "fr-TN"
        and isinstance(item.get("DescriptionTypeUID"), str)
        and (label := _label(item.get("Description")))
    }


def _public_amount(value: object) -> Decimal | None:
    if type(value) not in (int, Decimal):
        return None
    number = Decimal(value)
    if not number.is_finite() or not Decimal("0.001") <= number <= Decimal("9999999999999.999"):
        return None
    amount = number.quantize(Decimal("0.001"))
    return amount if amount == number else None


def _listing_url(listing: Listing, base: str) -> str:
    origin = urlsplit(base)
    for link in listing.content.links:
        if link.language != "fr-TN":
            continue
        url = absolute_url(base, link.path)
        if url:
            candidate = urlsplit(url)
            if (candidate.scheme, candidate.netloc) == (origin.scheme, origin.netloc) and candidate.path.startswith("/fr-tn/"):
                return url
    raise ParseError("missing_public_french_short_link")


class Mapper:
    def __init__(self, contract: ListingContract, terms: Terms, source: Source) -> None:
        self.contract = contract
        self.terms = terms
        self.source = source

    def map(self, listing: Listing) -> dict:
        fields = listing.fields
        record = self.contract.blank()
        raw = record["metadata"]["raw_attributes"]
        warnings = record["metadata"]["validation_warnings"]

        url = _listing_url(listing, self.source.base_url)
        descriptions = _translations(fields.get("ListingDescriptions"))
        title = descriptions.get("1113")
        public_title = _description(title) if title else None
        if not public_title:
            raise ParseError("missing_french_listing_title")

        record["source"].update(
            code=self.source.code, external_id=listing.external_id, url=url,
            reference=_label(fields.get("ListingReference")) or _label(fields.get("MLSID")),
        )
        record["title"] = public_title
        if description := descriptions.get("629"):
            record["description"] = _description(description)

        parts = unquote(urlsplit(url).path).strip("/").split("/")
        if len(parts) == 6 and parts[1] == "biens":
            category = parts[2].replace("-", " ")
            record["property_type"] = self.terms.lookup("property_type", category)
            if not record["property_type"]:
                raw["property_slug"] = category
                warnings.append("unmapped_property_slug")
            if self.terms.lookup("transaction_type", parts[3]) == "sale":
                record["transaction_type"] = "sale"
        if record["transaction_type"] is None:
            raw["transaction_type_uid"] = listing.content.transaction
            warnings.append("unconfirmed_transaction_slug")

        price = fields.get("ListingPrice")
        currency = fields.get("ListingCurrency")
        if fields.get("HidePricePublic") is False and price is not None:
            amount = _public_amount(price)
            if currency == "TND" and amount is not None:
                record["pricing"].update(amount=amount, price_on_request=False)
            else:
                raw["price_currency"] = _label(currency)
                warnings.append("unmapped_public_price")

        location = record["location"]
        for key, field in (("governorate", "Province"), ("locality", "City")):
            value = _label(fields.get(field))
            location[key] = self.terms.lookup("locations", value) or value
        location["raw_location"] = ", ".join(
            value for value in (location["locality"], location["governorate"]) if value
        ) or None

        record["composition"]["typology"] = typology(public_title)
        for key, field in (
            ("rooms", "TotalNumOfRooms"), ("bedrooms", "NumberOfBedrooms"),
            ("bathrooms", "NumberOfBathrooms"), ("total_floors", "NumberOfFloors"),
            ("parking_spaces", "ParkingSpaces"),
        ):
            value = fields.get(field)
            if type(value) is int and 0 < value <= 100_000:
                record["composition"][key] = value
            elif value is not None:
                warnings.append(f"unconfirmed_{key}")

        for field in ("TotalArea", "LivingArea", "BuiltArea", "LotSize", "LotSize2"):
            value = fields.get(field)
            if type(value) in (int, Decimal):
                raw[field] = str(value)
        if any(field in raw for field in ("TotalArea", "LivingArea", "BuiltArea", "LotSize", "LotSize2")):
            warnings.append("unverified_area_units")

        features = fields.get("ListingFeatures")
        if isinstance(features, list):
            names = {
                name.removeprefix("PropertyFeatures_")
                for feature in features if isinstance(feature, dict)
                and (name := _label(feature.get("FeatureName")))
            }
            record["amenities"] = sorted({
                code for name in names if (code := self.terms.lookup("amenities", _FEATURES.get(name)))
            })
            if "Residential" in names:
                record["usage_type"] = "residential"
            if "New Building" in names:
                record["characteristics"]["condition"] = "new"
        elif features is not None:
            warnings.append("unexpected_listing_features")

        year = _label(fields.get("YearBuilt"))
        if year and re.fullmatch(r"[0-9]{4}", year) and 1000 <= int(year) <= 2200:
            record["characteristics"]["construction_year"] = int(year)

        updated = fields.get("LastUpdatedOnWeb")
        if type(updated) is int and 0 < updated <= 253402300799:
            record["lifecycle"]["source_updated_at"] = datetime.fromtimestamp(updated, UTC).isoformat().replace("+00:00", "Z")
        elif updated is not None:
            warnings.append("invalid_source_updated_at")

        record["metadata"].update(
            extraction_strategy=self.source.extraction_strategy,
            worker_language=self.source.worker_language,
            scraper_version=self.source.parser_version,
        )
        return self.contract.serialize(record)
