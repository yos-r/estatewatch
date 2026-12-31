<?php

declare(strict_types=1);

namespace EstateWatch\Http;

use GuzzleHttp\Client;
use GuzzleHttp\Exception\GuzzleException;
use JsonException;
use Psr\Log\LoggerInterface;

final class JobFault
{
    private Client $api;
    private string $path;

    public function __construct(private readonly array $context, private readonly LoggerInterface $logger)
    {
        $this->api = new Client(['base_uri' => 'http://toxiproxy:8474', 'timeout' => 2,
            'proxy' => '', 'allow_redirects' => false]);
        // The queue holds the source lock for the entire attempt.
        $this->path = '/proxies/estatewatch-job-' . $context['source_code'];
    }

    public function start(string $root, ProxyConfig $route): ?ProxyConfig
    {
        $presets = json_decode(file_get_contents($root . '/shared/source-configs/toxiproxy-presets.json'),
            true, flags: JSON_THROW_ON_ERROR);
        $preset = $presets[$this->context['proxy_fault']];
        $upstream = parse_url($route->url);
        try {
            $this->remove();
            $response = $this->api->post('/proxies', ['json' => [
                'name' => basename($this->path), 'listen' => '0.0.0.0:0',
                'upstream' => $upstream['host'] . ':' . $upstream['port'], 'enabled' => true,
            ]]);
            $created = json_decode((string) $response->getBody(), true, flags: JSON_THROW_ON_ERROR);
            if (!preg_match('/:(\d{1,5})$/D', $created['listen'] ?? '', $match) || !(int) $match[1]) {
                return null;
            }
            $this->api->post($this->path . '/toxics', ['json' => [
                'name' => 'manual-job', 'type' => $preset['type'], 'stream' => 'downstream',
                'toxicity' => 1, 'attributes' => $preset['attributes'],
            ]]);
            $endpoint = 'http://toxiproxy:' . $match[1];
            return isset($upstream['scheme']) ? ProxyConfig::fromEndpoint($endpoint, $route->id)
                : new ProxyConfig($endpoint, $route->id);
        } catch (GuzzleException | JsonException) {
            return null;
        }
    }

    public function close(): void
    {
        try {
            $this->remove();
        } catch (GuzzleException) {
            $this->logger->warning('toxiproxy_cleanup_failed', $this->context);
        }
    }

    private function remove(): void
    {
        try {
            $this->api->delete($this->path);
        } catch (GuzzleException $failure) {
            if ($failure->getCode() !== 404) {
                throw $failure;
            }
        }
    }
}
