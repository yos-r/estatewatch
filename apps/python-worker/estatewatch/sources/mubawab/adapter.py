"""Run-scoped browser acquisition and the local Mubawab exercise adapter."""
from contextlib import contextmanager
from time import monotonic
from urllib.parse import urlsplit

from estatewatch.browser.playwright_session import chromium
from estatewatch.normalization import absolute_url
from estatewatch.reliability import FetchError, RequestPolicy, safe_url, status_failure
from estatewatch.sources.mubawab.parser import (
    CARD, DETAIL, ENTRY_PATH, FIXTURE_ORIGIN, RESULTS, ParseError, parse_card, parse_detail,
)


class Mubawab:
    origin = FIXTURE_ORIGIN

    def __init__(self, source, delay, proxy, proxy_id, user_agent, filter_media):
        if source.entry_point != self.origin + ENTRY_PATH or source.base_url != self.origin:
            raise FetchError("access_denied")
        self.source = source
        self.options = dict(proxy=proxy, user_agent=user_agent, filter_media=filter_media,
                            timeout_ms=int(source.read_timeout * 1000),
                            navigation_ms=int(source.connect_timeout * 1000))
        self.policy = RequestPolicy(source.retry, delay, proxy_id=proxy_id)
        self.proxied = proxy is not None
        self.duplicates = self.invalid_cards = self.browser_requests = 0
        self.repeated_page = False

    @contextmanager
    def session(self):
        with chromium(**self.options) as page:
            from playwright.sync_api import Error, TimeoutError

            self.page = page
            page.on("request", self._count_request)
            page.route("**/*", self._route)
            try:
                yield
            except TimeoutError:
                raise FetchError("parsing_failure") from None
            except Error as failure:
                raise FetchError(self.browser_error(failure)) from None

    def _count_request(self, request):
        self.browser_requests += 1

    def _route(self, route):
        # The exercise only uses its local origin. Page routes take precedence over context routes.
        parts = urlsplit(route.request.url)
        if (parts.scheme, parts.netloc) != urlsplit(self.origin)[:2]:
            route.abort()
        else:
            route.fallback()

    def browser_error(self, error):
        message = str(error)
        proxy_auth_errors = ("ERR_INVALID_AUTH_CREDENTIALS", "ERR_PROXY_AUTH", "ERR_HTTP_RESPONSE_CODE_FAILURE")
        if self.proxied and any(code in message for code in proxy_auth_errors):
            return "proxy_authentication_failure"
        if "ERR_PROXY_CONNECTION_FAILED" in message or "ERR_TUNNEL_CONNECTION_FAILED" in message:
            return "proxy_connection_failure"
        if self.page.is_closed() or "Target closed" in message or "crash" in message.lower():
            return "browser_unavailable"
        if "ERR_CERT_" in message:
            return "tls_failure"
        if "ERR_CONNECTION_REFUSED" in message:
            return "connection_refused"
        return "connection_failure"

    def metrics(self):
        return {**self.policy.metrics(), "browser_requests": self.browser_requests}

    def navigate(self, url, ready):
        from playwright.sync_api import Error, TimeoutError

        def operation(remaining):
            status = None
            retry_after = None
            phase = "navigation"
            start = monotonic()
            try:
                response = self.page.goto(url, wait_until="domcontentloaded",
                                          timeout=max(1, min(remaining * 1000, self.options["navigation_ms"])))
                if response is None:
                    raise FetchError("unexpected_content_type")
                status = response.status
                self.policy.received(status, 0)
                retry_after = response.header_value("retry-after")
                if status >= 400:
                    raise status_failure(status)
                if response.url != url or self.page.url != url:
                    raise FetchError("redirect")
                content_type = (response.header_value("content-type") or "").lower().partition(";")[0].strip()
                if content_type not in {"text/html", "application/xhtml+xml"}:
                    raise FetchError("unexpected_content_type")
                title = self.page.title().casefold()
                if any(marker in title for marker in ("access denied", "just a moment", "verify you are human")):
                    raise FetchError("access_denied")
                phase = "readiness"
                left_ms = (remaining - (monotonic() - start)) * 1000
                self.page.locator(ready).wait_for(
                    state="visible", timeout=max(1, min(left_ms, self.options["timeout_ms"])),
                )
                return None, None, status, retry_after
            except TimeoutError:
                category = "connect_timeout" if phase == "navigation" else "parsing_failure"
            except Error as error:
                category = self.browser_error(error)
            except FetchError as failure:
                return None, failure, status, retry_after
            if self.policy.logger:
                self.policy.logger.warning("browser_operation_failed", extra={"event_context": {
                    **self.policy.context, "url": safe_url(url), "phase": phase, "selector": ready,
                    "category": category, "duration_ms": round((monotonic() - start) * 1000),
                }})
            return None, FetchError(category, status), status, retry_after

        self.policy.run(url, operation, method="browser_navigation")

    def discover(self, pages, limit):
        # Finish bounded discovery before repurposing the same page for details.
        url = self.source.entry_point
        cards = {}
        page_limit = min(pages, self.source.max_pages)
        listing_limit = min(limit, self.source.max_listings)
        for page_number in range(1, page_limit + 1):
            self.navigate(url, RESULTS + '[data-ready="true"]')
            container = self.page.locator(RESULTS)
            nodes = container.locator(CARD)
            before = len(cards)
            for index in range(nodes.count()):
                try:
                    card = parse_card(nodes.nth(index).evaluate("(node) => node.outerHTML"), url)
                except ParseError:
                    self.invalid_cards += 1
                    continue
                if card.external_id in cards:
                    self.duplicates += 1
                    continue
                cards[card.external_id] = card
                if len(cards) >= listing_limit:
                    return cards.values()
            if len(cards) == before:
                if before:
                    self.repeated_page = True
                elif not self.invalid_cards and not container.locator("[data-empty]").count():
                    raise ParseError("missing_results_or_empty_state")
                break
            if page_number == page_limit:
                break
            next_link = container.get_by_role("link", name="Page suivante", exact=True)
            if not next_link.count() or not next_link.is_enabled():
                break
            href = next_link.get_attribute("href")
            next_url = absolute_url(url, href)
            if next_url == url:
                self.repeated_page = True
                break
            # This parameter was defined by the local exercise. Live pagination is unknown.
            if next_url != self.source.entry_point + "?step=2":
                raise ParseError("pagination_scope_mismatch")
            url = next_url
        return cards.values()

    def detail(self, card):
        self.navigate(card.url, DETAIL)
        return parse_detail(self.page.locator(DETAIL).evaluate("(node) => node.outerHTML"), card)
