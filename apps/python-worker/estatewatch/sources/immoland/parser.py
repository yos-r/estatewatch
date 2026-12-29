import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from estatewatch.normalization import absolute_url, key, text

DETAIL_ROUTE = re.compile(r"^/bien/details/([0-9]+)-[^/]+/?$")
_LOCATION_KEYS = {"gouvernorat": "governorate", "delegation": "delegation", "localite": "locality"}
_REFERENCE = re.compile(r"\bRéf\.\s*(\S+)", re.I)
_CONTACT = re.compile(
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)(?:\+216|00216)[ .-]*(?:\d[ .-]*){7}\d(?!\d)"
    r"|(?<!\d)[24579]\d(?:[ .-]*\d{2}){3}(?!\d)", re.I,
)


class ParseError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Card:
    url: str
    external_id: str
    title: str | None
    reference: str | None
    transaction: str | None
    price: str | None
    location: dict[str, str]
    bedrooms: str | None
    surface: str | None
    image: str | None


@dataclass(frozen=True, slots=True)
class Detail:
    title: str | None
    external_id: str | None
    reference: str | None
    transaction: str | None
    category: str | None
    price: str | None
    location: dict[str, str]
    facts: dict[str, str]
    description: str | None
    amenity_labels: list[str]
    images: list[str]
    structured: dict = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


def attribute(tag: Tag | None, name: str) -> str | None:
    value = tag.get(name) if tag is not None else None
    return text(value) if isinstance(value, str) else None


def label(tag: Tag | None) -> str | None:
    return text(tag.get_text(" ", strip=True)) if tag is not None else None


def _reference(value: str | None) -> str | None:
    match = _REFERENCE.search(value or "")
    return match[1] if match else None


def _locations(root: Tag, base: str) -> dict[str, str]:
    result = {}
    for anchor in root.select(".im-location-links a[href]"):
        url = absolute_url(base, attribute(anchor, "href"))
        value = label(anchor)
        if url and value:
            prefix = urlsplit(url).path.split("/")[1]
            if prefix in _LOCATION_KEYS:
                result[_LOCATION_KEYS[prefix]] = value
    return result


def parse_index(html: str | bytes, page_url: str) -> tuple[list[Card], str | None]:
    soup = BeautifulSoup(html, "lxml")
    results = soup.select_one(".im-results")
    if results is None:
        raise ParseError("missing_search_results")
    cards = []
    for node in results.select("article.immoland-property-card"):
        anchor = node.select_one(".card-title a[href]")
        url = absolute_url(page_url, attribute(anchor, "href"))
        route = DETAIL_ROUTE.fullmatch(urlsplit(url).path) if url else None
        if not url or not route:
            raise ParseError("invalid_card_url")
        identifier = attribute(node.select_one(".im-property-actions[data-property-id]"), "data-property-id")
        if identifier and identifier != route[1]:
            raise ParseError("card_id_mismatch")
        facts = [label(tag) or "" for tag in node.select(".property-meta > span")]
        bedrooms = next((item.removesuffix(" ch.") for item in facts if item.endswith(" ch.")), None)
        surface = next((item for item in facts if item.endswith(" m²")), None)
        cards.append(Card(
            url=url, external_id=route[1], title=label(anchor),
            reference=_reference(label(node.select_one(".im-card-reference"))),
            transaction=label(node.select_one(".property-badge")),
            price=label(node.select_one(".card-bottom strong")), location=_locations(node, page_url),
            bedrooms=bedrooms, surface=surface,
            image=absolute_url(page_url, attribute(node.select_one(".card-image img[src]"), "src")),
        ))
    next_link = attribute(soup.select_one('nav.im-pagination a[rel~="next"][href]'), "href")
    next_url = absolute_url(page_url, next_link)
    if next_link and not next_url:
        raise ParseError("invalid_pagination_url")
    return cards, next_url


def _structured(soup: BeautifulSoup) -> tuple[dict, tuple[str, ...]]:
    warnings = ()
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "", parse_float=Decimal)
        except ValueError:
            warnings = ("invalid_json_ld",)
            continue
        if isinstance(data, dict) and data.get("@type") == "RealEstateListing":
            return data, warnings
    return {}, warnings


def _description(soup: BeautifulSoup) -> tuple[str | None, list[str]]:
    node = soup.select_one(".property-description")
    if node is None:
        return None, []
    for tag in node.select("script, style, a[href^='tel:'], a[href^='mailto:'], a[href*='wa.me/']"):
        tag.decompose()
    for line_break in node.find_all("br"):
        line_break.replace_with("\n")
    # Exact standalone amenity labels only. Prose, negated and qualified claims are not inferred.
    labels = [part for segment in node.stripped_strings for part in segment.splitlines() if text(part)]
    description = text(" ".join(_CONTACT.sub("[contact removed]", node.get_text(" ", strip=True)).split()))
    return description, labels


def parse_detail(html: str | bytes, page_url: str) -> Detail:
    soup = BeautifulSoup(html, "lxml")
    top = soup.select_one(".im-detail-top")
    heading = top.select_one(".im-detail-heading") if top is not None else None
    if top is None or heading is None:
        raise ParseError("missing_detail_heading")
    transaction, _, category = (label(heading.select_one(".im-kicker")) or "").partition("·")
    facts = {}
    for block in soup.select(".property-facts > div"):
        name, value = label(block.find("span")), label(block.find("strong"))
        if name and value:
            facts[key(name)] = value
    structured, warnings = _structured(soup)
    description, amenity_labels = _description(soup)
    images = [
        url for anchor in soup.select('.im-detail-gallery a[data-fancybox="gallery"][href]')
        if (url := absolute_url(page_url, attribute(anchor, "href")))
    ]
    return Detail(
        title=label(heading.find("h1")),
        external_id=attribute(top.select_one(".im-property-actions[data-property-id]"), "data-property-id"),
        reference=_reference(label(heading.find("p"))),
        transaction=text(transaction), category=text(category),
        price=label(heading.select_one(".im-detail-price")), location=_locations(heading, page_url),
        facts=facts, description=description, amenity_labels=amenity_labels, images=images,
        structured=structured, warnings=warnings,
    )
