import hashlib
import json
import unicodedata
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Literal, Self

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_serializer, model_validator

from estatewatch.config import SHARED
from estatewatch.normalization import absolute_url

_SIX_PLACES = {"latitude", "longitude", "total_area_m2", "living_area_m2", "land_area_m2", "built_area_m2"}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ListingSource(StrictModel):
    code: str
    external_id: str | None
    reference: str | None
    url: str


class Pricing(StrictModel):
    amount: Decimal | None = Field(ge=0, max_digits=16, decimal_places=3)
    currency: Literal["TND"]
    price_on_request: bool | None
    previous_amount: Decimal | None = Field(ge=0, max_digits=16, decimal_places=3)
    rental_period: str | None
    negotiable: bool | None

    @model_validator(mode="after")
    def validate_on_request(self) -> Self:
        if self.price_on_request and self.amount is not None:
            raise ValueError("on_request_price_has_amount")
        return self

    @field_serializer("amount", "previous_amount")
    def serialize_money(self, value: Decimal | None) -> str | None:
        return format(value, ".3f") if value is not None else None


class Listing(StrictModel):
    source: ListingSource
    title: str = Field(min_length=1, max_length=500)
    description: str | None
    transaction_type: str | None
    property_type: str | None
    property_subtype: str | None
    usage_type: str | None
    pricing: Pricing
    location: dict[str, JsonValue]
    dimensions: dict[str, JsonValue]
    composition: dict[str, JsonValue]
    characteristics: dict[str, JsonValue]
    amenities: list[str]
    media: dict[str, JsonValue]
    advertiser: dict[str, JsonValue]
    lifecycle: dict[str, JsonValue]
    metadata: dict[str, JsonValue]


def _defaults(node: dict) -> JsonValue:
    if "properties" in node:
        return {name: _defaults(field) for name, field in node["properties"].items()}
    return deepcopy(node["default"])


class ContractError(ValueError):
    pass


class ListingContract:
    def __init__(self) -> None:
        self.schema = json.loads((SHARED / "schemas/listing.schema.json").read_text(encoding="utf-8"))
        self.validator = Draft202012Validator(self.schema, format_checker=Draft202012Validator.FORMAT_CHECKER)

    def blank(self) -> dict:
        return _defaults(self.schema)

    def validate(self, record: dict) -> None:
        problem = next(self.validator.iter_errors(record), None)
        if problem:
            raise ContractError("schema:" + ".".join(map(str, problem.absolute_path)))
        if not all((record["source"]["code"], record["source"]["url"], (record["title"] or "").strip())):
            raise ContractError("missing_source_or_title")
        identity_key(record["source"])

    def serialize(self, record: dict) -> dict:
        result = Listing.model_validate(record).model_dump(mode="json")
        self.validate(result)
        result["metadata"]["content_hash"] = content_hash(result)
        return result


def compact_json(value: JsonValue) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


def _canonical(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        result = {}
        for name, item in value.items():
            if name in _SIX_PLACES and item is not None:
                with localcontext() as context:
                    context.prec = 330  # Supports even very large finite JSON numbers.
                    rounded = Decimal(str(item)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
                result[name] = format(abs(rounded) if rounded.is_zero() else rounded, ".6f")
            else:
                result[name] = _canonical(item)
        return result
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    return _nfc(value) if isinstance(value, str) else value


def content_hash(record: dict) -> str:
    payload = {name: value for name, value in record.items() if name not in {"metadata", "lifecycle"}}
    payload["amenities"] = sorted({_nfc(value) for value in payload["amenities"]})
    media = payload["media"]
    payload["media"] = {**media, "image_urls": sorted({_nfc(url) for url in media["image_urls"]})}
    return hashlib.sha256(compact_json(_canonical(payload)).encode()).hexdigest()


def identity_key(source: dict) -> str:
    url = absolute_url("", source["url"])
    if url is None:
        raise ContractError("invalid_identity_url")
    if source["external_id"] is not None:
        if not source["external_id"].strip():
            raise ContractError("invalid_external_identity")
        return "id:" + source["external_id"]
    return "url:" + hashlib.sha256(url.encode()).hexdigest()
