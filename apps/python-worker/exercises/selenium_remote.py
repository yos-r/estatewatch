"""One Remote WebDriver session against the controlled EstateWatch playground."""

import os

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.client_config import ClientConfig
from selenium.webdriver.support import expected_conditions as ec
from selenium.webdriver.support.ui import WebDriverWait


def main() -> None:
    endpoint = os.getenv("SELENIUM_URL", "http://selenium:4444")
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1440,900")
    options.page_load_strategy = "eager"
    config = ClientConfig(remote_server_addr=endpoint, timeout=25)
    browser = webdriver.Remote(command_executor=endpoint, options=options, client_config=config)
    try:
        browser.set_page_load_timeout(15)
        browser.set_script_timeout(3)
        browser.get("http://playground:8000/dynamic-listings/")
        wait = WebDriverWait(browser, timeout=6, poll_frequency=0.2)
        cards = wait.until(ec.presence_of_all_elements_located((By.CSS_SELECTOR, "#listings article[data-id]")))
        print(f"{browser.title} | {browser.current_url} | session allocated: {bool(browser.session_id)}")
        for card in cards:
            print(card.get_dom_attribute("data-id"), card.find_element(By.XPATH, "./h2").text,
                  card.find_element(By.CSS_SELECTOR, ".price").text)
    finally:
        browser.quit()


if __name__ == "__main__":
    main()
