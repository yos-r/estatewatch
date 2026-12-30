<?php

declare(strict_types=1);

$path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
$mode = is_file('/tmp/fixture-mode') ? trim(file_get_contents('/tmp/fixture-mode')) : '';
if (in_array($path, ['/proprietes', '/recherche'], true)) {
    if (in_array($mode, ['retry', 'defer'], true)) {
        http_response_code($mode === 'defer' ? 429 : 503);
        if ($mode === 'defer') {
            header('Retry-After: 8');
        }
        echo 'fixture transient failure';
        return;
    }
    if ($mode === 'permanent') {
        echo '<html><body>Fixture changed layout</body></html>';
        return;
    }
    if ($mode === 'blocked') {
        http_response_code(403);
        return;
    }
}
if (is_string($path) && is_readable('/playground/mubawab-fixture.php')) {
    require '/playground/mubawab-fixture.php';
    if (mubawabFixture($path, $mode)) {
        return;
    }
}
switch ($path) {
    case '/health':
        echo 'ok';
        return;
    case '/proprietes':
        // Replace the repeated Vinci result with a second fictional listing.
        echo str_replace('id:900001,slug:"appartement-exemple"}],total:2',
            'id:900002,slug:"appartement-lent"}],total:2', file_get_contents('/fixtures/vinci/index.html'));
        return;
    case '/proprietes/appartement-exemple':
        $detail = file_get_contents('/fixtures/vinci/detail.html');
        echo $mode === 'vinci-price' ? str_replace('price_final:1200.375', 'price_final:1300.625', $detail) : $detail;
        return;
    case '/proprietes/appartement-lent':
        sleep(7);
        echo str_replace(['900001', 'appartement-exemple'], ['900002', 'appartement-lent'],
            file_get_contents('/fixtures/vinci/detail.html'));
        return;
    case '/recherche':
        readfile('/fixtures/immoland/index.html');
        return;
    case '/bien/details/900101-fixture':
        readfile('/fixtures/immoland/detail.html');
        return;
    default:
        http_response_code(404);
}
