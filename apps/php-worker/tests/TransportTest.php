<?php

declare(strict_types=1);

use EstateWatch\Http\FetchFailure;
use EstateWatch\Http\Transport;
use GuzzleHttp\Client;
use GuzzleHttp\Handler\MockHandler;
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

    private function transport(Response ...$responses): Transport
    {
        return new Transport(new Client(['handler' => new MockHandler($responses)]), [
            'connect_timeout' => 1, 'read_timeout' => 1, 'request_delay_ms' => 0,
            'retry' => ['max_attempts' => 2, 'max_wait_seconds' => 1],
        ]);
    }
}
