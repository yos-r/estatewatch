<?php

declare(strict_types=1);

namespace EstateWatch\Browser;

use Facebook\WebDriver\Chrome\ChromeOptions;
use Facebook\WebDriver\Exception\{
    ElementClickInterceptedException, ElementNotInteractableException, Internal\UnexpectedResponseException, Internal\WebDriverCurlException,
    InvalidSessionIdException, NoSuchElementException, NoSuchWindowException, ScriptTimeoutException,
    SessionNotCreatedException, StaleElementReferenceException, TimeoutException, WebDriverException
};
use Facebook\WebDriver\Remote\DesiredCapabilities;
use Facebook\WebDriver\Remote\RemoteWebDriver;
use Facebook\WebDriver\WebDriverExpectedCondition;

final class BrowserSession
{
    private ?RemoteWebDriver $driver = null;
    private ?string $diagnosticUrl = null;
    private bool $localPage = false;
    private float $deadline = INF;
    private array $metrics = [
        'browser_sessions_created' => 0, 'browser_navigations' => 0, 'browser_waits' => 0,
        'parse_ms' => 0, 'browser_start_ms' => 0, 'browser_navigation_ms' => 0, 'browser_wait_ms' => 0,
    ];

    public function __construct(private readonly BrowserConfig $config) {}

    public function setDeadline(float $deadline): void
    {
        $this->deadline = $deadline;
    }

    private function remaining(string $operation): float
    {
        $remaining = $this->deadline - hrtime(true) / 1e9;
        if ($remaining < 1.0) {
            throw new BrowserException('job_deadline', $operation);
        }
        return $remaining;
    }

    public function start(): void
    {
        if ($this->driver !== null) {
            throw new \LogicException('Browser session is already active');
        }
        $this->diagnosticUrl = null;
        $this->localPage = false;
        $start = hrtime(true);
        try {
            $options = new ChromeOptions();
            $options->addArguments(["--window-size={$this->config->width},{$this->config->height}"]);
            if ($this->config->headless) {
                $options->addArguments(['--headless=new']);
            }
            $capabilities = DesiredCapabilities::chrome();
            $capabilities->setCapability('browserName', $this->config->browser);
            $capabilities->setCapability(ChromeOptions::CAPABILITY_W3C, $options);
            $capabilities->setCapability('pageLoadStrategy', 'eager');
            if ($this->config->proxy !== null) {
                $capabilities->setCapability('proxy', [
                    'proxyType' => 'manual', 'httpProxy' => $this->config->proxy, 'sslProxy' => $this->config->proxy,
                ]);
            }
            $this->remaining('start');
            $this->driver = RemoteWebDriver::create($this->config->endpoint, $capabilities, $this->config->connectMs, $this->config->commandMs);
            $this->metrics['browser_sessions_created']++;
            $this->driver->manage()->timeouts()->pageLoadTimeout($this->config->pageSeconds)
                ->setScriptTimeout($this->config->scriptSeconds);
        } catch (WebDriverException|UnexpectedResponseException $failure) {
            throw self::classify($failure, 'start');
        } finally {
            $this->metrics['browser_start_ms'] += self::elapsed($start);
        }
    }

    public function driver(): RemoteWebDriver
    {
        return $this->driver ?? throw new \LogicException('Browser session has not started');
    }

    /** @return array{url: string, title: string} */
    public function navigate(string $url): array
    {
        $parts = parse_url($url);
        $this->localPage = false;
        $this->diagnosticUrl = isset($parts['scheme'], $parts['host'])
            ? $parts['scheme'] . '://' . $parts['host'] . ($parts['path'] ?? '/') : null;
        $start = hrtime(true);
        $this->metrics['browser_navigations']++;
        try {
            $seconds = (int) min($this->config->pageSeconds, $this->remaining('navigate'));
            if ($seconds < $this->config->pageSeconds) {
                $this->driver()->manage()->timeouts()->pageLoadTimeout($seconds);
            }
            $this->driver()->get($url);
            $current = $this->driver()->getCurrentURL();
            $this->localPage = parse_url($current) === $parts && in_array($parts['host'] ?? '', ['playground', 'localhost', '127.0.0.1'], true);
            $page = $this->driver()->executeScript(<<<'JS'
                const response = performance.getEntriesByType('navigation')[0];
                return {status: response?.responseStatus || 0, title: document.title};
                JS);
            $category = match (true) {
                $page['status'] === 401 => 'authentication_failure',
                $page['status'] === 407 => 'proxy_authentication_failure',
                $page['status'] === 429 => 'rate_limit',
                in_array($page['status'], [403, 451], true),
                    preg_match('/^(access denied|forbidden|just a moment|request blocked|accès refusé)(?:[.!… ]*)$/iu', trim($page['title'])) === 1 => 'access_denied',
                $page['status'] >= 400 => 'browser_http_error',
                default => null,
            };
            if ($category !== null) {
                throw new BrowserException($category, 'navigate', 'navigation response status ' . $page['status']);
            }
            return ['url' => $current, 'title' => $page['title']];
        } catch (WebDriverException|UnexpectedResponseException $failure) {
            throw self::classify($failure, 'navigate');
        } finally {
            $this->metrics['browser_navigation_ms'] += self::elapsed($start);
        }
    }

