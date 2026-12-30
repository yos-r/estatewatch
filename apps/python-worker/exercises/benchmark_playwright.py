"""Compare one cold session per framework against the same two dynamic cards."""
import json
import os
from time import perf_counter

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait

from estatewatch.browser.playwright_session import chromium

URL = "http://playground:8000/dynamic-listings/"
SELECTOR = "#listings article[data-id]"
PROJECTION = """() => [...document.querySelectorAll('#listings article[data-id]')].map(card =>
    [card.dataset.id, card.querySelector('h2').innerText, card.querySelector('.price').innerText])"""
TRAFFIC = """() => {
    const entries = [...performance.getEntriesByType('navigation'), ...performance.getEntriesByType('resource')];
    return {timing_entries: entries.length, transfer_bytes: entries.reduce((n, e) => n + e.transferSize, 0)};
}"""


def run(started, navigate, ready, evaluate):
    launched = perf_counter()
    navigate()
    navigated = perf_counter()
    ready()
    rendered = perf_counter()
    cards = evaluate(PROJECTION)
    extracted = perf_counter()
    phases = [started, launched, navigated, rendered, extracted]
    metrics = {
        key: round(1000 * (end - begin), 2)
        for key, begin, end in zip(("startup_ms", "navigation_ms", "ready_ms", "extraction_ms"), phases, phases[1:])
    }
    return cards, {**metrics, **evaluate(TRAFFIC), "total_ms": round(1000 * (extracted - started), 2)}


started = perf_counter()
with chromium() as page:
    playwright_cards, playwright = run(
        started, lambda: page.goto(URL, wait_until="domcontentloaded"),
        lambda: page.locator(SELECTOR).first.wait_for(state="visible"), page.evaluate,
    )

options = webdriver.ChromeOptions()
options.page_load_strategy = "eager"
options.add_argument("--headless")
started = perf_counter()
with webdriver.Remote(os.environ["SELENIUM_URL"], options=options) as driver:
    selenium_cards, selenium = run(
        started, lambda: driver.get(URL),
        lambda: WebDriverWait(driver, 10, poll_frequency=0.1).until(
            EC.visibility_of_element_located((By.CSS_SELECTOR, SELECTOR))),
        lambda function: driver.execute_script(f"return ({function})();"),
    )

assert len(playwright_cards) == 2 and playwright_cards == selenium_cards
print(json.dumps({"playwright": playwright, "selenium_remote": selenium, "listings": len(playwright_cards)}))
