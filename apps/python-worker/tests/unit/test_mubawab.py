import json

import pytest

from estatewatch.browser.playwright_session import chromium_proxy
from estatewatch.config import SHARED, load_source
from estatewatch.contracts import ListingContract, identity_key
from estatewatch.lifecycle import InvalidJob
from estatewatch.normalization import Terms
from estatewatch.queue import Jobs
from estatewatch.sources.mubawab.live import live_card, live_detail
from estatewatch.sources.mubawab.mapper import Mapper
from estatewatch.sources.mubawab.parser import ENTRY_PATH, ParseError, parse_card, parse_detail

ORIGIN = "http://queue-fixtures-mubawab:8000"
CARD = """<article data-id="fixture-101" data-promoted>
<h2><a href="/dynamic-listings/mubawab/detail/fixture-101">Appartement S+2</a></h2>
<img data-src="/image"><p class="price">385 500,125 DT</p></article>"""


def test_canonical_fixture():
    card = parse_card(CARD, ORIGIN + ENTRY_PATH)
    detail = parse_detail("""<main data-demo-detail="fixture-101">
    <h1>Appartement S+2</h1><p data-field="transaction">Vente</p><p data-field="category">Appartement</p>
    <p data-field="rooms">3</p><p data-field="surface">110 m²</p></main>""", card)
    contract = ListingContract()
    result = Mapper(contract, Terms(), load_source("mubawab")).map(card, detail)
    contract.validate(result)
    assert identity_key(result["source"]) == "id:fixture-101"
    assert result["pricing"]["amount"] == "385500.125"
    assert result["property_type"] == "apartment"
    assert result["property_subtype"] is None
    assert result["composition"]["rooms"] == 3
    assert result["composition"]["bedrooms"] is None
    assert result["location"]["latitude"] is None
    assert result["dimensions"]["total_area_m2"] is None
    assert result["media"]["image_urls"] == [ORIGIN + "/image"]


@pytest.mark.parametrize("html", [
    CARD.replace('data-id="fixture-101"', 'data-id="fixture-102"'),
    CARD.replace('href="/dynamic', 'href="https://example.com/dynamic'),
    CARD.replace('href="/dynamic', 'href="/rent/dynamic'),
    "<article data-id='fixture-101'></article>",
])
def test_reject_invalid_card(html):
    with pytest.raises(ParseError):
        parse_card(html, ORIGIN + ENTRY_PATH)


@pytest.mark.parametrize(("price", "on_request"), [("Prix sur demande", True), ("1,234 DT", None)])
def test_price_uncertainty(price, on_request):
    card = parse_card(CARD.replace("385 500,125 DT", price), ORIGIN + ENTRY_PATH)
    detail = parse_detail('<main data-demo-detail="fixture-101"><b data-field="transaction">Vente</b></main>', card)
    result = Mapper(ListingContract(), Terms(), load_source("mubawab")).map(card, detail)
    assert result["pricing"]["amount"] is None
    assert result["pricing"]["price_on_request"] is on_request


def test_details_fail_closed_on_mismatch_and_rental():
    card = parse_card(CARD, ORIGIN + ENTRY_PATH)
    with pytest.raises(ParseError, match="detail_identity_mismatch"):
        parse_detail('<main data-demo-detail="fixture-102"></main>', card)
    detail = parse_detail('<main data-demo-detail="fixture-101"><b data-field="transaction">Location</b></main>', card)
    with pytest.raises(ParseError, match="detail_sale_scope_unconfirmed"):
        Mapper(ListingContract(), Terms(), load_source("mubawab")).map(card, detail)


