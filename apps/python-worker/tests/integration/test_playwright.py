"""Controlled browser tests. All navigation stays on the Docker playground."""
import os
from pathlib import Path
from socket import create_server
from threading import Event, Thread
from time import perf_counter
from urllib.parse import quote

import pytest

from estatewatch.browser.playwright_session import chromium
from estatewatch.reliability import proxy_environment
from estatewatch.sources.mubawab.parser import ENTRY_PATH

ORIGIN = "http://playground:8000"
DYNAMIC = ORIGIN + "/dynamic-listings/"
PIXEL = ORIGIN + "/reliability/pixel"


@pytest.fixture
def api():
    if os.getenv("ESTATEWATCH_TEST_PLAYWRIGHT") != "1":
        pytest.skip("Run the explicit Playwright lab target")
    from playwright import sync_api

    return sync_api


@pytest.mark.playwright_browser
def test_delayed_locators_and_dom_replacement(api):
    with chromium() as page:
        page.goto(DYNAMIC, wait_until="domcontentloaded")
        cards = page.locator("#listings").locator("article")
        first = cards.filter(has_text="El Menzah").first
        api.expect(cards).to_have_count(2)
        first.wait_for(state="attached")
        first.wait_for(state="visible")
        assert cards.nth(1).get_attribute("data-id") == "demo-102"
        assert first.locator("xpath=./h2").inner_text() == "Appartement à El Menzah"
        assert first.locator(".price").text_content() == "385 500 DT"
        handle = first.element_handle()
        page.get_by_role("button", name="Remplacer la première annonce").click()
        assert handle.evaluate("(node) => node.isConnected") is False
        handle.dispose()
        assert first.get_attribute("data-id") == "demo-101"
        page.get_by_role("button", name="Afficher plus").click()
        api.expect(page.get_by_text("Maison au Bardo", exact=True)).to_be_visible()
        assert cards.count() == 3
    assert page.is_closed()
    assert not page.context.browser.is_connected()


@pytest.mark.playwright_browser
def test_context_and_storage_isolation(api):
    with chromium() as page, page.context.browser.new_context(locale="fr-TN") as other:
        second = other.new_page()
        page.goto(DYNAMIC + "cookie/set")
        second.goto(DYNAMIC + "cookie/check")
        page.evaluate("() => {localStorage.setItem('demo','local'); sessionStorage.setItem('demo','session')}")
        assert page.evaluate("localStorage.getItem('demo')") == "local"
        assert page.evaluate("sessionStorage.getItem('demo')") == "session"
        assert second.evaluate("localStorage.getItem('demo')") is None
        assert second.evaluate("sessionStorage.getItem('demo')") is None
        assert second.evaluate("navigator.language") == "fr-TN"
        assert any(cookie["name"] == "estatewatch_demo" for cookie in page.context.cookies())
        assert other.cookies() == []
        assert page.context.storage_state()["origins"][0]["localStorage"][0]["name"] == "demo"


@pytest.mark.playwright_browser
def test_network_and_filtering(api):
    outcomes = []
    for filtered in (False, True):
        with chromium(filter_media=filtered) as page:
            requests, responses = [], []
            page.on("request", lambda req: requests.append((req.url, req.method, req.resource_type)))
            page.on("response", lambda res: responses.append((res.url, res.status)))
            started = perf_counter()
            with page.expect_response(lambda res: res.url.endswith("/mubawab/data")) as pending:
                page.goto(ORIGIN + ENTRY_PATH, wait_until="domcontentloaded")
            response = pending.value
            assert response.status == 200
            assert response.header_value("content-type").startswith("application/json")
            assert "fixture-101" in response.json()["html"]
            api.expect(page.locator("article").first).to_be_visible()
            page.wait_for_load_state("load")
            if not filtered:
                page.wait_for_function(
                    "url => performance.getEntriesByName(url).some(entry => entry.responseEnd > 0)",
                    arg=PIXEL, timeout=4_000,
                )
            bytes_transferred = page.evaluate("""() => [...performance.getEntriesByType('navigation'),
                ...performance.getEntriesByType('resource')].reduce((total, item) => total + item.transferSize, 0)""")
            image = page.locator("article img").first.get_attribute("data-src")
            assert image == "/reliability/pixel"
            assert (ORIGIN + "/dynamic-listings/mubawab/data", "GET", "fetch") in requests
            assert ((PIXEL, 200) in responses) is (not filtered)
            outcomes.append((bytes_transferred, len(requests), len(responses), round(1000 * (perf_counter() - started))))
    assert outcomes[1][0] < outcomes[0][0]
    print(f"Ordinary/filtered (transfer bytes, request events, responses, ms): {outcomes}")


@pytest.mark.playwright_browser
def test_timeouts_close_resources(api):
    with pytest.raises(api.TimeoutError):
        with chromium(navigation_ms=200) as page:
            page.route("**/held", lambda route: None)
            page.goto(ORIGIN + "/held")
    assert page.is_closed()
    assert not page.context.browser.is_connected()
    with chromium(timeout_ms=100) as page:
        artifacts = os.getenv("PLAYWRIGHT_TEST_ARTIFACTS") == "1"
        if artifacts:
            page.context.tracing.start(screenshots=True, snapshots=True)
        page.goto(ORIGIN + "/health")
        with pytest.raises(api.TimeoutError):
            page.locator("#missing").wait_for()
        if artifacts:
            destination = Path("/app/var/browser/playwright")
            destination.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=destination / "missing-selector.png")
            # Reconstruct a minimal diagnostic from known fixture fields instead of dumping the DOM.
            (destination / "missing-selector.html").write_text(
                "<!doctype html><p>Fixture health document. Expected selector: #missing</p>", encoding="utf-8",
            )
            page.context.tracing.stop(path=destination / "missing-selector.zip")


@pytest.mark.playwright_proxy
def test_authenticated_and_failed_proxy_routes(api):
    proxy, identifier = proxy_environment()
    assert proxy and identifier
    parsed_password = quote(os.environ["ESTATEWATCH_PROXY_PASSWORD"], safe="")
    # Construct a separate local credential for the deliberate negative case.
    bad_proxy = proxy.replace(f":{parsed_password}@", ":not-the-configured-password@")
    url = ORIGIN + "/reliability/browser"
    with chromium() as page:
        assert page.goto(url).status == 200
    with chromium(proxy=proxy) as page:
        assert page.goto(url).status == 200
        api.expect(page.locator("img")).to_have_count(1)
    with chromium(proxy=bad_proxy) as page:
        try:
            assert page.goto(url).status == 407
        except api.Error as failure:
            assert "ERR_INVALID_AUTH_CREDENTIALS" in str(failure) or "ERR_HTTP_RESPONSE_CODE_FAILURE" in str(failure)
    with chromium(proxy="http://proxy-a:1", navigation_ms=2_000) as page:
        with pytest.raises(api.Error, match="ERR_PROXY_CONNECTION_FAILED"):
            page.goto(url)
    accepted, finished = Event(), Event()
    with create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(5)

        def hold_proxy_connection():
            connection, _ = listener.accept()
            with connection:
                accepted.set()
                finished.wait(5)

        peer = Thread(target=hold_proxy_connection, daemon=True)
        peer.start()
        try:
            with chromium(proxy=f"http://127.0.0.1:{listener.getsockname()[1]}") as page:
                with pytest.raises(api.TimeoutError):
                    page.goto(url, timeout=350)
                assert accepted.is_set()
        finally:
            finished.set()
            peer.join(timeout=5)
