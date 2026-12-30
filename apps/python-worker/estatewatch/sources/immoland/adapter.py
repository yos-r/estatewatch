from collections.abc import Callable, Iterator
from urllib.parse import parse_qsl, urlsplit

from estatewatch.config import Source
from estatewatch.sources.immoland.parser import Card, Detail, ParseError, parse_detail, parse_index


class Immoland:
    def __init__(self, source: Source, fetch_html: Callable[[str], str | bytes]) -> None:
        self.source = source
        self.fetch_html = fetch_html
        base = urlsplit(source.base_url)
        self.origin = base.scheme, base.netloc
        self.entry = urlsplit(source.entry_point)
        self.filters = sorted(parse_qsl(self.entry.query, keep_blank_values=True))
        self.duplicates = 0
        self.repeated_page = False

    def _page_number(self, url: str) -> int:
        parts = urlsplit(url)
        if (parts.scheme, parts.netloc) != self.origin or parts.path != self.entry.path:
            raise ParseError("pagination_out_of_scope")
        query = parse_qsl(parts.query, keep_blank_values=True)
        page = [value for name, value in query if name == "page"]
        filters = sorted((name, value) for name, value in query if name != "page")
        if filters != self.filters or len(page) > 1 or (
            page and (not page[0].isascii() or not page[0].isdecimal() or len(page[0]) > 10 or int(page[0]) < 1)
        ):
            raise ParseError("pagination_out_of_scope")
        return int(page[0]) if page else 1

    def discover(self, max_pages: int, max_listings: int) -> Iterator[Card]:
        url = self.source.entry_point
        seen_urls: set[str] = set()
        seen_ids: set[str] = set()
        previous_page = 0
        for page_index in range(max_pages):
            page_number = self._page_number(url)
            if page_number <= previous_page:
                raise ParseError("repeated_index_page")
            previous_page = page_number
            cards, next_url = parse_index(self.fetch_html(url), url)
            before = len(seen_ids)
            for card in cards:
                parts = urlsplit(card.url)
                if (parts.scheme, parts.netloc) != self.origin or parts.query:
                    raise ParseError("detail_out_of_scope")
                if card.url in seen_urls or card.external_id in seen_ids:
                    self.duplicates += 1
                    continue
                seen_urls.add(card.url)
                seen_ids.add(card.external_id)
                yield card
                if len(seen_ids) >= max_listings:
                    return
            if cards and len(seen_ids) == before:
                self.repeated_page = True
                return
            if not next_url or page_index + 1 == max_pages:
                return
            url = next_url

    def detail(self, card: Card) -> Detail:
        detail = parse_detail(self.fetch_html(card.url), card.url)
        if detail.external_id is not None and detail.external_id != card.external_id:
            raise ParseError("detail_id_mismatch")
        if not detail.title:
            raise ParseError("missing_detail_title")
        return detail
