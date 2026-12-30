<?php

declare(strict_types=1);

function mubawabFixture(string $path, string $mode = ''): bool
{
    $scope = '/fr/cc/immobilier-a-vendre:tw:74639,76008,95367';
    $prefix = '/dynamic-listings/mubawab/';
    $titles = ['fixture-101' => 'Appartement S+2 de démonstration', 'fixture-102' => 'Villa de démonstration',
        'fixture-103' => 'Maison de démonstration'];
    $price = in_array($mode, ['mubawab-price', 'mubawab-partial', 'mubawab-repeat'], true)
        ? '386 500,125 TND' : '385 500,125 TND';
    if ($path === $prefix . 'data') {
        header('Content-Type: application/json');
        $first = '<article data-id="fixture-101" data-promoted><h2>'
            . "<a href=\"{$prefix}detail/fixture-101\">{$titles['fixture-101']}</a></h2>"
            . "<p class=\"price\">$price</p>"
            . '<img loading="lazy" data-src="/reliability/pixel" src="/reliability/pixel"></article>';
        $card = static fn (string $id): string =>
            "<article data-id=\"$id\"><h2><a href=\"{$prefix}detail/$id\">{$titles[$id]}</a></h2></article>";
        $second = ($_GET['step'] ?? '') === '2';
        $html = $mode === 'mubawab-empty' ? '<p data-empty>Aucun résultat fictif</p>'
            : ($second ? $first . ($mode === 'mubawab-repeat' ? '' : $card('fixture-103'))
                : $first . $first . $card('fixture-102') . "<a href=\"$scope?step=2\">Page suivante</a>");
        echo json_encode(['html' => $html], JSON_THROW_ON_ERROR);
        return true;
    }
    if ($path === $scope) {
        if ($mode === 'mubawab-timeout') {
            sleep(8);
        }
        echo '<!doctype html><meta charset="utf-8"><title>Fictional sales exercise</title>'
            . '<h1>Ventes fictives</h1><main data-demo-results aria-label="Annonces fictives"></main>'
            . '<p role="status">Chargement</p><script>'
            . 'const main = document.querySelector("main");'
            . 'setTimeout(async () => {'
            . 'const result = await fetch("/dynamic-listings/mubawab/data" + location.search);'
            . 'main.innerHTML = (await result.json()).html; main.dataset.ready = "true";'
            . 'document.querySelector("[role=status]").hidden = true;'
            . '}, 250);</script>';
        return true;
    }
    if (str_starts_with($path, $prefix . 'detail/')) {
        $id = basename($path);
        if (!isset($titles[$id]) || ($mode === 'mubawab-partial' && $id === 'fixture-102')) {
            http_response_code(404);
            return true;
        }
        echo "<!doctype html><meta charset=\"utf-8\"><title>Fictional detail</title>"
            . "<main data-demo-detail=\"$id\"><h1>{$titles[$id]}</h1><p data-field=\"transaction\">Vente</p>";
        if ($id === 'fixture-101') {
            echo "<p data-field=\"price\">$price</p><p data-field=\"category\">Appartement</p>"
                . '<p data-field="reference">DEMO-101</p><p data-field="locality">Quartier fictif</p>'
                . '<p data-field="description">Logement fictif pour le laboratoire.</p>'
                . '<p data-field="surface">110 m²</p><p data-field="rooms">3</p><p data-field="bedrooms">2</p>'
                . '<p data-amenity>Ascenseur</p><img data-src="/reliability/pixel" src="/reliability/pixel">';
        } elseif ($id === 'fixture-102') {
            echo '<p data-field="category">Villa</p><p data-field="price">Prix sur demande</p>';
        }
        echo '</main>';
        return true;
    }
    return false;
}
