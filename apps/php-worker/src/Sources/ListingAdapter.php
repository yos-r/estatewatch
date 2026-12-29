<?php

declare(strict_types=1);

namespace EstateWatch\Sources;

interface ListingAdapter
{
    /** @return iterable<array{id: string, url: string, ...}> */
    public function discover(int $maxPages): iterable;

    /** @param array{id: string, url: string, ...} $candidate */
    public function detail(array $candidate): array;
}
