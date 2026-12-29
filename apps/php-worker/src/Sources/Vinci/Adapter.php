<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Vinci;

use EstateWatch\Http\Transport;
use Generator;
use EstateWatch\Sources\ListingAdapter;
use GuzzleHttp\Psr7\Uri;
use GuzzleHttp\Psr7\UriResolver;
use UnexpectedValueException;

final class Adapter implements ListingAdapter
{
    public function __construct(private readonly Parser $parser, private readonly Transport $transport, private readonly array $source) {}

    public function discover(int $maxPages): Generator
    {
        $entry = new Uri($this->source['entry_point']);
        $discovered = 0;
        for ($page = 1; $page <= $maxPages; $page++) {
            $url = $page === 1 ? $entry : Uri::withQueryValue($entry, 'page', (string) $page);
            $index = $this->parser->index($this->transport->html((string) $url));
            if ($index['items'] === [] && ($page === 1 || $discovered < $index['total'])) {
                throw new UnexpectedValueException('Unexpected empty Vinci index');
            }
            foreach ($index['items'] as $item) {
                $discovered++;
                yield $item + ['url' => (string) UriResolver::resolve($entry, new Uri('/proprietes/' . $item['slug']))];
            }
            if ($discovered >= $index['total'] || $index['items'] === []) {
                return;
            }
        }
    }

    public function detail(array $candidate): array
    {
        $property = $this->parser->detail($this->transport->html($candidate['url']));
        if ($property['id'] !== $candidate['id']) {
            throw new UnexpectedValueException('Vinci listing ID differs between index and detail');
        }
        return $property;
    }
}