    public function wait(callable|WebDriverExpectedCondition $condition, string $description): mixed
    {
        $start = hrtime(true);
        $this->metrics['browser_waits']++;
        try {
            return $this->driver()->wait((int) min($this->config->waitSeconds, $this->remaining('wait')), $this->config->pollMs)->until($condition, $description);
        } catch (TimeoutException|NoSuchElementException $failure) {
            throw new BrowserException('explicit_wait_timeout', 'wait', $description, $failure);
        } catch (WebDriverException|UnexpectedResponseException $failure) {
            throw self::classify($failure, 'wait', $description);
        } finally {
            $this->metrics['browser_wait_ms'] += self::elapsed($start);
        }
    }

    public function html(): string
    {
        return $this->perform('rendered_html', fn () => $this->driver()->getPageSource());
    }

    public function parse(callable $parser): array
    {
        $start = hrtime(true);
        try {
            return $parser();
        } finally {
            $this->metrics['parse_ms'] += self::elapsed($start);
        }
    }

    public function perform(string $operation, callable $action): mixed
    {
        try {
            return $action();
        } catch (WebDriverException|UnexpectedResponseException $failure) {
            throw self::classify($failure, $operation);
        }
    }

    public function quit(): void
    {
        if ($this->driver !== null) {
            try {
                $this->perform('quit', fn () => $this->driver->quit());
            } finally {
                $this->driver = null;
            }
        }
    }

    public function metrics(): array
    {
        return array_map(static fn ($value) => is_float($value) ? round($value, 2) : $value, $this->metrics);
    }

    public function diagnostics(array $context, string $category, string $operation, ?string $condition): void
    {
        if ($this->config->diagnosticsDirectory === null) {
            return;
        }
        BrowserDiagnostics::write($this->config->diagnosticsDirectory, $context, $category, $operation,
            $condition, $this->driver, $this->diagnosticUrl, $this->localPage);
    }

    public static function classify(WebDriverException|UnexpectedResponseException $failure, string $operation, ?string $condition = null): BrowserException
    {
        $message = strtolower($failure->getMessage());
        $category = match (true) {
            $failure instanceof WebDriverCurlException => $operation === 'start' ? 'selenium_unavailable' : 'webdriver_transport_failure',
            $failure instanceof SessionNotCreatedException && str_contains($message, 'only supports') => 'browser_driver_incompatible',
            $failure instanceof SessionNotCreatedException && preg_match('/chrome instance exited|devtoolsactiveport|chrome failed to start|chromium failed to start/', $message) > 0 => 'browser_startup_failure',
            $failure instanceof SessionNotCreatedException => 'session_creation_failure',
            $failure instanceof ScriptTimeoutException => 'script_timeout',
            $failure instanceof TimeoutException && $operation === 'navigate' => 'navigation_timeout',
            $failure instanceof TimeoutException => 'webdriver_timeout',
            $failure instanceof NoSuchElementException => 'no_such_element',
            $failure instanceof StaleElementReferenceException => 'stale_element',
            $failure instanceof ElementClickInterceptedException => 'click_intercepted',
            $failure instanceof ElementNotInteractableException => 'element_not_interactable',
            $failure instanceof InvalidSessionIdException => 'invalid_session',
            $failure instanceof NoSuchWindowException, str_contains($message, 'tab crashed'), str_contains($message, 'disconnected') => 'browser_terminated',
            default => 'webdriver_failure',
        };
        return new BrowserException($category, $operation, $condition, $failure);
    }

    public static function elapsed(int $start): float
    {
        return (hrtime(true) - $start) / 1e6;
    }
}
