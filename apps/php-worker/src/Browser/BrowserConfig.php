<?php

declare(strict_types=1);

namespace EstateWatch\Browser;

use InvalidArgumentException;

final readonly class BrowserConfig
{
    public function __construct(
        public string $endpoint = 'http://selenium:4444',
        public string $browser = 'chrome',
        public bool $headless = true,
        public int $width = 1440,
        public int $height = 900,
        public int $connectMs = 3000,
        public int $commandMs = 25000,
        public int $pageSeconds = 15,
        public int $scriptSeconds = 3,
        public int $waitSeconds = 12,
        public int $pollMs = 200,
        public ?string $diagnosticsDirectory = null,
        public ?string $proxy = null,
    ) {
        $url = parse_url($endpoint);
        if ($proxy !== null && !preg_match('/^[a-zA-Z0-9.-]+:[0-9]{1,5}$/D', $proxy)) {
            throw new InvalidArgumentException('ESTATEWATCH_BROWSER_PROXY must be host:port without credentials');
        }
        if (!in_array($url['scheme'] ?? '', ['http', 'https'], true) || empty($url['host'])
            || isset($url['user']) || isset($url['query']) || isset($url['fragment'])
            || $browser !== 'chrome' || $width < 320 || $height < 240
            || min($connectMs, $pageSeconds, $scriptSeconds, $waitSeconds, $pollMs) < 1
            || $commandMs <= max($connectMs, 1000 * $pageSeconds, 1000 * $scriptSeconds)
            || $pollMs >= 1000 * $waitSeconds) {
            throw new InvalidArgumentException('Invalid Selenium configuration (Chrome, HTTP(S), viewport or timeout settings)');
        }
    }

    public static function environment(?string $diagnosticsDirectory = null, ?string $proxyOverride = null): self
    {
        $integer = static function (string $key, int $default): int {
            $value = getenv($key);
            if ($value === false || $value === '') {
                return $default;
            }
            return filter_var($value, FILTER_VALIDATE_INT) !== false
                ? (int) $value : throw new InvalidArgumentException("$key must be an integer");
        };
        $headlessValue = getenv('BROWSER_HEADLESS');
        $headless = filter_var($headlessValue === false || $headlessValue === '' ? 'true' : $headlessValue,
            FILTER_VALIDATE_BOOL, FILTER_NULL_ON_FAILURE);
        return new self(
            endpoint: getenv('SELENIUM_URL') ?: 'http://selenium:4444',
            browser: getenv('BROWSER_NAME') ?: 'chrome',
            headless: $headless ?? throw new InvalidArgumentException('BROWSER_HEADLESS must be a boolean'),
            width: $integer('BROWSER_WIDTH', 1440),
            height: $integer('BROWSER_HEIGHT', 900),
            connectMs: $integer('BROWSER_CONNECT_MS', 3000),
            commandMs: $integer('BROWSER_COMMAND_MS', 25000),
            pageSeconds: $integer('BROWSER_PAGE_SECONDS', 15),
            scriptSeconds: $integer('BROWSER_SCRIPT_SECONDS', 3),
            waitSeconds: $integer('BROWSER_WAIT_SECONDS', 12),
            pollMs: $integer('BROWSER_POLL_MS', 200),
            diagnosticsDirectory: getenv('BROWSER_DIAGNOSTICS') === '1' ? $diagnosticsDirectory : null,
            proxy: $proxyOverride ?? (getenv('ESTATEWATCH_BROWSER_PROXY') ?: null),
        );
    }
}
