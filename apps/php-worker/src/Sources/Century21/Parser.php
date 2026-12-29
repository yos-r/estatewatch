<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Century21;

use DOMDocument;
use DOMNode;
use DOMNodeList;
use DOMXPath;
use EstateWatch\Normalization\Terms;
use GuzzleHttp\Psr7\Uri;
use GuzzleHttp\Psr7\UriResolver;
use InvalidArgumentException;
use JsonException;
use LogicException;
use UnexpectedValueException;

final class Parser
{
    public function index(string $html, string $pageUrl): array
    {
        $xpath = $this->xpath($html);
        $listingView = self::classToken('listing-view');
        $card = self::classToken('c21-card-wrap');
        $title = self::classToken('c21-card__title');
        $pagination = self::classToken('pagination-wrap');
        $results = $this->nodes($xpath, "//*[$listingView]")->item(0);
        if ($results === null) {
            throw new UnexpectedValueException('Missing Century 21 results container');
        }

        $items = [];
        foreach ($this->nodes($xpath, ".//*[$card]", $results) as $node) {
            $link = ".//*[self::h2 or self::h3][$title]//a[@href]";
            $url = $this->value($xpath, "$link/@href", $node);
            $id = $this->value($xpath, './@data-hz-id', $node);
            $seenId = $this->value($xpath, './@data-c21-seen-id', $node);
            if ($id !== null && $seenId !== null && $id !== $seenId) {
                throw new UnexpectedValueException('Century 21 card IDs disagree');
            }
            $id ??= $seenId;
            if ($id === null || !preg_match('/^[0-9]{1,20}$/D', $id) || $url === null) {
                throw new UnexpectedValueException('Invalid Century 21 card identity or title link');
            }
            $items[] = [
                'id' => $id,
                'url' => $this->url($pageUrl, $url) ?? throw new UnexpectedValueException('Invalid Century 21 detail URL'),
                'title' => $this->value($xpath, $link, $node),
                'reference' => $this->reference($this->classValue($xpath, 'c21-card__ref', $node)),
                'transaction' => $this->value($xpath, ".//span[@class='c21-card__badge']", $node),
                'category' => $this->classValue($xpath, 'c21-card__badge--light', $node),
                'place' => $this->classValue($xpath, 'c21-card__place', $node),
                'agency' => $this->classValue($xpath, 'c21-card__agency', $node),
                'price' => $this->price($xpath, $node, 'c21-card__price'),
                'asks_price' => $this->nodes($xpath, ".//*[" . self::classToken('c21-card__ask') . "]", $node)->length > 0,
                'facts' => $this->cardFacts($xpath, $node),
            ];
        }
        $next = $this->value($xpath, "//*[$pagination]//a[@aria-label='Next']/@href");
        return [
            'items' => $items,
            'next' => $next === null ? null : ($this->url($pageUrl, $next)
                ?? throw new UnexpectedValueException('Invalid Century 21 pagination URL')),
        ];
    }

