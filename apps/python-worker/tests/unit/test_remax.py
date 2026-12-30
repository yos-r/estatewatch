import json
from pathlib import Path

import httpx
import pytest

from estatewatch.config import SHARED, RetryPolicy, load_source
from estatewatch.contracts import ListingContract, identity_key
from estatewatch.http import FetchError
from estatewatch.httpx_client import HttpxClient, JsonResponseError, decode_json
from estatewatch.normalization import Terms
from estatewatch.sources.remax.adapter import SEARCH_PATH, Remax, search_payload
from estatewatch.sources.remax.mapper import Mapper
from estatewatch.sources.remax.parser import ParseError, parse_search

FIXTURES = SHARED / "fixtures" / "remax"


def reply(name: str) -> httpx.Response:
    kind = "text/html" if Path(name).suffix == ".html" else "application/json"
    return httpx.Response(200, headers={"Content-Type": kind}, content=(FIXTURES / name).read_bytes())


def test_maps_shared_contract_with_precise_price_and_missing_optional_fields():
    items, total = parse_search(decode_json(reply("page1.json")))
    mapper = Mapper(ListingContract(), Terms(), load_source("remax"))
    first, second = [mapper.map(item) for item in items]
    assert total == 4
    assert identity_key(first["source"]) == "id:10000000-0000-4000-8000-000000000001"
    assert first["source"]["reference"] == "90000001-1"
    assert first["source"]["url"].endswith("/90000001-1")
    assert first["transaction_type"] == "sale"
    assert first["property_type"] == "apartment"
    assert first["pricing"]["amount"] == "1234.567"
    assert first["dimensions"]["built_area_m2"] is None
    assert first["metadata"]["raw_attributes"]["BuiltArea"] == "90"
    assert first["location"]["longitude"] is None
    assert first["amenities"] == ["balcony"]
    assert first["composition"]["bedrooms"] == 2
    assert second["pricing"]["amount"] is None
    assert second["amenities"] == []


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("ListingKey", None, "invalid_search_schema:value.0.content.ListingKey"),
    ("MacroRegionId", "1048", "invalid_search_schema:value.0.content.MacroRegionId"),
    ("TransactionTypeUID", 999, "search_record_outside_scope"),
    ("IsViewable", False, "search_record_outside_scope"),
])
def test_rejects_missing_or_incompatible_critical_fields(field, value, reason):
    data = decode_json(reply("page1.json"))
    content = data["value"][0]["content"]
    if value is None:
        del content[field]
    else:
        content[field] = value
    with pytest.raises(ParseError, match=reason):
        parse_search(data)


@pytest.mark.parametrize(("name", "exception", "reason"), [
    ("schema-change.json", ParseError, "invalid_search_schema:value"),
    ("error.json", ParseError, "search_error_object"),
    ("malformed.json", JsonResponseError, "invalid_json_body"),
    ("html-instead.html", JsonResponseError, "unexpected_json_content_type"),
])
def test_responds_to_format_and_schema_changes(name, exception, reason):
    with pytest.raises(exception, match=reason):
        parse_search(decode_json(reply(name)))


def test_rejects_empty_and_nonstandard_json():
    headers = {"Content-Type": "application/json"}
    with pytest.raises(JsonResponseError, match="empty_json_body"):
        decode_json(httpx.Response(200, headers=headers))
    with pytest.raises(JsonResponseError, match="invalid_json_body"):
        decode_json(httpx.Response(200, headers=headers, content=b'{"price": NaN}'))


@pytest.mark.parametrize(("second_page", "expected", "duplicates"), [
    ("page2.json", 4, 0),
    ("page1.json", 2, 2),
    ("empty.json", 2, 0),
    ("overlap", 3, 1),
])
def test_offset_pagination_posts_and_terminates(second_page, expected, duplicates):
    calls = []

    def handle(request):
        assert request.method == "POST"
        assert request.url.path == SEARCH_PATH
        assert not request.url.query
        assert request.headers["Content-Type"] == "application/json"
        assert "Cookie" not in request.headers and "Authorization" not in request.headers
        payload = json.loads(request.content)
        assert payload == search_payload(len(calls) * 2, 2)
        assert payload["filter"] == (
            "content/TenantId eq 6 and content/MacroRegionId eq 1048 and content/OnHoldListing eq false "
            "and content/IsRegionalOffice eq false and content/IsViewable eq true and "
            "content/TransactionTypeUID eq 261 and content/OnHoldListing eq false "
            "and content/IsRegionalOffice eq false and content/IsViewable eq true"
        )
        calls.append(payload)
        if len(calls) == 1:
            return reply("page1.json")
        if second_page == "overlap":
            fresh = json.loads((FIXTURES / "page2.json").read_text())
            fresh["value"][0] = json.loads((FIXTURES / "page1.json").read_text())["value"][1]
            return httpx.Response(200, json=fresh)
        return reply(second_page)

    with httpx.Client(base_url="https://remax.example", transport=httpx.MockTransport(handle)) as client:
        http = HttpxClient(client, delay=0, retry=RetryPolicy(max_attempts=2, max_wait_seconds=0))
        adapter = Remax(http)
        assert len(list(adapter.discover(2, 4))) == expected
        assert adapter.duplicates == duplicates
        assert http.metrics()["requests"] == 2


