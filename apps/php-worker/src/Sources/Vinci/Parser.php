<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Vinci;

use Symfony\Component\DomCrawler\Crawler;
use UnexpectedValueException;

final class Parser
{
    public function index(string $html): array
    {
        [$script, $offset] = $this->loader($html, '~,l:\$R\[\d+\]=\{result:~');
        $data = (new LoaderLiteral($script, $offset))->value();
        if (!is_array($data['items'] ?? null) || !ctype_digit($data['total'] ?? '')) {
            throw new UnexpectedValueException('Missing Vinci index result');
        }
        $candidates = [];
        foreach ($data['items'] as $item) {
            if (!ctype_digit($item['id'] ?? '') || !preg_match('/^[a-z0-9][a-z0-9-]*$/D', $item['slug'] ?? '')) {
                throw new UnexpectedValueException('Missing Vinci listing identity or slug');
            }
            $candidates[] = ['id' => $item['id'], 'slug' => $item['slug']];
        }
        return ['items' => $candidates, 'total' => (int) $data['total']];
    }

    public function detail(string $html): array
    {
        [$script, $offset] = $this->loader($html, '~,l:\$R\[\d+\]=\{property:~');
        $property = (new LoaderLiteral($script, $offset))->value();
        if (!is_array($property) || !ctype_digit($property['id'] ?? '') || !is_string($property['title'] ?? null)) {
            throw new UnexpectedValueException('Missing Vinci detail listing');
        }
        return $property;
    }

    private function loader(string $html, string $marker): array
    {
        // The router match keys contain literal NUL separators which libxml would truncate.
        $crawler = new Crawler();
        $crawler->addHtmlContent(str_replace("\0", '\\u0000', $html), 'UTF-8');
        $nodes = $crawler->filter('script.\\$tsr');
        if ($nodes->count() !== 1) {
            throw new UnexpectedValueException('Vinci router script selector changed');
        }
        $script = $nodes->text('', false);
        if (preg_match($marker, $script, $match, PREG_OFFSET_CAPTURE) !== 1) {
            throw new UnexpectedValueException('Vinci router loader path changed');
        }
        return [$script, $match[0][1] + strlen($match[0][0])];
    }
}
