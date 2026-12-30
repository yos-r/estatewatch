<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Tecnocasa;

use DOMText;
use EstateWatch\Normalization\Terms;
use GuzzleHttp\Psr7\Uri;
use GuzzleHttp\Psr7\UriResolver;
use Symfony\Component\DomCrawler\Crawler;
use UnexpectedValueException;

final class Parser
{
    public const CARDS = '.result-list .estates-list > .estate-card';
    public const CARD_TITLE = '.estate-card-title';
    public const RESULT_HEADING = '.result-list h1.estates-list-title';
    public const PAGINATION = '.result-list ul.pagination';
    public const DETAIL_TITLE = '.estate-detail h1.estate-title';
    public const DETAIL_CONTENT = '.estate-detail .estate-content';
    public const INDEX_PATH = '/vendre/immeubles/nord-est-ne/grand-tunis.html';

    public function index(string $html, string $pageUrl): array
    {
        $page = new Crawler($html);
        $cards = $page->filter(self::CARDS);
        if ($cards->count() === 0) {
            throw new UnexpectedValueException('Missing Tecnocasa rendered listing cards');
        }
        return $cards->each(function (Crawler $card) use ($pageUrl): array {
            $title = $card->filter(self::CARD_TITLE);
            $href = $title->count() ? $title->ancestors()->filter('a[href]')->first()->attr('href', null) : null;
            if ($href === null || ($name = self::text($title)) === null) {
                throw new UnexpectedValueException('Tecnocasa card is missing its title or detail link');
            }
            $url = self::resolve($pageUrl, $href);
            $identity = self::identity($pageUrl, $url);
            return $identity + [
                'url' => $url, 'title' => $name,
                'location' => self::text($card->filter('.estate-card-subtitle')),
                'price' => self::text($card->filter('.estate-card-current-price')),
                'rooms' => self::text($card->filter('.estate-card-rooms')),
                'area' => self::text($card->filter('.estate-card-surface')),
            ];
        });
    }

    public function detail(string $html, string $url): array
    {
        $page = new Crawler($html);
        $title = self::text($page->filter(self::DETAIL_TITLE));
        if ($title === null || $page->filter(self::DETAIL_CONTENT)->count() === 0) {
            throw new UnexpectedValueException('Missing Tecnocasa rendered detail heading or content');
        }
        $canonical = $page->filter('link[rel=canonical]')->first()->attr('href', null);
        if ($canonical !== null && self::resolve($url, $canonical) !== $url) {
            throw new UnexpectedValueException('Tecnocasa detail canonical URL differs from discovery');
        }

        $features = [];
        $page->filter('.estate-detail .estate-features > .row')->each(static function (Crawler $row) use (&$features): void {
            $label = self::text($row->filter('.estate-features-title'));
            $value = self::text($row->filter('.estate-features-value'));
            if ($label !== null && $value !== null) {
                $key = rtrim(Terms::key($label), ' :.');
                $features[$key][] = $value;
            }
        });

        $description = $page->filter('.estate-detail .estate-description-container');
        $paragraphs = $description->filter('p')->each(self::text(...));
        $descriptionText = $paragraphs === [] ? self::text($description) : Terms::text(implode("\n\n", $paragraphs));

        $images = [];
        $page->filter('.estate-detail .estate-images img[data-src]')->each(static function (Crawler $image) use (&$images, $url): void {
            $src = $image->attr('data-src');
            if ($src === '') {
                return;
            }
            $resolved = new Uri(self::resolve($url, $src));
            if (in_array($resolved->getScheme(), ['http', 'https'], true) && $resolved->getHost() !== ''
                && $resolved->getUserInfo() === '' && strlen((string) $resolved) <= 2048) {
                $images[] = (string) $resolved;
            }
        });
        $agency = $page->filter('.estate-detail .business-name')->getNode(0);
        $agencyName = '';
        foreach ($agency?->childNodes ?? [] as $node) {
            if ($node instanceof DOMText) {
                $agencyName .= $node->textContent;
            }
        }

        $summary = $page->filter('.estate-detail .card-sticky')->first();
        return [
            'title' => $title,
            'location' => self::text($page->filter('.estate-detail h2.estate-subtitle')),
            'description' => Terms::redactContacts($descriptionText),
            'price' => self::text($summary->filter('.estate-price .current-price')),
            'previous_price' => self::text($summary->filter('.estate-price .estate-card-discount')),
            'rooms' => self::text($summary->filter('.estate-card-rooms')),
            'area' => self::text($summary->filter('.estate-card-surface')),
            'features' => $features,
            'images' => array_values(array_unique($images)),
            'agency' => Terms::text($agencyName),
        ];
    }

    public static function resolve(string $base, string $href): string
    {
        try {
            return (string) UriResolver::resolve(new Uri($base), new Uri($href))->withFragment('');
        } catch (\InvalidArgumentException $failure) {
            throw new UnexpectedValueException('Invalid Tecnocasa link', previous: $failure);
        }
    }

    public static function identity(string $base, string $url): array
    {
        $origin = new Uri($base);
        $detail = new Uri($url);
        if ($detail->getScheme() !== $origin->getScheme() || $detail->getAuthority() !== $origin->getAuthority()
            || $detail->getQuery() !== '' || !preg_match('~^/vendre/([a-z0-9-]+)/grand-tunis/[a-z0-9%-]+/([1-9][0-9]{0,19})\.html$~D',
                $detail->getPath(), $path)) {
            throw new UnexpectedValueException('Tecnocasa detail URL outside Grand Tunis sale scope');
        }
        return ['id' => $path[2], 'category' => $path[1]];
    }

    private static function text(Crawler $node): ?string
    {
        return $node->count() ? Terms::text($node->first()->text()) : null;
    }
}
