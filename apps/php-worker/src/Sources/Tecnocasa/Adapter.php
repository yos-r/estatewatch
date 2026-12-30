<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Tecnocasa;

use EstateWatch\Browser\{BrowserException, BrowserSession};
use EstateWatch\Sources\ListingAdapter;
use Facebook\WebDriver\Remote\RemoteWebDriver;
use Facebook\WebDriver\WebDriverBy;
use GuzzleHttp\Psr7\Uri;
use UnexpectedValueException;

final class Adapter implements ListingAdapter
{
    private ?int $lastNavigation = null;

    public function __construct(
        private readonly BrowserSession $browser,
        private readonly Parser $parser,
        private readonly string $entryPoint,
        private readonly int $limit,
        private readonly int $delayMs,
    ) {
        $entry = new Uri($entryPoint);
        if ($entry->getPath() !== Parser::INDEX_PATH || $entry->getQuery() !== '' || $entry->getFragment() !== ''
            || $entry->getUserInfo() !== '' || $entry->getHost() === '' || !in_array($entry->getScheme(), ['http', 'https'], true)
            || $limit < 1 || $limit > 20 || $delayMs < 0 || $delayMs > 10000) {
            throw new \InvalidArgumentException('Invalid Tecnocasa entry point, limit or pacing');
        }
    }

    public function discover(int $maxPages): iterable
    {
        $next = $this->entryPoint;
        $seen = [];
        for ($page = 1; $next !== null && $page <= min($maxPages, 2); $page++) {
            $this->navigate($next);
            $this->browser->wait(static fn (RemoteWebDriver $driver) => $driver->executeScript(<<<'JS'
                const [headingSelector, cardSelector, pageSelector, expected] = arguments;
                const heading = document.querySelector(headingSelector);
                const first = document.querySelector(cardSelector + ' > a[href] .estate-card-title');
                const pagination = document.querySelector(pageSelector);
                const active = pagination?.querySelector('a.active');
                return heading && /en vente.*grand tunis/i.test(heading.textContent)
                    && !!first?.getClientRects().length && getComputedStyle(first).visibility === 'visible'
                    && (active ? active.textContent.trim() === String(expected) : !pagination && expected === 1);
                JS, [Parser::RESULT_HEADING, Parser::CARDS, Parser::PAGINATION, $page]),
                'visible Grand Tunis sale cards and active page ' . $page . ' in ' . Parser::PAGINATION);
            $html = $this->browser->html();
            $cards = $this->browser->parse(fn () => $this->parser->index($html, $next));
            $new = 0;
            foreach ($cards as $card) {
                if (isset($seen[$card['id']])) {
                    if ($seen[$card['id']]['url'] !== $card['url']) {
                        throw new UnexpectedValueException('Duplicate Tecnocasa ID with conflicting detail URLs');
                    }
                    continue;
                }
                $seen[$card['id']] = $card;
                $new++;
                if (count($seen) >= $this->limit) {
                    break 2;
                }
            }
            if ($new === 0 || $page === min($maxPages, 2)) {
                break;
            }
            $next = $this->nextPage($page);
        }
        return array_values($seen);
    }

    public function detail(array $candidate): array
    {
        Parser::identity($this->entryPoint, $candidate['url']);
        $this->navigate($candidate['url']);
        $this->browser->wait(static fn (RemoteWebDriver $driver) => $driver->executeScript(<<<'JS'
            const [title, content] = arguments;
            return Array.from(document.querySelectorAll(title)).some(node =>
                node.getClientRects().length && getComputedStyle(node).visibility === 'visible'
                && node.textContent.trim()) && !!document.querySelector(content);
            JS, [Parser::DETAIL_TITLE, Parser::DETAIL_CONTENT]),
            'visible ' . Parser::DETAIL_TITLE . ' and ' . Parser::DETAIL_CONTENT);
        $html = $this->browser->html();
        return $this->browser->parse(fn () => $this->parser->detail($html, $candidate['url'])) + ['card' => $candidate];
    }

    private function nextPage(int $page): ?string
    {
        return $this->browser->perform('read pagination link', function () use ($page): ?string {
            $driver = $this->browser->driver();
            $selector = Parser::PAGINATION . ' a.active';
            $active = $driver->findElements(WebDriverBy::cssSelector($selector))[0] ?? null;
            if ($active === null) {
                return null;
            }
            $number = $page + 1;
            $links = $active->findElements(WebDriverBy::xpath(
                "./parent::li/following-sibling::li[1][not(contains(concat(' ', normalize-space(@class), ' '), ' disabled '))]"
                . "/a[normalize-space(.)='$number' and @href and not(@aria-disabled='true')]"
            ));
            $link = $links[0] ?? null;
            if ($link === null || !$link->isDisplayed() || !$link->isEnabled()) {
                return null;
            }
            $href = Parser::resolve($this->entryPoint, $link->getAttribute('href'));
            if ($href !== $this->entryPoint . '/pag-' . $number) {
                throw new BrowserException('unexpected_page_structure', 'pagination', 'next link moved outside search sequence');
            }
            return $href;
        });
    }

    private function navigate(string $url): void
    {
        if ($this->lastNavigation !== null) {
            $remaining = $this->delayMs - BrowserSession::elapsed($this->lastNavigation);
            if ($remaining > 0) {
                usleep((int) ceil(1000 * $remaining));
            }
        }
        $this->lastNavigation = hrtime(true);
        $current = $this->browser->navigate($url);
        if ($current['url'] !== $url || trim($current['title']) === '') {
            throw new BrowserException('unexpected_page_structure', 'navigate', 'URL changed outside the expected route or title missing');
        }
    }
}
