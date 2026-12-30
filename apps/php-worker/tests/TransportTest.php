<?php

declare(strict_types=1);

use EstateWatch\Http\FetchFailure;
use EstateWatch\Http\Transport;
use GuzzleHttp\Client;
use GuzzleHttp\Handler\MockHandler;
use GuzzleHttp\Exception\ConnectException;
use GuzzleHttp\Psr7\Request;
use GuzzleHttp\Psr7\Response;
use PHPUnit\Framework\TestCase;

final class TransportTest extends TestCase
{
    public function testTransientResponseRetried(): void
    {
        $http = $this->transport(new Response(500), new Response(200, ['Content-Type' => 'text/html'], '<p>OK</p>'));
        self::assertSame('<p>OK</p>', $http->html('https://example.test/'));
        self::assertSame([500 => 1, 200 => 1], $http->metrics()['statuses']);
        self::assertSame(1, $http->metrics()['retries']);
    }

    public function testDeniedResponseIsNeverRetried(): void
    {
        $http = $this->transport(new Response(403));
        try {
            $http->html('https://example.test/');
            self::fail('Expected access denial');
        } catch (FetchFailure $error) {
            self::assertSame('access_denied', $error->category);
            self::assertSame(1, $http->metrics()['requests']);
        }
    }

    public function testRetryAfterBeyondBudgetStopsInsteadOfRetryingEarly(): void
    {
        $http = $this->transport(new Response(429, ['Retry-After' => '300']));
        try {
            $http->html('https://example.test/');
            self::fail('Expected rate limit');
        } catch (FetchFailure $error) {
            self::assertSame('rate_limit', $error->category);
            self::assertSame(0, $http->metrics()['retries']);
        }
    }

    public function testBackoffJitterAndCapWithInjectedTime(): void
    {
        $now = 0.0;
        $pauses = [];
        $transport = new Transport(
            new Client(['handler' => new MockHandler([new Response(500), new Response(500), new Response(500), new Response(503)])]),
            ['connect_timeout' => 1, 'read_timeout' => 1, 'request_delay_ms' => 0,
                'retry' => ['max_attempts' => 4, 'max_wait_seconds' => 1.4, 'jitter_seconds' => 0.25]],
            clock: static function () use (&$now) { return $now; },
            sleep: static function (float $delay) use (&$now, &$pauses) { $now += $delay; $pauses[] = $delay; },
            random: static fn () => 1.0,
        );
        try {
            $transport->html('http://example.test/');
            self::fail('Expected exhausted transient error');
        } catch (FetchFailure $error) {
            self::assertSame('transient_server', $error->category);
            self::assertSame([0.75, 1.25, 1.4], array_map(static fn ($delay) => round($delay, 2), $pauses));
            self::assertSame(3, $transport->metrics()['retries']);
        }
    }

    public function testRetryAfterDatesAndDeadline(): void
    {
        $wall = strtotime('2026-01-01T00:00:00Z');
        self::assertSame(2.0, Transport::retryAfter('Thu, 01 Jan 2026 00:00:02 GMT', $wall));
        self::assertSame(2.0, Transport::retryAfter('2', $wall));
        self::assertNull(Transport::retryAfter('tomorrow', $wall));
        $transport = new Transport(new Client(['handler' => new MockHandler([new Response(429,
            ['Retry-After' => 'Thu, 01 Jan 2026 00:00:02 GMT'])])]), [
            'connect_timeout' => 1, 'read_timeout' => 1, 'request_delay_ms' => 0,
            'retry' => ['max_attempts' => 3, 'max_wait_seconds' => 5, 'max_elapsed_seconds' => 1],
        ], clock: static fn () => 0.0, sleep: static fn () => self::fail('No retry can fit'),
            wallClock: static fn () => $wall);
        try {
            $transport->html('http://example.test/');
            self::fail('Expected deferred rate limit');
        } catch (FetchFailure $error) {
            self::assertSame('rate_limit', $error->category);
            self::assertSame(0, $transport->metrics()['retries']);
        }
    }

    public function testDnsAndTlsFailuresDoNotRetry(): void
    {
        foreach ([6 => 'dns_failure', 60 => 'tls_failure'] as $errno => $category) {
            $network = new ConnectException('sensitive library diagnostic', new Request('GET', 'http://fixture.test'),
                null, ['errno' => $errno]);
            $http = new Transport(new Client(['handler' => new MockHandler([$network])]), [
                'connect_timeout' => 1, 'read_timeout' => 1, 'request_delay_ms' => 0,
                'retry' => ['max_attempts' => 2, 'max_wait_seconds' => 1],
            ]);
            try {
                $http->html('http://fixture.test');
                self::fail('Expected network failure');
            } catch (FetchFailure $error) {
                self::assertSame($category, $error->getMessage());
                self::assertSame(1, $http->metrics()['requests']);
            }
        }
    }

    private function transport(Response ...$responses): Transport
    {
        $now = 0.0;
        return new Transport(new Client(['handler' => new MockHandler($responses)]), [
            'connect_timeout' => 1, 'read_timeout' => 1, 'request_delay_ms' => 0,
            'retry' => ['max_attempts' => 2, 'max_wait_seconds' => 1],
        ], clock: static function () use (&$now) { return $now; },
            sleep: static function (float $delay) use (&$now) { $now += $delay; });
    }
}
