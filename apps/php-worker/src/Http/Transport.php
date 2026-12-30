<?php

declare(strict_types=1);

namespace EstateWatch\Http;

use Closure;
use GuzzleHttp\ClientInterface;
use GuzzleHttp\Exception\TransferException;
use Psr\Log\LoggerInterface;

final class Transport
{
    private const TRANSIENT = ['connection_refused', 'connection_failure', 'connect_timeout', 'read_timeout',
        'timeout', 'transient_server', 'rate_limit', 'proxy_connection_failure', 'request_timeout'];
    private array $nextRequest = [];
    private array $metrics = [
        'requests' => 0, 'retries' => 0, 'statuses' => [], 'decoded_bytes' => 0, 'request_ms' => 0,
        'max_request_ms' => 0, 'successful_requests' => 0, 'failed_requests' => 0, 'timeouts' => 0,
        'proxy_failures' => 0, 'proxy_authentication_failures' => 0, 'error_categories' => [],
    ];
    private readonly Closure $clock;
    private readonly Closure $sleep;
    private readonly Closure $random;
    private readonly Closure $wallClock;
    private readonly float $deadline;
    private ?LoggerInterface $logger = null;
    private array $context = [];
    private ?Closure $onRetryAfter = null;

    public function __construct(
        private readonly ClientInterface $client,
        private readonly array $source,
        private readonly ?ProxyConfig $proxy = null,
        private readonly ?string $caBundle = null,
        ?Closure $clock = null,
        ?Closure $sleep = null,
        ?Closure $random = null,
        ?Closure $wallClock = null,
    ) {
        $this->clock = $clock ?? static fn (): float => hrtime(true) / 1e9;
        $this->sleep = $sleep ?? static fn (float $seconds) => usleep((int) ceil($seconds * 1e6));
        $this->random = $random ?? static fn (): float => random_int(0, 1_000_000) / 1_000_000;
        $this->wallClock = $wallClock ?? time(...);
        $this->deadline = ($this->clock)() + ($source['retry']['max_elapsed_seconds'] ?? 300);
    }

    public function observe(LoggerInterface $logger, array $context, ?Closure $onRetryAfter = null): void
    {
        $this->logger = $logger;
        $this->context = $context;
        $this->onRetryAfter = $onRetryAfter;
    }

    public function html(string $url): string
    {
        $policy = $this->source['retry'];
        $host = strtolower((string) parse_url($url, PHP_URL_HOST));
        $earliest = $this->nextRequest[$host] ?? 0;
        $previous = null;
        for ($attempt = 1; $attempt <= $policy['max_attempts']; $attempt++) {
            $now = ($this->clock)();
            if (max($now, $earliest) >= $this->deadline) {
                throw $previous ?? new FetchFailure('job_deadline');
            }
            if ($earliest > $now) {
                ($this->sleep)($earliest - $now);
            }
            $started = ($this->clock)();
            if ($this->deadline - $started < 0.001) {
                throw $previous ?? new FetchFailure('job_deadline');
            }
            $this->metrics['requests']++;
            $this->metrics['retries'] += (int) ($attempt > 1);
            $status = $retryAfter = $failure = null;
            $body = '';
            try {
                $response = $this->client->request('GET', $url, [
                    'connect_timeout' => min($this->source['connect_timeout'], $this->deadline - $started),
                    'timeout' => min($this->source['read_timeout'], $this->deadline - $started),
                    'allow_redirects' => false,
                    'http_errors' => false,
                    'verify' => $this->caBundle ?? true,
                    'proxy' => $this->proxy?->url ?? '',
                    // A configured route applies even if the worker inherits NO_PROXY.
                    'curl' => [CURLOPT_NOPROXY => ''],
                ]);
                $status = $response->getStatusCode();
                $this->countStatus($status, $response->getBody()->getSize() ?? 0);
                if ($status === 200) {
                    $body = (string) $response->getBody();
                    $mime = strtolower(trim(explode(';', $response->getHeaderLine('Content-Type'), 2)[0]));
                    if ($mime !== 'text/html' || trim($body) === '') {
                        $failure = new FetchFailure($mime === 'text/html' ? 'invalid_response' : 'unexpected_content_type', $status);
                    }
                } else {
                    $failure = self::statusFailure($status);
                    $retryAfter = self::retryAfter($response->getHeaderLine('Retry-After'), ($this->wallClock)());
                }
            } catch (TransferException $error) {
                $failure = $this->classify($error);
                $status = $failure->status;
                if ($status !== null) {
                    $this->countStatus($status, 0);
                }
            }

            $finished = ($this->clock)();
            $duration = (int) round(($finished - $started) * 1000);
            $this->metrics['request_ms'] += $duration;
            $this->metrics['max_request_ms'] = max($this->metrics['max_request_ms'], $duration);
            $this->metrics[$failure === null ? 'successful_requests' : 'failed_requests']++;
            if ($failure !== null) {
                $category = $failure->category;
                $this->metrics['error_categories'][$category] = ($this->metrics['error_categories'][$category] ?? 0) + 1;
                $this->metrics['timeouts'] += (int) str_contains($category, 'timeout');
                $this->metrics['proxy_failures'] += (int) ($category === 'proxy_connection_failure');
                $this->metrics['proxy_authentication_failures'] += (int) ($category === 'proxy_authentication_failure');
                if ($category === 'rate_limit') {
                    $retryAfter ??= 1.0;
                }
            }
            if ($retryAfter !== null) {
                if ($this->onRetryAfter !== null && $retryAfter > 0 && in_array($failure?->category, self::TRANSIENT, true)) {
                    ($this->onRetryAfter)($retryAfter);
                }
                $this->metrics['retry_after_seconds'] = max($this->metrics['retry_after_seconds'] ?? 0, $retryAfter);
            }
            $earliest = $finished + max(($this->source['request_delay_ms'] ?? 0) / 1000, $retryAfter ?? 0);
            $this->nextRequest[$host] = $earliest;
            $this->logger?->log($failure === null ? 'debug' : 'warning', $failure === null ? 'http_success' : 'http_failure',
                $this->context + ['operation' => 'GET', 'url' => self::safeUrl($url), 'status' => $status, 'attempt' => $attempt,
                    'proxy_id' => $this->proxy?->id, 'category' => $failure?->category, 'duration_ms' => $duration,
                    'retry_after_seconds' => $retryAfter]);

            if ($failure === null) {
                if ($finished >= $this->deadline) {
                    throw new FetchFailure('job_deadline');
                }
                return $body;
            }
            if ($attempt >= $policy['max_attempts'] || ($retryAfter ?? 0) > $policy['max_wait_seconds']
                || !in_array($failure->category, self::TRANSIENT, true)) {
                throw $failure;
            }
            $backoff = min($policy['max_wait_seconds'],
                ($policy['initial_delay_seconds'] ?? 0.5) * ($policy['backoff_multiplier'] ?? 2) ** ($attempt - 1)
                + ($this->random)() * ($policy['jitter_seconds'] ?? 0.25));
            $earliest = max($earliest, $finished + $backoff);
            $previous = $failure;
        }
        throw new \LogicException('Empty retry policy');
    }

