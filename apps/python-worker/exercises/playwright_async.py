"""Independent asynchronous example against the local playground."""
import asyncio

from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as runtime:
        browser = await runtime.chromium.launch()
        try:
            async with await browser.new_context() as context:
                page = await context.new_page()
                await page.goto("http://playground:8000/dynamic-listings/", wait_until="domcontentloaded")
                heading = page.locator("#listings article h2").first
                await heading.wait_for(state="visible")
                print(await heading.inner_text())
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
