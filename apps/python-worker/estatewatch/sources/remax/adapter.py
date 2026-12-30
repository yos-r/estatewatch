from collections.abc import Iterator

from estatewatch.httpx_client import HttpxClient, decode_json
from estatewatch.sources.remax.parser import Listing, ParseError, parse_search

SEARCH_PATH = "/search/listing-search/docs/search"
_VISIBILITY = (
    "content/OnHoldListing eq false and content/IsRegionalOffice eq false "
    "and content/IsViewable eq true"
)
_SEARCH_FILTER = (
    f"content/TenantId eq 6 and content/MacroRegionId eq 1048 and {_VISIBILITY} "
    f"and content/TransactionTypeUID eq 261 and {_VISIBILITY}"
)


def search_payload(skip: int, top: int) -> dict:
    return {
        "count": True,
        "skip": skip,
        "top": top,
        "searchMode": "any",
        "queryType": "full",
        "scoringProfile": "",
        "search": "*",
        "searchFields": "*",
        "filter": _SEARCH_FILTER,
        "orderby": "content/LastUpdatedOnWeb desc",
        "minimumCoverage": 0,
        "facets": ["content/RegionalZone,count:500,sort:count"],
    }


class Remax:
    def __init__(self, http: HttpxClient) -> None:
        self.http = http
        self.duplicates = 0
        self.repeated_page = False
        self.rejections: list[str] = []

    def discover(self, pages: int, limit: int) -> Iterator[Listing]:
        if not 1 <= pages <= 2 or not 1 <= limit <= 20:
            raise ValueError("remax_collection_limits")
        page_size = (limit + pages - 1) // pages
        seen: set[str] = set()
        fingerprints: set[frozenset[str]] = set()
        for page in range(pages):
            offset = page * page_size
            response = self.http.request("POST", SEARCH_PATH, json=search_payload(offset, page_size))
            previous_rejections = len(self.rejections)
            listings, total = parse_search(decode_json(response), on_reject=self.rejections.append)
            observed = len(listings) + len(self.rejections) - previous_rejections
            if observed == 0:
                if offset < total:
                    raise ParseError("inconsistent_empty_search_page")
                return
            if observed > page_size or offset + observed > total:
                raise ParseError("inconsistent_search_pagination")

            fingerprint = frozenset(listing.external_id for listing in listings)
            if fingerprint and fingerprint in fingerprints:
                self.duplicates += len(listings)
                self.repeated_page = True
                return
            fingerprints.add(fingerprint)

            for listing in listings:
                if listing.external_id in seen:
                    self.duplicates += 1
                    continue
                seen.add(listing.external_id)
                yield listing
                if len(seen) >= limit:
                    return
            if observed < page_size or offset + page_size >= total:
                return
