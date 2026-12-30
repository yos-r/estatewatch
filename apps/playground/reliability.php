<?php

declare(strict_types=1);

// Fictional routes only. The router binds the service to a loopback host port.
function reliabilityScenario(string $path): bool
{
    if (preg_match('~^/bien/details/(8[0-9]{11})[12]-fictional$~D', $path, $parts)) {
        $id = substr($parts[0], strlen('/bien/details/'), 13);
        $statePath = sys_get_temp_dir() . '/estatewatch-listings-' . $parts[1];
        $scenario = is_file($statePath) ? trim(file_get_contents($statePath)) : 'base';
        if ($scenario === 'partial' && str_ends_with($id, '2')) {
            http_response_code(503);
            echo '<p>Controlled detail failure</p>';
            return true;
        }
        $title = $scenario === 'missing' && str_ends_with($id, '2') ? '' : '<h1>Appartement fictif</h1>';
        $price = reliabilityPrice($scenario);
        echo "<section class='im-detail-top'><div class='im-detail-heading'>
            <span class='im-kicker'>Vente · Appartement</span>$title
            <div class='im-detail-price'>$price</div></div>
            <div class='im-property-actions' data-property-id='$id'></div></section>";
        return true;
    }
    if (preg_match('~^/reliability/collection/(8[0-9]{11})/(base|changed|partial|missing|duplicate|empty|redesign|no-price|transient)$~D', $path, $parts)) {
        [, $key, $scenario] = $parts;
        if ($scenario === 'transient' && reliabilityAttempt($key, 'collection') <= 2) {
            http_response_code(500);
            echo '<p>Controlled index failure</p>';
            return true;
        }
        if ($scenario === 'redesign') {
            echo '<div class="new-results">Résultats fictifs</div>';
            return true;
        }
        $ids = match ($scenario) {
            'empty' => [],
            'partial', 'missing' => [1, 2],
            'duplicate' => [1, 1],
            default => [1],
        };
        file_put_contents(sys_get_temp_dir() . '/estatewatch-listings-' . $key, $scenario, LOCK_EX);
        $price = reliabilityPrice($scenario);
        echo '<div class="im-results">';
        foreach ($ids as $id) {
            $externalId = $key . $id;
            echo "<article class='immoland-property-card'>
                <h3 class='card-title'><a href='/bien/details/$externalId-fictional'>Appartement fictif</a></h3>
                <div class='im-property-actions' data-property-id='$externalId'></div>
                <span class='property-badge'>Vente</span><div class='card-bottom'><strong>$price</strong></div>
                </article>";
        }
        echo '</div>';
        return true;
    }

    if (!preg_match('~^/reliability/([a-z0-9-]+)$~D', $path, $match)) {
        return false;
    }
    header('Cache-Control: no-store');
    $mode = $match[1];
    if (in_array($mode, ['reset', 'transient', 'rate'], true)) {
        $key = $_GET['case'] ?? 'default';
        if (!is_string($key) || !preg_match('/^[a-z0-9-]{1,48}$/D', $key)) {
            http_response_code(400);
            return true;
        }
        $attempt = reliabilityAttempt($key, $mode);
        if ($mode === 'transient' && $attempt <= 2) {
            http_response_code(500);
        }
        if ($mode === 'rate' && $attempt === 1) {
            http_response_code(429);
            header('Retry-After: 1');
        }
    }
    switch ($mode) {
        case '504':
        case '503':
        case '403':
        case '404':
            http_response_code((int) $mode);
            break;
        case 'slow':
            usleep(600000);
            break;
        case 'redirect':
            http_response_code(302);
            header('Location: /reliability/ok');
            break;
        case 'invalid-json':
        case 'empty-json':
        case 'missing-fields':
            header('Content-Type: application/json');
            echo match ($mode) {
                'invalid-json' => '{bad fixture',
                'empty-json' => '{"@odata.count":0,"value":[]}',
                'missing-fields' => '{"listings":[{"price":"300000.000"}]}',
            };
            return true;
        case 'payload':
            echo "<p>" . str_repeat('x', 32 * 1024) . "</p>";
            return true;
        case 'browser':
            echo '<!doctype html><title>Local proxy browser</title><h1 id="browser-proxy">Ready</h1>'
                . '<img src="/reliability/pixel" alt="">';
            return true;
        case 'pixel':
            header('Content-Type: image/gif');
            echo base64_decode('R0lGODlhAQABAAAAACw=');
            return true;
        case 'ok':
        case 'html-instead':
        case 'reset':
        case 'rate':
        case 'transient':
            break;
        default:
            http_response_code(404);
    }
    echo '<!doctype html><title>EstateWatch reliability lab</title><p id="lab-result">Fictional success</p>';
    return true;
}

function reliabilityAttempt(string $key, string $mode): int
{
    $state = fopen(sys_get_temp_dir() . '/estatewatch-' . $key, 'c+');
    flock($state, LOCK_EX);
    $counts = json_decode(stream_get_contents($state), true) ?? [];
    $attempt = ($counts[$mode] ?? 0) + 1;
    $counts[$mode] = $attempt;
    rewind($state);
    ftruncate($state, 0);
    fwrite($state, json_encode($mode === 'reset' ? [] : $counts, JSON_THROW_ON_ERROR));
    fclose($state);
    return $attempt;
}

function reliabilityPrice(string $scenario): string
{
    return match ($scenario) {
        'changed', 'partial', 'missing' => '280000 DT',
        'no-price' => '',
        default => '300000 DT',
    };
}
