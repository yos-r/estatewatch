<?php

declare(strict_types=1);

$path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
header('Content-Type: text/html; charset=utf-8');
switch ($path) {
    case '/health':
        echo 'ok';
        return;
    case '/dynamic-listings/':
        require __DIR__ . '/dynamic-listings.php';
        return;
    case '/dynamic-listings/exercise':
        require __DIR__ . '/exercise.php';
        return;
    case '/dynamic-listings/failed':
        echo '<!doctype html><title>Failed rendering</title><h1>Fictional listing service unavailable</h1>';
        return;
    case '/dynamic-listings/cookie/set':
        setcookie('estatewatch_demo', 'fictional', [
            'path' => '/dynamic-listings/cookie', 'expires' => time() + 300, 'httponly' => true, 'samesite' => 'Lax',
        ]);
        echo '<!doctype html><title>Cookie setup</title><p>Test cookie set</p>';
        return;
    case '/dynamic-listings/cookie/check':
        echo '<!doctype html><title>Cookie check</title><p id="cookie-state">'
            . (isset($_COOKIE['estatewatch_demo']) ? 'present' : 'absent') . '</p>';
        return;
    case '/dynamic-listings/cookie/expire':
        setcookie('estatewatch_demo', '', [
            'path' => '/dynamic-listings/cookie', 'expires' => time() - 60, 'httponly' => true, 'samesite' => 'Lax',
        ]);
        echo '<!doctype html><title>Cookie expiration</title><p>Expiration sent</p>';
        return;
    case '/dynamic-listings/static':
        readfile(__DIR__ . '/static-listings.html');
        return;
    case '/vendre/immeubles/nord-est-ne/grand-tunis.html':
        readfile('/fixtures/index.html');
        return;
    case '/vendre/immeubles/nord-est-ne/grand-tunis.html/pag-2':
        readfile('/fixtures/page2.html');
        return;
    case '/vendre/appartement/grand-tunis/ariana/910001.html':
        readfile('/fixtures/detail.html');
        return;
    case '/vendre/villa/grand-tunis/ariana/910002.html':
        readfile('/fixtures/detail2.html');
        return;
    case '/dynamic-listings/denied':
        http_response_code(403);
        echo '<!doctype html><title>Access denied</title><h1>Access denied</h1>';
        return;
}
require __DIR__ . '/mubawab-fixture.php';
if (is_string($path) && mubawabFixture($path)) {
    return;
}
require __DIR__ . '/reliability.php';
if (is_string($path) && reliabilityScenario($path)) {
    return;
}
http_response_code(404);
echo '<!doctype html><title>Page not found</title>';
