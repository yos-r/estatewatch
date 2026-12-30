<?php

declare(strict_types=1);

// 
use EstateWatch\Browser\{BrowserConfig, BrowserSession};
use EstateWatch\Normalization\Terms;
use Facebook\WebDriver\WebDriverBy;
use Symfony\Component\DomCrawler\Crawler;

require dirname(__DIR__) . '/vendor/autoload.php';
// require a browser session
$session = new BrowserSession(BrowserConfig::environment());
# grab the listings from the dynamic listings exercise page, and parse them into an array of records with id, title, and price
$readBatch = static function () use ($session): array {
    # WAIT for the property results container to be visible and not busy, indicating that the listings have been loaded
    $ready = WebDriverBy::cssSelector('#property-results[aria-busy="false"]');
    $session->wait(static fn ($driver) => $driver->findElements($ready), 'Wait for listing batch');
    #once ready: grab the listings from the property results container, and parse them into an array of records with id, title, and price
    $cards = (new Crawler($session->html()))->filter('#property-results article[data-reference]');
    $records = $cards->each(static fn (Crawler $card): array => [
        'id' => $card->attr('data-reference'), # grab the id from data-reference attribute of article item
        'title' => $card->filter('h2')->text(''), # grab the title from h2 elelmnt of articleitem
        'price' => Terms::money($card->filter('.asking-price')->text('')), # grab the price from the asking-price class of article item and normalize it to a float
    ]);
    return array_column($records, null, 'id');
};
# as a result of the above, we will have an array of records with id, title, and price, keyed by id, which we can then use to compare with the next batch of listings to see if there are any new listings or if any listings have been removed
$jsonFlags = JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE;

try {
    # start the session, navigate to page with dyanmic listings
    $session->start();
    $page = $session->navigate('http://playground:8000/dynamic-listings/exercise');
    echo $page['title'], PHP_EOL;
    # read the first batch of listings > json
    $records = $readBatch();
    echo json_encode(array_values($records), $jsonFlags), PHP_EOL;
    # click on the load more button , 3 times
    # the selector means find the button that is a sibling of the property-results container, and has type="button"
    $more = WebDriverBy::cssSelector('#property-results + button[type="button"]');
    for ($clicks = 0; $clicks < 3; $clicks++) {
        $button = $session->driver()->findElements($more)[0] ?? null;
        if ($button === null || !$button->isEnabled()) {
            break;
        }
        # click on the load more button

        $button->click();
        $newRecords = array_diff_key($readBatch(), $records);
        if ($newRecords === []) { # exit loop if there are no new elements 
            break;
        }
        $records += $newRecords;
    }
    # output the final list of records as json
    echo json_encode(array_values($records), $jsonFlags), PHP_EOL;
} finally {
    $session->quit();
}
