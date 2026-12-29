from dataclasses import replace

import pytest
from pydantic import ValidationError

from estatewatch.contracts import ListingContract
from estatewatch.normalization import Terms
from estatewatch.sources.immoland.adapter import Immoland
from estatewatch.sources.immoland.mapper import Mapper
from estatewatch.sources.immoland.parser import ParseError, parse_detail, parse_index


def test_card_and_detail(read_fixture, source):
    cards, next_page = parse_index(read_fixture("index.html"), source.entry_point)
    card, = cards
    assert card.external_id == "900101"
    assert card.reference == "TEST-A"
    assert card.url == source.base_url + "/bien/details/900101-fixture"
    assert card.location["locality"] == "Riadh Andalous"
    assert card.image == source.base_url + "/images/fixture-cover.webp"
    assert card.bedrooms == "2"
    assert next_page == source.entry_point + "&page=2"
    detail = parse_detail(read_fixture("detail.html"), card.url)
    assert detail.facts["surface"] == "90 m²"
    assert detail.structured["datePosted"] == "2026-01-01 11:00:00"
    assert detail.reference == "TEST-A"
    assert "@" not in detail.description
    record = Mapper(ListingContract(), Terms(), source).map(card, detail)
    assert record["pricing"]["amount"] == "1234.567"
    assert record["composition"]["typology"] == "S+2"
    assert record["composition"]["bedrooms"] == 2
    assert record["composition"]["bathrooms"] is None
    assert record["dimensions"]["total_area_m2"] is None
    assert record["location"]["locality"] == "Riadh Al Andalous"
    assert record["amenities"] == ["central_heating", "terrace"]
    assert record["media"]["image_urls"] == [
        source.base_url + "/images/fixture-a.webp", source.base_url + "/images/fixture-b.webp",
    ]
    assert record["lifecycle"]["published_at"] is None
    assert set(record["metadata"]["validation_warnings"]) == {
        "unqualified_surface", "unverified_bathroom_count", "unverified_publication_timezone",
    }


def test_pagination_deduplicates_and_honors_limits(read_fixture, source):
    calls = []

    def fetch(url):
        calls.append(url)
        return read_fixture("page2.html" if "page=2" in url else "index.html")

    adapter = Immoland(source, fetch)
    assert [card.external_id for card in adapter.discover(2, 20)] == ["900101", "900102"]
    assert calls == [source.entry_point, source.entry_point + "&page=2"]
    assert adapter.duplicates == 1
    calls.clear()
    assert len(list(Immoland(source, fetch).discover(2, 1))) == 1
    assert calls == [source.entry_point]


@pytest.mark.parametrize(("href", "reason"), [
    ("https://example.invalid/recherche", "pagination_out_of_scope"),
    ("?vocation=vente&amp;page=2", "pagination_out_of_scope"),
    ("?vocation=&amp;location_id=&amp;reference=&amp;chambres=&amp;max_price=&amp;min_price=&amp;min_surface=&amp;max_surface=&amp;sdb=", "repeated_index_page"),
])
def test_pagination_scope(read_fixture, source, href, reason):
    html = read_fixture("index.html")
    start = html.index('href="?', html.index("im-pagination")) + len('href="')
    end = html.index('"', start)
    calls = []

    def fetch(url):
        calls.append(url)
        return html[:start] + href + html[end:]

    with pytest.raises(ParseError, match=reason):
        list(Immoland(source, fetch).discover(2, 20))
    assert calls == [source.entry_point]


def test_missing_fields_and_validation(read_fixture, source):
    cards, _ = parse_index(read_fixture("page2.html"), source.entry_point)
    card = cards[-1]
    detail = parse_detail(read_fixture("minimal.html"), card.url)
    mapper = Mapper(ListingContract(), Terms(), source)
    record = mapper.map(card, detail)
    assert record["source"]["reference"] is None
    assert record["pricing"]["amount"] is None
    assert record["composition"]["bedrooms"] is None
    assert record["amenities"] == []
    assert record["media"]["image_urls"] == []
    with pytest.raises(ValidationError):
        mapper.map(card, replace(detail, title=None))


def test_ambiguity_and_property_type(read_fixture, source):
    cards, _ = parse_index(read_fixture("index.html"), source.entry_point)
    original = cards[0]
    card = replace(original, price=None, bedrooms=None, surface=None)
    detail = replace(
        parse_detail(read_fixture("minimal.html"), card.url),
        title="Villa S3 exemple", category="Maison / Villa", price="1,234 DT",
        facts={"surface habitable": "89,50 m²", "salles de bain": "2"},
    )
    mapper = Mapper(ListingContract(), Terms(), source)
    record = mapper.map(card, detail)
    assert record["property_type"] == "villa"
    assert record["pricing"]["amount"] is None
    assert record["metadata"]["raw_attributes"]["price"]["detail"] == "1,234 DT"
    assert record["dimensions"]["living_area_m2"] == 89.5
    assert record["composition"]["bathrooms"] == 2
    assert mapper.map(card, replace(detail, price="sur demande"))["pricing"]["price_on_request"] is True


def test_mismatched_detail_identity(read_fixture, source):
    card = parse_index(read_fixture("index.html"), source.entry_point)[0][0]
    adapter = Immoland(source, lambda url: read_fixture("detail.html").replace('data-property-id="900101"', 'data-property-id="900199"'))
    with pytest.raises(ParseError, match="detail_id_mismatch"):
        adapter.detail(card)
