from dataclasses import dataclass

from pydantic import ValidationError

from estatewatch.sources.remax.models import ListingContent, SearchResponse


class ParseError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Listing:
    content: ListingContent
    fields: dict

    @property
    def external_id(self) -> str:
        return self.content.external_id


def parse_search(data: object) -> tuple[list[Listing], int]:
    if isinstance(data, dict) and "error" in data:
        raise ParseError("search_error_object")
    try:
        page = SearchResponse.model_validate(data)
    except ValidationError as failure:
        location = ".".join(map(str, failure.errors(include_input=False)[0]["loc"])) or "root"
        raise ParseError(f"invalid_search_schema:{location}") from failure

    listings = [
        Listing(hit.content, raw["content"])
        for hit, raw in zip(page.value, data["value"], strict=True)
    ]
    for listing in listings:
        item = listing.content
        if (
            (item.tenant, item.region, item.country, item.transaction) != (6, 1048, "TN", 261)
            or not item.is_viewable or item.on_hold or item.is_regional_office
        ):
            raise ParseError("search_record_outside_scope")
    return listings, page.total
