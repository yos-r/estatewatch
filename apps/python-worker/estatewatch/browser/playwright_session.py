"""One synchronous Chromium process, context and page per collection."""
from contextlib import ExitStack, contextmanager
from urllib.parse import unquote, urlsplit

from estatewatch.reliability import FetchError


def chromium_proxy(proxy):
    if not proxy:
        return None
    parts = urlsplit(proxy)
    settings = {"server": f"{parts.scheme}://{parts.netloc.rsplit('@', 1)[-1]}"}
    if parts.username is not None:
        settings.update(username=unquote(parts.username), password=unquote(parts.password or ""))
    return settings


@contextmanager
def chromium(*, proxy=None, headless=True, timeout_ms=15_000, navigation_ms=15_000,
             user_agent=None, filter_media=False):
    # Import lazily so ordinary HTTP commands and parser tests can run without Playwright.
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise FetchError("browser_configuration_failure") from None

    with ExitStack() as resources:
        try:
            runtime = resources.enter_context(sync_playwright())
            browser = runtime.chromium.launch(
                headless=headless, proxy=chromium_proxy(proxy), timeout=navigation_ms,
            )
            resources.callback(browser.close)
            context = browser.new_context(user_agent=user_agent, accept_downloads=False, service_workers="block")
            resources.callback(context.close)
            if filter_media:
                context.route("**/*", lambda route: (
                    route.abort() if route.request.resource_type in {"image", "font", "media"}
                    else route.continue_()
                ))
            context.set_default_timeout(timeout_ms)
            context.set_default_navigation_timeout(navigation_ms)
            page = context.new_page()
            resources.callback(page.close)
        except (Error, OSError) as failure:
            missing = "Executable doesn't exist" in str(failure) or "Host system is missing" in str(failure)
            raise FetchError("browser_configuration_failure" if missing else "browser_unavailable") from None
        yield page
