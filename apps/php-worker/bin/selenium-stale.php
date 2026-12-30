<?php

declare(strict_types=1);

use EstateWatch\Browser\{BrowserConfig, BrowserSession};
use Facebook\WebDriver\Exception\StaleElementReferenceException;
use Facebook\WebDriver\WebDriverBy;
use Facebook\WebDriver\WebDriverExpectedCondition as Expected;

require dirname(__DIR__) . '/vendor/autoload.php';

$session = new BrowserSession(BrowserConfig::environment());
$firstCard = WebDriverBy::cssSelector('#listings article[data-id]');
$replace = WebDriverBy::id('replace');

try {
    $session->start();
    $session->navigate('http://playground:8000/dynamic-listings/');

    $button = $session->wait(Expected::elementToBeClickable($replace), 'Replace button is ready');
    $card = $session->driver()->findElement($firstCard);
    echo 'Before: ', $card->getAttribute('data-id'), PHP_EOL, $card->getText(), PHP_EOL;
    $button->click();

    if (($argv[1] ?? '') === '--reproduce') {
        try {
            $card->getText();
        } catch (StaleElementReferenceException) {
            echo 'Reproduced StaleElementReferenceException', PHP_EOL;
            return;
        }
        throw new RuntimeException('Expected the saved card reference to be stale');
    }

    $session->wait(Expected::stalenessOf($card), 'Original card was replaced');
    $freshCard = $session->wait(Expected::visibilityOfElementLocated($firstCard), 'Replacement card is visible');
    echo 'After: ', $freshCard->getAttribute('data-id'), PHP_EOL, $freshCard->getText(), PHP_EOL;
} finally {
    $session->quit();
}
