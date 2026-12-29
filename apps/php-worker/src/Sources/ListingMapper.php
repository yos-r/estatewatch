<?php

declare(strict_types=1);

namespace EstateWatch\Sources;

interface ListingMapper
{
    public function map(array $data, string $url, array $source): array;
}
