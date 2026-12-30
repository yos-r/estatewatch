<?php

declare(strict_types=1);

namespace EstateWatch\Browser;

use RuntimeException;
use Throwable;

final class BrowserException extends RuntimeException
{
    public function __construct(
        public readonly string $category,
        public readonly string $operation,
        public readonly ?string $condition = null,
        ?Throwable $previous = null,
    ) {
        parent::__construct(implode(' | ', array_filter([$category, $operation, $condition])), 0, $previous);
    }

    public function isBlocked(): bool
    {
        return in_array($this->category, ['access_denied', 'authentication_failure', 'rate_limit'], true);
    }
}
