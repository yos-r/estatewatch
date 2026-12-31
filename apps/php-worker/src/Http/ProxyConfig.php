<?php

declare(strict_types=1);

namespace EstateWatch\Http;

final readonly class ProxyConfig
{
    public function __construct(public string $url, public string $id) {}

    public static function environment(): ?self
    {
        $endpoint = getenv('ESTATEWATCH_PROXY_URL') ?: '';
        if ($endpoint === '') {
            return null;
        }
        return self::fromEndpoint($endpoint, getenv('ESTATEWATCH_PROXY_ID') ?: 'configured');
    }

    public static function fromEndpoint(string $endpoint, string $id): self
    {
        $parts = parse_url($endpoint);
        $user = getenv('ESTATEWATCH_PROXY_USER');
        $password = getenv('ESTATEWATCH_PROXY_PASSWORD');
        $user = $user === false ? '' : $user;
        $password = $password === false ? '' : $password;
        if (($parts['scheme'] ?? null) !== 'http' || empty($parts['host']) || empty($parts['port'])
            || isset($parts['user']) || isset($parts['query']) || isset($parts['fragment'])
            || !in_array($parts['path'] ?? '', ['', '/'], true) || preg_match('/\s/', $endpoint)
            || ($user === '') !== ($password === '') || !preg_match('/^[a-zA-Z0-9_-]{1,40}$/D', $id)) {
            throw new \InvalidArgumentException('invalid_proxy_configuration');
        }
        $credentials = $user === '' ? '' : rawurlencode($user) . ':' . rawurlencode($password) . '@';
        return new self('http://' . $credentials . $parts['host'] . ':' . $parts['port'], $id);
    }
}