def test_initial_empty_results_ends_after_one_request():
    with httpx.Client(base_url="https://remax.example", transport=httpx.MockTransport(lambda _: reply("empty.json"))) as client:
        http = HttpxClient(client, delay=0, retry=RetryPolicy(max_attempts=1, max_wait_seconds=0))
        assert list(Remax(http).discover(2, 20)) == []
        assert http.metrics()["requests"] == 1


@pytest.mark.parametrize(("status", "category"), [
    (302, "redirect"), (400, "bad_request"), (401, "authentication_failure"), (403, "access_denied"),
    (404, "not_found"), (429, "rate_limit"), (500, "transient_server"), (502, "transient_server"),
    (503, "transient_server"), (504, "transient_server"),
])
def test_http_status_and_post_never_replayed(status, category):
    def handle(_):
        return httpx.Response(status, headers={"Retry-After": "60", "Location": "/other"})

    with httpx.Client(base_url="https://remax.example", transport=httpx.MockTransport(handle)) as client:
        http = HttpxClient(client, delay=0, retry=RetryPolicy(max_attempts=2, max_wait_seconds=0))
        with pytest.raises(FetchError, match=category) as error:
            http.request("POST", SEARCH_PATH, json={})
        assert error.value.status == status
        assert http.metrics()["requests"] == 1


@pytest.mark.parametrize(("exception", "category"), [
    (httpx.ConnectError, "connection_failure"), (httpx.ConnectTimeout, "connect_timeout"),
    (httpx.ReadTimeout, "read_timeout"), (httpx.WriteTimeout, "write_timeout"), (httpx.PoolTimeout, "pool_timeout"),
])
def test_transport_failure_categories(exception, category):
    def handle(request):
        raise exception("test error", request=request)

    with httpx.Client(base_url="https://remax.example", transport=httpx.MockTransport(handle)) as client:
        http = HttpxClient(client, delay=0, retry=RetryPolicy(max_attempts=1, max_wait_seconds=0))
        with pytest.raises(FetchError, match=category):
            http.request("GET", "/example", params={"q": "example"})


def test_unusable_optional_price_and_address_stay_unknown():
    data = decode_json(reply("page1.json"))
    content = data["value"][0]["content"]
    content["ListingPrice"] = "unstructured price"
    content["FullAddress"] = "Private example address"
    items, _ = parse_search(data)
    record = Mapper(ListingContract(), Terms(), load_source("remax")).map(items[0])
    assert record["pricing"]["amount"] is None
    assert record["location"]["address"] is None
    assert "unmapped_public_price" in record["metadata"]["validation_warnings"]
    assert "Private example address" not in json.dumps(record)


def test_get_transient_response_retries_within_budget():
    responses = iter([httpx.Response(503, headers={"Retry-After": "0"}), httpx.Response(200)])
    with httpx.Client(base_url="https://remax.example", transport=httpx.MockTransport(lambda _: next(responses))) as client:
        http = HttpxClient(client, delay=0, retry=RetryPolicy(max_attempts=2, max_wait_seconds=0))
        assert http.request("GET", "/example").status_code == 200
        assert http.metrics()["retries"] == 1


def test_client_retains_ordinary_same_origin_cookie():
    def handle(request):
        if request.url.path == "/start":
            return httpx.Response(200, headers={"Set-Cookie": "demo=fixture; Path=/example; Secure; HttpOnly"})
        assert request.url.path == "/example"
        assert request.headers["Cookie"] == "demo=fixture"
        return httpx.Response(200, json={})

    with httpx.Client(base_url="https://remax.example", transport=httpx.MockTransport(handle)) as client:
        http = HttpxClient(client, delay=0, retry=RetryPolicy(max_attempts=1, max_wait_seconds=0))
        http.request("GET", "/start")
        assert decode_json(http.request("GET", "/example")) == {}
        assert "cookie" not in json.dumps(http.metrics()).lower()


def test_adapter_retains_valid_rows_when_a_peer_is_missing_its_identity():
    data = reply("page1.json").json()
    data["@odata.count"] = len(data["value"])
    del data["value"][0]["content"]["ListingKey"]

    with httpx.Client(base_url="https://remax.example",
                      transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data))) as client:
        adapter = Remax(HttpxClient(client, delay=0, retry=RetryPolicy(max_attempts=1, max_wait_seconds=0)))
        assert len(list(adapter.discover(1, 20))) == len(data["value"]) - 1
        assert adapter.rejections == ["invalid_search_schema:value.0.content.ListingKey"]
