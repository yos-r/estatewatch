<?php

declare(strict_types=1);

namespace EstateWatch\Http;

use GuzzleHttp\ClientInterface;
use GuzzleHttp\Exception\TransferException;

final class Transport
{
    private int $nextRequest = 0;
    private array $metrics = ['requests' => 0, 'retries' => 0, 'statuses' => [], 'decoded_bytes' => 0, 'request_ms' => 0];

    public function __construct(private readonly ClientInterface $client, private readonly array $source) {}

    public function html(string $url): string
    {
        $policy = $this->source['retry'];
        for ($attempt = 1; ; $attempt++) {
            $waitMicros = (int) ceil(($this->nextRequest - hrtime(true)) / 1000);
            if ($waitMicros > 0) {
                usleep($waitMicros);
            }
            $this->metrics['requests']++;
            $started = hrtime(true);
            $retryAfter = null;
            try {
                $response = $this->client->request('GET', $url, [
                    'connect_timeout' => $this->source['connect_timeout'],
                    'timeout' => $this->source['read_timeout'],
                    'allow_redirects' => false,
                    'http_errors' => false,
                    'verify' => true,
                ]);
                $status = $response->getStatusCode();
                $this->metrics['statuses'][$status] = ($this->metrics['statuses'][$status] ?? 0) + 1;
                $this->metrics['decoded_bytes'] += $response->getBody()->getSize() ?? 0;
                if ($status === 200) {
                    $body = (string) $response->getBody();
                    if (!str_contains(strtolower($response->getHeaderLine('Content-Type')), 'text/html') || trim($body) === '') {
                        throw new FetchFailure('invalid_response', $status);
                    }
                    return $body;
                }
                $category = match (true) {
                    $status === 401 => 'authentication_failure',
                    in_array($status, [403, 451], true) => 'access_denied',
                    $status === 429 => 'rate_limit',
                    in_array($status, [500, 502, 503, 504], true) => 'transient_server',
                    default => 'invalid_response',
                };
                $failure = new FetchFailure($category, $status);
                $header = trim($response->getHeaderLine('Retry-After'));
                if ($header !== '') {
                    $time = ctype_digit($header) ? null : strtotime($header);
                    $retryAfter = ctype_digit($header) ? (int) $header : ($time === false ? null : max(0, $time - time()));
                }
            } catch (TransferException $error) {
                $context = method_exists($error, 'getHandlerContext') ? $error->getHandlerContext() : [];
                $failure = new FetchFailure(match ($context['errno'] ?? null) {
                    6 => 'dns_failure',
                    7, 52, 55, 56 => 'connection_failure',
                    28 => 'timeout',
                    35, 51, 58, 60, 77, 83, 90, 91 => 'tls_failure',
                    default => 'invalid_response',
                });
            } finally {
                $finished = hrtime(true);
                $this->metrics['request_ms'] += (int) round(($finished - $started) / 1e6);
                $this->nextRequest = $finished + $this->source['request_delay_ms'] * 1_000_000;
            }

            if ($attempt >= $policy['max_attempts'] || ($retryAfter ?? 0) > $policy['max_wait_seconds']
                || !in_array($failure->category, ['timeout', 'connection_failure', 'transient_server', 'rate_limit'], true)) {
                throw $failure;
            }
            $this->metrics['retries']++;
            $backoffMs = min($policy['max_wait_seconds'] * 1000, (2 ** ($attempt - 1)) * 500 + random_int(0, 250));
            $this->nextRequest = max($this->nextRequest, hrtime(true) + max($backoffMs, ($retryAfter ?? 0) * 1000) * 1_000_000);
        }
    }

    public function metrics(): array
    {
        return $this->metrics;
    }
}
