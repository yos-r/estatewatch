<?php

declare(strict_types=1);

use EstateWatch\Browser\{BrowserConfig, BrowserSession};
use Facebook\WebDriver\WebDriverBy;
use Facebook\WebDriver\WebDriverExpectedCondition as Expected;
use Symfony\Component\DomCrawler\Crawler;

require dirname(__DIR__) . '/vendor/autoload.php';

$base = 'http://playground:8000/dynamic-listings/';
$selector = '#listings article[data-id]';
$static = $base . 'static';
$project = static function (string $html) use ($selector): array {
    return (new Crawler($html))->filter($selector)->each(static fn (Crawler $card): array => [
        $card->attr('data-id'), $card->filter('h2')->text(), $card->filter('.price')->text(),
    ]);
};
$clock = hrtime(true);
$curl = curl_init($static);
curl_setopt_array($curl, [CURLOPT_RETURNTRANSFER => true, CURLOPT_TIMEOUT => 10, CURLOPT_FOLLOWLOCATION => false]);
$html = curl_exec($curl);
$stats = curl_getinfo($curl);
if (!is_string($html) || $stats['http_code'] !== 200) {
    throw new RuntimeException('Controlled HTTP comparison request failed');
}
$directRecords = $project($html);
$http = ['duration_ms' => round(BrowserSession::elapsed($clock), 2), 'requests' => 1,
    'body_bytes' => strlen($html), 'listings' => count($directRecords)];

$clock = hrtime(true);
$browser = new BrowserSession(BrowserConfig::environment());
try {
    $browser->start();
    $browser->navigate($static);
    $driver = $browser->driver();
    $directClock = hrtime(true);
    $elements = $driver->findElements(WebDriverBy::cssSelector($selector));
    $perElement = [];
    foreach ($elements as $element) {
        $perElement[] = [$element->getAttribute('data-id'), $element->findElement(WebDriverBy::xpath('./h2'))->getText(),
            $element->findElement(WebDriverBy::cssSelector('.price'))->getText()];
    }
    $elementMs = round(BrowserSession::elapsed($directClock), 2);
    $snapshotClock = hrtime(true);
    $snapshot = $project($browser->html());
    $snapshotMs = round(BrowserSession::elapsed($snapshotClock), 2);

    $browser->navigate($base);
    $browser->wait(Expected::presenceOfElementLocated(WebDriverBy::cssSelector($selector)), $selector);
    $dynamicHtml = $browser->html();
    $dynamicRecords = $browser->parse(static fn () => $project($dynamicHtml));
    if (count($directRecords) !== 2 || $dynamicRecords !== $directRecords || $snapshot !== $directRecords || $perElement !== $directRecords) {
        throw new RuntimeException('Controlled browser and HTTP projections disagree');
    }
    $navigation = $driver->executeScript(<<<'JS'
        const entries = [...performance.getEntriesByType('navigation'), ...performance.getEntriesByType('resource')];
        return {
            ready_state: document.readyState,
            scroll_height: document.documentElement.scrollHeight,
            timing_entries: entries.length,
            transfer_bytes: entries.reduce((sum, entry) => sum + entry.transferSize, 0),
            decoded_body_bytes: entries.reduce((sum, entry) => sum + entry.decodedBodySize, 0)
        };
        JS);
    $async = $browser->perform('async script', fn () => $driver->executeAsyncScript(
        'const done = arguments[arguments.length - 1]; setTimeout(() => done(arguments[0]), 25);', ['completed']));
    if ($async !== 'completed') {
        throw new RuntimeException('Controlled asynchronous WebDriver script did not return');
    }
} finally {
    $browser->quit();
}
echo json_encode([
    'direct_http_static' => $http,
    'same_browser_static_extraction' => ['element_commands' => 1 + 5 * count($elements), 'element_ms' => $elementMs,
        'snapshot_commands' => 1, 'snapshot_ms' => $snapshotMs],
    'browser_static_and_dynamic' => $browser->metrics() + ['duration_ms' => round(BrowserSession::elapsed($clock), 2),
        'dynamic_listings' => count($dynamicRecords), 'dynamic_navigation' => $navigation],
], JSON_PRETTY_PRINT | JSON_THROW_ON_ERROR), PHP_EOL;