    public function detail(string $html, string $pageUrl): array
    {
        $xpath = $this->xpath($html);
        $header = $this->nodes($xpath, "//*[" . self::classToken('c21p-header') . "]")->item(0);
        $title = $header === null ? null : $this->value($xpath, './/h1', $header);
        if ($header === null || $title === null) {
            throw new UnexpectedValueException('Missing Century 21 property heading');
        }
        $body = $this->value($xpath, '/html/body/@class') ?? '';
        preg_match('/(?:^|\s)postid-([0-9]+)(?:\s|$)/', $body, $id);
        $canonical = $this->value($xpath, "//link[@rel='canonical']/@href");
        if ($canonical !== null && $this->url($pageUrl, $canonical) !== $pageUrl) {
            throw new UnexpectedValueException('Century 21 canonical URL disagrees with discovery');
        }

        $facts = [];
        $summary = self::classToken('c21p-facts');
        $factLabel = self::classToken('c21p-facts__label');
        $factValue = self::classToken('c21p-facts__value');
        foreach ($this->nodes($xpath, "//*[$summary]/li") as $row) {
            $this->addFact($facts, $this->value($xpath, "./span[$factLabel]", $row),
                $this->value($xpath, "./span[$factValue]", $row));
        }
        $line = self::classToken('list-lined-item');
        foreach ($this->nodes($xpath, "//*[@id='property-detail-wrap']//li[$line]") as $row) {
            $this->addFact($facts, $this->value($xpath, './strong', $row), $this->value($xpath, './span', $row));
        }

        [$metadata, $warnings] = $this->propertyMetadata($xpath, $pageUrl);
        $gallery = self::classToken('c21p-gallery');
        $images = [];
        foreach ($this->nodes($xpath, "//*[$gallery]//img/@src") as $node) {
            if (($url = $this->url($pageUrl, $node->nodeValue)) !== null) {
                $images[] = $url;
            }
        }
        $description = $this->nodes($xpath, "//*[@id='property-description-wrap']//*[" . self::classToken('c21p-desc__body') . "]")->item(0);
        $amenities = [];
        $descriptionText = null;
        if ($description !== null) {
            foreach ($this->nodes($xpath, ".//script | .//style | .//a[starts-with(@href, 'tel:') or starts-with(@href, 'mailto:') or contains(@href, 'wa.me/')]", $description) as $node) {
                $node->parentNode?->removeChild($node);
            }
            foreach ($this->nodes($xpath, './/li', $description) as $lineItem) {
                if (($label = Terms::text($lineItem->textContent)) !== null) {
                    $amenities[] = $label;
                }
            }
            $descriptionText = Terms::redactContacts(Terms::text($description->textContent));
        }

        $images = $this->metadataImages($pageUrl, $metadata['images'] ?? []) ?: $images;
        $ogImage = $this->url($pageUrl, $this->value($xpath, "//meta[@property='og:image']/@content"));
        if ($images === [] && $ogImage !== null) {
            $images[] = $ogImage;
        }
        $asksPrice = $this->nodes($xpath, './/*[@data-c21-ask-price]', $header)->length > 0
            || (isset($id[1]) && $this->nodes($xpath, "//*[@data-c21-ask-price and @data-c21-property='{$id[1]}']")->length > 0);
        return [
            'id' => $id[1] ?? null, 'title' => $title,
            'reference' => $this->reference($this->classValue($xpath, 'item-ref', $header)),
            'place' => $this->classValue($xpath, 'item-address', $header),
            'agency' => $this->classValue($xpath, 'c21p-agent__name'),
            'price' => $this->price($xpath, $header, 'property-price-wrap'),
            'asks_price' => $asksPrice,
            'facts' => $facts, 'description' => $descriptionText, 'amenities' => $amenities,
            'images' => array_values(array_unique($images)),
            'structured' => $metadata, 'warnings' => $warnings,
        ];
    }

    private function url(string $base, ?string $value): ?string
    {
        if ($value === null || trim($value) === '') {
            return null;
        }
        try {
            $uri = UriResolver::resolve(new Uri($base), new Uri($value))->withFragment('');
        } catch (InvalidArgumentException) {
            return null;
        }
        return in_array($uri->getScheme(), ['http', 'https'], true) && $uri->getHost() !== ''
            && $uri->getUserInfo() === '' && strlen((string) $uri) <= 2048 ? (string) $uri : null;
    }

    private function metadataImages(string $base, mixed $values): array
    {
        $images = [];
        $values = is_array($values) && array_is_list($values) ? $values : [$values];
        foreach ($values as $value) {
            if (is_array($value)) {
                $value = $value['contentUrl'] ?? $value['url'] ?? null;
            }
            if (is_string($value) && ($url = $this->url($base, $value)) !== null) {
                $images[] = $url;
            }
        }
        return $images;
    }

    private function cardFacts(DOMXPath $xpath, DOMNode $node): array
    {
        $facts = [];
        foreach ($this->nodes($xpath, ".//*[" . self::classToken('c21-card__facts') . "]/li", $node) as $fact) {
            $label = Terms::text($fact->textContent) ?? '';
            if (preg_match('/^([0-9]+)\s+(pcs\.|ch\.|sdb\.)$/uD', $label, $match)) {
                $key = ['pcs.' => 'pièces', 'ch.' => 'chambres', 'sdb.' => 'salles de bain'][$match[2]];
                $this->addFact($facts, $key, $match[1]);
            } elseif (Terms::area($label) !== null && str_ends_with($label, 'm²')) {
                $this->addFact($facts, 'surface', $label);
            }
        }
        return $facts;
    }