    public static function statusFailure(int $status): FetchFailure
    {
        return new FetchFailure(match (true) {
            $status === 400 => 'bad_request',
            $status === 404 => 'not_found',
            $status === 401 => 'authentication_failure',
            in_array($status, [403, 451], true) => 'access_denied',
            $status === 407 => 'proxy_authentication_failure',
            $status === 408 => 'request_timeout',
            $status === 429 => 'rate_limit',
            in_array($status, [500, 502, 503, 504], true) => 'transient_server',
            $status >= 300 && $status < 400 => 'redirect',
            default => 'http_error',
        }, $status);
    }

    public static function retryAfter(string $header, int $now): ?float
    {
        $header = trim($header);
        if (ctype_digit($header)) {
            return min((float) $header, 1_000_000_000);
        }
        if (!preg_match('/^(?:[A-Z][a-z]{2}, \d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}:\d{2} GMT|[A-Z][a-z]+, \d{2}-[A-Z][a-z]{2}-\d{2} \d{2}:\d{2}:\d{2} GMT|[A-Z][a-z]{2} [A-Z][a-z]{2} +\d{1,2} \d{2}:\d{2}:\d{2} \d{4})$/D', $header)) {
            return null;
        }
        $date = strtotime(str_ends_with($header, ' GMT') ? $header : $header . ' GMT');
        return $date === false ? null : max(0, $date - $now);
    }

    private function classify(TransferException $error): FetchFailure
    {
        $info = method_exists($error, 'getHandlerContext') ? $error->getHandlerContext() : [];
        $errno = $info['errno'] ?? null;
        if ($this->proxy !== null) {
            $connectStatus = (int) ($info['http_connectcode'] ?? 0);
            if ($errno === 56 && preg_match('/(?:CONNECT tunnel failed, response|HTTP code) ([45][0-9]{2})\b/i',
                $info['error'] ?? '', $match)) {
                $connectStatus = (int) $match[1];
            }
            if ($connectStatus >= 400) {
                return self::statusFailure($connectStatus);
            }
        }
        return new FetchFailure(match ($errno) {
            5, 97 => 'proxy_connection_failure',
            6 => 'dns_failure',
            7 => $this->proxy !== null ? 'proxy_connection_failure'
                : (preg_match('/refused|could not connect to server/i', $info['error'] ?? '') ? 'connection_refused' : 'connection_failure'),
            28 => (!empty($info['connect_time']) || !empty($info['pretransfer_time'])) ? 'read_timeout'
                : ($this->proxy !== null ? 'proxy_connection_failure' : 'connect_timeout'),
            18, 52, 55, 56 => 'connection_failure',
            35, 51, 58, 60, 77, 83, 90, 91 => 'tls_failure',
            default => 'invalid_response',
        });
    }

    private static function safeUrl(string $url): string
    {
        $parts = parse_url($url);
        return ($parts['scheme'] ?? 'http') . '://' . ($parts['host'] ?? '')
            . (isset($parts['port']) ? ':' . $parts['port'] : '');
    }

    private function countStatus(int $status, int $bytes): void
    {
        $this->metrics['statuses'][$status] = ($this->metrics['statuses'][$status] ?? 0) + 1;
        $this->metrics['decoded_bytes'] += $bytes;
    }

    public function metrics(): array
    {
        return $this->metrics;
    }
}
