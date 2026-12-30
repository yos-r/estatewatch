from dataclasses import dataclass

from pydantic import ValidationError

from estatewatch.sources.remax.models import ListingContent, SearchEnvelope, SearchHit


class ParseError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Listing:
    content: ListingContent
    fields: dict

    @property
    def external_id(self) -> str:
        return self.content.external_id


def parse_search(data: object, *, on_reject=None) -> tuple[list[Listing], int]:
    if isinstance(data, dict) and "error" in data:
        raise ParseError("search_error_object")
    try:
        page = SearchEnvelope.model_validate(data)
    except ValidationError as failure:
        location = ".".join(map(str, failure.errors(include_input=False)[0]["loc"])) or "root"
        raise ParseError(f"invalid_search_schema:{location}") from failure

    listings = []
    for index, raw in enumerate(page.value):
        try:
            hit = SearchHit.model_validate(raw)
        except ValidationError as failure:
            location = ".".join(map(str, failure.errors(include_input=False)[0]["loc"]))
            diagnostic = f"invalid_search_schema:value.{index}" + (f".{location}" if location else "")
            if on_reject is None:
                raise ParseError(diagnostic) from failure
            on_reject(diagnostic)
            continue
        item = hit.content
        if (
            (item.tenant, item.region, item.country, item.transaction) != (6, 1048, "TN", 261)
            or not item.is_viewable or item.on_hold or item.is_regional_office
        ):
            raise ParseError("search_record_outside_scope")
        listings.append(Listing(item, raw["content"]))
    return listings, page.total
