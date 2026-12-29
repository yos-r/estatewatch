<?php

declare(strict_types=1);

namespace EstateWatch\Http;

final class FetchFailure extends \RuntimeException
{
    public function __construct(public readonly string $category, public readonly ?int $status = null)
    {
        parent::__construct($category . ($status === null ? '' : ' (HTTP ' . $status . ')'));
    }
}