    private function addFact(array &$facts, ?string $label, ?string $value): void
    {
        if ($label !== null && $value !== null) {
            $facts[Terms::key($label)][] = $value;
        }
    }

    private function price(DOMXPath $xpath, DOMNode $node, string $container): array
    {
        $wrap = self::classToken($container);
        $price = self::classToken('price');
        $postfix = self::classToken('price-postfix');
        $context = $this->nodes($xpath, ".//*[$wrap]//*[$price]", $node)->item(0);
        return [
            'label' => $context === null ? null : Terms::text($context->textContent),
            'suffix' => $context === null ? null : $this->value($xpath, "./following-sibling::*[$postfix]", $context),
        ];
    }

    private function propertyMetadata(DOMXPath $xpath, string $pageUrl): array
    {
        $warnings = [];
        foreach ($this->nodes($xpath, "//script[@type='application/ld+json']") as $script) {
            try {
                $data = json_decode($script->textContent, true, flags: JSON_THROW_ON_ERROR | JSON_BIGINT_AS_STRING);
            } catch (JsonException) {
                $warnings[] = 'invalid_json_ld';
                continue;
            }
            if (!is_array($data) || isset($data['@graph']) || !is_string($data['url'] ?? null)
                || !is_string($data['@type'] ?? null) || (!isset($data['address']) && !isset($data['offers']) && !isset($data['floorSize']))
                || $this->url($pageUrl, $data['url']) !== $pageUrl) {
                continue;
            }
            $offer = is_array($data['offers'] ?? null) ? $data['offers'] : [];
            $address = is_array($data['address'] ?? null) ? $data['address'] : [];
            $seller = is_array($offer['seller'] ?? null) ? $offer['seller'] : [];
            $floorSize = is_array($data['floorSize'] ?? null) ? $data['floorSize'] : [];
            $specification = is_array($offer['priceSpecification'] ?? null) ? $offer['priceSpecification'] : [];
            return [[
                'type' => $data['@type'],
                'bedrooms' => $data['numberOfBedrooms'] ?? null,
                'bathrooms' => $data['numberOfBathroomsTotal'] ?? null,
                'floor_size' => $floorSize['value'] ?? null,
                'floor_unit' => $floorSize['unitCode'] ?? null,
                'locality' => $address['addressLocality'] ?? null,
                'region' => $address['addressRegion'] ?? null,
                'postal_code' => $address['postalCode'] ?? null,
                'agency' => $seller['name'] ?? null,
                'price' => $offer['price'] ?? null,
                'currency' => $offer['priceCurrency'] ?? null,
                'price_unit' => $specification['unitCode'] ?? null,
                'images' => $data['image'] ?? [],
                'published' => $data['datePosted'] ?? null,
                'updated' => $data['dateModified'] ?? null,
            ], array_values(array_unique($warnings))];
        }
        return [[], array_values(array_unique($warnings))];
    }

    private function reference(?string $value): ?string
    {
        return $value === null ? null : Terms::text(preg_replace('/^Réf\.\s*/iu', '', $value));
    }

    private function xpath(string $html): DOMXPath
    {
        $dom = new DOMDocument();
        if (!$dom->loadHTML('<?xml encoding="UTF-8">' . $html, LIBXML_NONET | LIBXML_NOERROR | LIBXML_NOWARNING)) {
            throw new UnexpectedValueException('Invalid Century 21 HTML');
        }
        return new DOMXPath($dom);
    }

    private static function classToken(string $token): string
    {
        return "contains(concat(' ', normalize-space(@class), ' '), ' $token ')";
    }

    private function classValue(DOMXPath $xpath, string $class, ?DOMNode $context = null): ?string
    {
        $prefix = $context === null ? '//' : './/';
        return $this->value($xpath, "$prefix*[" . self::classToken($class) . "]", $context);
    }

    private function value(DOMXPath $xpath, string $expression, ?DOMNode $context = null): ?string
    {
        return Terms::text($xpath->evaluate("string(($expression)[1])", $context));
    }

    private function nodes(DOMXPath $xpath, string $expression, ?DOMNode $context = null): DOMNodeList
    {
        return $xpath->query($expression, $context) ?: throw new LogicException('Invalid parser XPath');
    }
}
