"""Live DOM contract verified on the exact French sale search."""
import json
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from estatewatch.normalization import absolute_url, key
from estatewatch.sources.mubawab.adapter import Mubawab
from estatewatch.sources.mubawab.parser import ENTRY_PATH, Card, Detail, ParseError, value

ORIGIN = "https://www.mubawab.tn"
INDEX = "#adList"
LIVE_CARD = ".listingBox"
VERIFIED_TOWNS = {
    74639: "les berges du lac 2 à tunis",
    76008: "tunis ville à tunis",
    95367: "la perle du lac 1 à tunis",
}
TOWNS = list(VERIFIED_TOWNS)
DETAIL_LOCATIONS = frozenset(VERIFIED_TOWNS.values())
DETAIL_ROUTE = re.compile(r"^/fr/a/([0-9]+)/[^/]+$")
SALE = re.compile(r"\b(?:à vendre|a vendre|en vente)\b")
RENTAL = re.compile(r"\b(?:à louer|a louer|location|en location)\b")
CATEGORY = re.compile(r"^(appartement|villa|maison|duplex|terrain|bureaux?|local commercial)\b", re.I)
COUNT_LABELS = {"pièces": "rooms", "chambres": "bedrooms", "salles de bains": "bathrooms"}


def explicit_sale(title):
    label = key(title)
    return SALE.search(label) is not None and RENTAL.search(label) is None


def price_label(label):
    return "Prix sur demande" if key(label) == "prix à consulter" else label


def media_urls(node, base):
    results = []
    for image in node.select("img.sliderImage"):
        url = absolute_url(base, image.get("data-lazy") or image.get("data-src") or image.get("src"))
        if url and url not in results:
            results.append(url)
    return results


def live_card(html, page_url):
    card = BeautifulSoup(html, "lxml")
    link = card.select_one("h2.listingTit a[href]")
    title = value(card, "h2.listingTit")
    if link is None or not explicit_sale(title):
        return None
    url = absolute_url(page_url, link["href"])
    parts = urlsplit(url or "")
    if parts[:2] != urlsplit(ORIGIN)[:2] or parts.query or not (match := DETAIL_ROUTE.fullmatch(parts.path)):
        return None
    images = media_urls(card, url)
    return Card(match[1], url, title, price_label(value(card, ".priceTag")),
                images[0] if images else None, card.select_one(".sPremium") is not None)


def live_detail(html, card):
    detail = BeautifulSoup(html, "lxml")
    title = value(detail, "h1.searchTitle")
    if not explicit_sale(title):
        raise ParseError("detail_sale_scope_unconfirmed")
    fields = {"title": title, "transaction": "Vente"}
    if category := CATEGORY.match(title):
        fields["category"] = category[1]
    if price := price_label(value(detail, "h3.orangeTit")):
        fields["price"] = price
    location = value(detail, "h3.greyTit")
    if key(location) not in DETAIL_LOCATIONS:
        raise ParseError("detail_location_not_verified_in_scope")
    fields["raw_location"] = location
    for feature in detail.select(".adDetailFeature"):
        label = key(feature.get_text(" ", strip=True))
        if count := re.fullmatch(r"([0-9]+)\s+(pièces|chambres|salles de bains)", label):
            fields[COUNT_LABELS[count[2]]] = count[1]
        if re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?\s*m[²2]", label):
            fields["surface"] = label
    return Detail(fields, (), tuple(media_urls(detail, card.url)))


class LiveMubawab(Mubawab):
    origin = ORIGIN

    def discover(self, pages, limit):
        url = self.source.entry_point
        selected = {}
        for index in range(min(pages, self.source.max_pages)):
            self.navigate(url, INDEX)
            town_ids = self.page.locator("#townIds").get_attribute("value")
            try:
                scoped = json.loads(town_ids or "null") == TOWNS
            except ValueError:
                scoped = False
            if not scoped:
                raise ParseError("live_search_scope_unconfirmed")
            cards = self.page.locator(INDEX).locator(LIVE_CARD)
            before = len(selected)
            for i in range(cards.count()):
                card = live_card(cards.nth(i).evaluate("(node) => node.outerHTML"), url)
                if card is None:
                    continue
                if card.external_id in selected:
                    self.duplicates += 1
                    continue
                selected[card.external_id] = card
                if len(selected) >= min(limit, self.source.max_listings):
                    return selected.values()
            if not cards.count():
                raise ParseError("live_listing_cards_missing")
            if index and len(selected) == before:
                self.repeated_page = True
                break
            if index + 1 >= min(pages, self.source.max_pages):
                break
            next_link = self.page.locator("#nextPage[href]")
            if not next_link.count() or not next_link.is_enabled():
                break
            next_url = absolute_url(url, next_link.get_attribute("href"))
            if next_url != ORIGIN + ENTRY_PATH + ":p:2":
                raise ParseError("pagination_scope_mismatch")
            url = next_url
        return selected.values()

    def detail(self, card):
        self.navigate(card.url, "h1.searchTitle")
        return live_detail(self.page.content(), card)
