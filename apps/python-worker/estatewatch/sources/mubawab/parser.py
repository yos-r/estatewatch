"""Fictional DOM parser and shared Mubawab card and detail inputs."""
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from estatewatch.normalization import absolute_url, text

ENTRY_PATH = "/fr/cc/immobilier-a-vendre:tw:74639,76008,95367"
FIXTURE_ORIGIN = "http://queue-fixtures-mubawab:8000"
RESULTS = "main[data-demo-results]"
DETAIL = "main[data-demo-detail]"
CARD = "article[data-id]"
DETAIL_PATH = re.compile(r"/dynamic-listings/mubawab/detail/(fixture-[0-9]{3})")


class ParseError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Card:
    external_id: str
    url: str
    title: str | None
    price: str | None
    image: str | None
    promoted: bool


@dataclass(frozen=True, slots=True)
class Detail:
    fields: dict[str, str]
    amenities: tuple[str, ...]
    images: tuple[str, ...]


def value(node: Tag, selector: str) -> str | None:
    label = node.select_one(selector)
    return text(label.get_text(" ", strip=True)) if label else None


def images(node: Tag, url: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        resolved for img in node.select("img")
        if (resolved := absolute_url(url, img.get("data-src") or img.get("src")))
    ))


def parse_card(html: str, page_url: str) -> Card:
    node = BeautifulSoup(html, "lxml").select_one(CARD)
    if node is None or not (link := node.select_one("h2 a[href]")):
        raise ParseError("missing_card_link")
    url = absolute_url(page_url, link["href"])
    parts = urlsplit(url or "")
    match = DETAIL_PATH.fullmatch(parts.path)
    if (not match or match[1] != node["data-id"] or parts.query
            or (parts.scheme, parts.netloc) != urlsplit(page_url)[:2]):
        raise ParseError("invalid_card_identity_or_scope")
    return Card(match[1], url, value(node, "h2"), value(node, ".price"),
                next(iter(images(node, url)), None), node.has_attr("data-promoted"))


def parse_detail(html: str, card: Card) -> Detail:
    node = BeautifulSoup(html, "lxml").select_one(DETAIL)
    if node is None or node["data-demo-detail"] != card.external_id:
        raise ParseError("detail_identity_mismatch")
    fields = {}
    for name in ("price", "description", "reference", "transaction", "category", "locality",
                 "surface", "rooms", "bedrooms", "bathrooms"):
        if label := value(node, f'[data-field="{name}"]'):
            fields[name] = label
    if title := value(node, "h1"):
        fields["title"] = title
    amenities = tuple(label for tag in node.select("[data-amenity]")
                      if (label := text(tag.get_text(" ", strip=True))))
    return Detail(fields, amenities, images(node, card.url))
