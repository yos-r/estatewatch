<?php

declare(strict_types=1);

use EstateWatch\Browser\{BrowserConfig, BrowserException, BrowserSession};
use EstateWatch\Http\{FetchFailure, ProxyConfig, Transport};
use Facebook\WebDriver\WebDriverBy;
use Facebook\WebDriver\WebDriverExpectedCondition;
use GuzzleHttp\Client;
use Monolog\Formatter\JsonFormatter;
use Monolog\Handler\TestHandler;
use Monolog\Logger;
use PHPUnit\Framework\Attributes\Group;
use PHPUnit\Framework\TestCase;

final class ReliabilityLabTest extends TestCase
{
    private const ORIGIN = 'http://playground:8000';
    private const TLS = 'https://tls-origin:8443';

    #[Group('http_lab')]
    public function testLocalRetryRateLimitAndDenial(): void
    {
        $key = bin2hex(random_bytes(8));
        $http = $this->transport();
        $http->html(self::ORIGIN . "/reliability/reset?case=$key");
        self::assertStringContainsString('Fictional success', $http->html(self::ORIGIN . "/reliability/transient?case=$key"));
        self::assertSame(2, $http->metrics()['retries']);
        self::assertSame([200 => 2, 500 => 2], $http->metrics()['statuses']);
        $rate = $this->transport();
        $started = hrtime(true);
        $rate->html(self::ORIGIN . "/reliability/rate?case=$key");
        $elapsed = (hrtime(true) - $started) / 1e9;
        self::assertGreaterThanOrEqual(1.0, $elapsed);
        self::assertSame(1, $rate->metrics()['retries']);
        $denied = $this->transport();
        $this->failure($denied, self::ORIGIN . '/reliability/403', 'access_denied', 403);
        self::assertSame(1, $denied->metrics()['requests']);
        fwrite(STDOUT, "\nPHP A/B/J " . json_encode(['transient' => $http->metrics(), 'rate' => $rate->metrics(),
            'rate_elapsed_ms' => round($elapsed * 1000), 'denied' => $denied->metrics()], JSON_THROW_ON_ERROR) . "\n");
    }

    #[Group('proxy_lab')]
    public function testSquidAuthenticationForwardingAndTrustedConnect(): void
    {
        $address = 'http://proxy-a:3128';
        $user = getenv('ESTATEWATCH_PROXY_USER') ?: throw new LogicException('Export the local proxy username');
        $proxy = ProxyConfig::environment() ?? throw new LogicException('Use make test-proxy to configure the route');

        self::assertSame('ok', $this->transport()->html(self::ORIGIN . '/health'));
        $valid = $this->transport($proxy, '/lab/ca.pem');
        self::assertSame('ok', $valid->html(self::ORIGIN . '/health'));
        self::assertStringContainsString('verified TLS', $valid->html(self::TLS . '/'));
        $this->failure($valid, 'https://playground:8443/', 'access_denied', 403);
        self::assertSame(0, $valid->metrics()['retries']);
        $this->failure($this->transport($proxy), self::TLS . '/', 'tls_failure');

        $unauthenticated = $this->transport(new ProxyConfig($address, 'proxy-a'));
        $this->failure($unauthenticated, self::ORIGIN . '/health', 'proxy_authentication_failure', 407);
        $wrong = new ProxyConfig('http://' . rawurlencode($user) . ':fixture-secret@proxy-a:3128', 'proxy-a');
        $log = new TestHandler();
        $invalid = $this->transport($wrong, '/lab/ca.pem');
        $invalid->observe(new Logger('estatewatch', [$log]), ['run_id' => 'local-test']);
        $this->failure($invalid, self::ORIGIN . '/health?token=private-token', 'proxy_authentication_failure', 407);
        $this->failure($invalid, self::TLS . '/', 'proxy_authentication_failure', 407);
        self::assertSame(0, $invalid->metrics()['retries']);
        self::assertSame(2, $invalid->metrics()['proxy_authentication_failures']);
        $event = (new JsonFormatter())->format($log->getRecords()[0]);
        self::assertStringNotContainsString('fixture-secret', $event);
        self::assertStringNotContainsString('private-token', $event);
        self::assertStringContainsString('"proxy_id":"proxy-a"', $event);
        $unreachable = $this->transport(new ProxyConfig('http://127.0.0.1:1', 'offline'), attempts: 1);
        $this->failure($unreachable, self::ORIGIN . '/health', 'proxy_connection_failure');
        fwrite(STDOUT, "\nPHP C safe event: " . $event);
    }