def test_registry_and_job_guard(monkeypatch):
    source = load_source("mubawab")
    assert source.entry_point == "https://www.mubawab.tn" + ENTRY_PATH
    job = {"source_code": "mubawab", "worker_language": "python", "limits": {"max_pages": 2, "max_listings": 20}}
    monkeypatch.delenv("ESTATEWATCH_FIXTURES", raising=False)
    assert Jobs.validate_source(job).code == "mubawab"
    with pytest.raises(InvalidJob, match="source_worker_mismatch"):
        Jobs.validate_source({**job, "worker_language": "php"})
    monkeypatch.setenv("ESTATEWATCH_FIXTURES", "1")
    assert Jobs.validate_source(job).code == "mubawab"
    with pytest.raises(InvalidJob, match="limits_exceed_source_scope"):
        Jobs.validate_source({**job, "limits": {"max_pages": 3, "max_listings": 20}})
    registry = json.loads((SHARED / "source-configs/sources.json").read_text())
    schedule = next(item for item in registry if item["code"] == "mubawab")["schedule"]
    assert (schedule["enabled"], schedule["cron"], schedule["timezone"], schedule["max_listings"]) == (
        True, "0 19 * * *", "Europe/Paris", 10,
    )


def test_proxy_settings_decode_credentials():
    assert chromium_proxy("http://name:p%40ss@proxy:3128") == {
        "server": "http://proxy:3128", "username": "name", "password": "p@ss",
    }
    assert chromium_proxy(None) is None


@pytest.mark.parametrize("label", ["Appartement à louer", "Appartement en location", "Duplex S2"])
def test_live_excludes_rentals_and_unconfirmed_promotions(label):
    url = load_source("mubawab").entry_point
    html = f'<div class="listingBox"><h2 class="listingTit"><a href="/fr/a/1000/annonce">{label}</a></h2></div>'
    assert live_card(html, url) is None


def test_live_maps_observed_shape():
    source = load_source("mubawab")
    card = live_card("""<div class="listingBox sPremium">
        <h2 class="listingTit"><a href="/fr/a/1001/annonce">Appartement S3 à vendre</a></h2>
        <span class="priceTag">Prix à consulter</span>
        <img class="sliderImage" data-lazy="/image.jpg"></div>""", source.entry_point)
    detail = live_detail("""<h1 class="searchTitle">Appartement S3 à vendre</h1>
        <h3 class="orangeTit">Prix à consulter</h3><h3 class="greyTit">Les Berges Du Lac 2 à Tunis</h3>
        <div class="adDetailFeature">3 Chambres</div>""", card)
    record = Mapper(ListingContract(), Terms(), source).map(card, detail)
    assert record["pricing"]["price_on_request"] is True
    assert record["source"]["external_id"] == "1001"
    assert record["composition"]["bedrooms"] == 3
    assert record["location"]["raw_location"] == "Les Berges Du Lac 2 à Tunis"
    assert record["media"]["image_urls"] == [source.base_url + "/image.jpg"]
    with pytest.raises(ParseError, match="detail_sale_scope_unconfirmed"):
        live_detail('<h1 class="searchTitle">Appartement à louer</h1>', card)
    with pytest.raises(ParseError, match="detail_location_not_verified_in_scope"):
        live_detail('<h1 class="searchTitle">Appartement à vendre</h1><h3 class="greyTit">Autre lieu</h3>', card)


@pytest.mark.parametrize("label", [
    "Les Berges Du Lac 2 à Tunis",
    "Tunis Ville à Tunis",
    "La Perle du Lac 1 à Tunis",
])
def test_live_detail_accepts_each_verified_town(label):
    source = load_source("mubawab")
    card = live_card('<h2 class="listingTit"><a href="/fr/a/1001/annonce">Appartement à vendre</a></h2>',
                     source.entry_point)
    assert card is not None
    detail = live_detail(f'<h1 class="searchTitle">Appartement à vendre</h1><h3 class="greyTit">{label}</h3>', card)
    assert detail.fields["raw_location"] == label


@pytest.mark.parametrize("label", ["La Perle du Lac 2 à Tunis", "La Marsa à La Marsa", ""])
def test_live_detail_unverified_location_keeps_a_distinct_failure_category(label):
    from estatewatch.cli import classify_failure

    with pytest.raises(ParseError) as failure:
        live_detail(f'<h1 class="searchTitle">Appartement à vendre</h1><h3 class="greyTit">{label}</h3>', None)
    assert classify_failure(failure.value) == "detail_location_not_verified_in_scope"
    assert classify_failure(ParseError("detail_sale_scope_unconfirmed")) == "parsing_failure"
