<?php

declare(strict_types=1);

$path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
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
        readfile('/fixtures/vinci/detail.html');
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
