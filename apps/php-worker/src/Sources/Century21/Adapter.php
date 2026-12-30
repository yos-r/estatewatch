<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Century21;

use EstateWatch\Http\Transport;
use EstateWatch\Sources\ListingAdapter;
use Generator;
use GuzzleHttp\Psr7\Uri;
use UnexpectedValueException;

final class Adapter implements ListingAdapter
{
    public function __construct(private readonly Parser $parser, private readonly Transport $transport, private readonly array $source) {}

    public function discover(int $maxPages): Generator
    {
        $entry = new Uri($this->source['entry_point']);
        $path = rtrim($entry->getPath(), '/');
        $next = (string) $entry;
        $previous = 0;
        $urls = [];
        for ($page = 0; $page < $maxPages && $next !== null; $page++) {
            $uri = $this->inScope($entry, $next);
            $number = $uri->getPath() === $entry->getPath() ? 1 : null;
            if ($number === null && preg_match('~^' . preg_quote($path, '~') . '/page/([1-9][0-9]{0,8})/$~D', $uri->getPath(), $match)) {
                $number = (int) $match[1];
            }
            if ($number === null || $number <= $previous) {
                throw new UnexpectedValueException('Century 21 pagination moved outside sequence');
            }
            $previous = $number;
            $result = $this->parser->index($this->transport->html($next), $next);
            $before = count($urls);
            foreach ($result['items'] as $card) {
                $detail = $this->inScope($entry, $card['url']);
                if (!preg_match('~^/property/[^/]+/$~D', $detail->getPath())) {
                    throw new UnexpectedValueException('Century 21 detail path outside scope');
                }
                if (isset($urls[$card['url']])) {
                    if ($urls[$card['url']] !== $card['id']) {
                        throw new UnexpectedValueException('Century 21 detail URL has multiple IDs');
                    }
                    continue;
                }
                $urls[$card['url']] = $card['id'];
                yield $card;
            }
            if ($result['items'] !== [] && count($urls) === $before) {
                throw new UnexpectedValueException('Century 21 pagination repeated the same listings');
            }
            $next = $result['next'];
        }
    }

    public function detail(array $candidate): array
    {
        $result = $this->parser->detail($this->transport->html($candidate['url']), $candidate['url']);
        if ($result['id'] === null || $result['id'] !== $candidate['id']) {
            throw new UnexpectedValueException('Century 21 listing ID differs between index and detail');
        }
        return $result + ['card' => $candidate];
    }

    private function inScope(Uri $entry, string $url): Uri
    {
        $uri = new Uri($url);
        if ($uri->getScheme() !== $entry->getScheme() || $uri->getAuthority() !== $entry->getAuthority()
            || $uri->getQuery() !== '') {
            throw new UnexpectedValueException('Century 21 URL outside unfiltered same-origin scope');
        }
        return $uri;
    }
}