    #[Group('fault_lab')]
    public function testToxiproxyLatencyHonorsDeadline(): void
    {
        $api = new Client(['base_uri' => 'http://toxiproxy:8474', 'timeout' => 2, 'proxy' => '']);
        $name = 'php-latency';
        $api->post('/proxies/origin/toxics', ['json' => [
            'name' => $name, 'type' => 'latency', 'stream' => 'downstream', 'attributes' => ['latency' => 800],
        ]]);
        try {
            $http = $this->transport(seconds: 0.16, deadline: 0.35);
            $started = hrtime(true);
            $this->failure($http, 'http://toxiproxy:8666/health', 'read_timeout');
            $elapsed = (hrtime(true) - $started) / 1e9;
            self::assertLessThan(0.5, $elapsed);
            self::assertSame(2, $http->metrics()['requests']);
            self::assertSame(1, $http->metrics()['retries']);
            fwrite(STDOUT, "\nPHP E " . json_encode($http->metrics() + ['elapsed_ms' => round($elapsed * 1000)]) . "\n");
        } finally {
            $api->delete('/proxies/origin/toxics/' . $name);
        }
        self::assertSame('ok', $this->transport()->html('http://toxiproxy:8666/health'));
    }

    #[Group('browser_proxy')]
    public function testBrowserProxyRoutesNavigationAndResources(): void
    {
        $browser = new BrowserSession(new BrowserConfig(proxy: 'proxy-browser:3128'));
        try {
            $browser->start();
            $browser->navigate(self::ORIGIN . '/reliability/browser');
            $browser->wait(WebDriverExpectedCondition::presenceOfElementLocated(WebDriverBy::id('browser-proxy')), 'proxy lab marker');
            $browser->wait(static fn ($driver) => $driver->executeScript(
                "return performance.getEntriesByType('resource').some(entry => entry.name.endsWith('/reliability/pixel'));"
            ), 'proxy lab image');
            self::assertStringContainsString('Local proxy browser', $browser->html());
        } finally {
            $browser->quit();
        }
    }

    #[Group('browser_proxy')]
    public function testBrowserCapabilityDoesNotAuthenticateToSquid(): void
    {
        $browser = new BrowserSession(new BrowserConfig(proxy: 'proxy-a:3128', pageSeconds: 5));
        try {
            $browser->start();
            try {
                $browser->navigate(self::ORIGIN . '/reliability/browser');
            } catch (BrowserException $failure) {
                self::assertContains($failure->category, ['proxy_authentication_failure', 'webdriver_failure', 'navigation_timeout']);
            }
            self::assertSame([], $browser->driver()->findElements(WebDriverBy::id('browser-proxy')));
        } finally {
            $browser->quit();
        }
    }

    private function transport(?ProxyConfig $proxy = null, ?string $trust = null,
        float $seconds = 2, float $deadline = 8, int $attempts = 3): Transport
    {
        return new Transport(new Client(['cookies' => true]), [
            'connect_timeout' => $seconds, 'read_timeout' => $seconds, 'request_delay_ms' => 0,
            'retry' => ['max_attempts' => $attempts, 'initial_delay_seconds' => 0.025, 'jitter_seconds' => 0,
                'max_wait_seconds' => 2, 'max_elapsed_seconds' => $deadline],
        ], $proxy, $trust);
    }

    private function failure(Transport $transport, string $url, string $category, ?int $status = null): void
    {
        try {
            $transport->html($url);
            self::fail("Expected $category");
        } catch (FetchFailure $failure) {
            self::assertSame($category, $failure->category);
            self::assertSame($status, $failure->status);
        }
    }
}
