<?php

declare(strict_types=1);

namespace EstateWatch\Normalization;

use DomainException;
use GuzzleHttp\Psr7\Uri;
use Normalizer as UnicodeNormalizer;
use Opis\JsonSchema\Errors\ErrorFormatter;
use Opis\JsonSchema\Validator;

final class ListingContract
{
    private const JSON_FLAGS = JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_LINE_TERMINATORS;
    private readonly object $schema;
    private readonly Validator $validator;

    public function __construct(string $file)
    {
        $this->schema = json_decode(file_get_contents($file), flags: JSON_THROW_ON_ERROR);
        $this->validator = new Validator();
        $this->validator->parser()->setOption('allowDefaults', false);
    }

    public function blank(): array
    {
        return $this->defaults($this->schema);
    }

    private function defaults(object $node): mixed
    {
        if (isset($node->properties)) {
            return array_map($this->defaults(...), (array) $node->properties);
        }
        return $node->default;
    }

    public function validate(array $record): void
    {
        $result = $this->validator->validate(json_decode(self::json($record), flags: JSON_THROW_ON_ERROR), $this->schema);
        if (!$result->isValid()) {
            $paths = array_keys((new ErrorFormatter())->format($result->error()));
            throw new DomainException('Listing schema validation failed at ' . implode(', ', $paths));
        }
        foreach (['code', 'url'] as $key) {
            if ($record['source'][$key] === null) {
                throw new DomainException('Missing listing source ' . $key);
            }
        }
        self::identity($record['source']);
        if (Terms::text($record['title']) === null) {
            throw new DomainException('Missing listing title');
        }
    }

    public static function identity(array $source): string
    {
        $url = $source['url'] ?? '';
        try {
            $uri = new Uri($url);
        } catch (\InvalidArgumentException) {
            throw new DomainException('Invalid listing source URL');
        }
        if (!in_array($uri->getScheme(), ['http', 'https'], true) || $uri->getHost() === '' || $uri->getUserInfo() !== ''
            || preg_match('~[\s<>]|\\\\~', $url)) {
            throw new DomainException('Invalid listing source URL');
        }
        $identifier = $source['external_id'];
        if ($identifier !== null) {
            if (Terms::text($identifier) === null) {
                throw new DomainException('Invalid external listing identity');
            }
            return 'id:' . $identifier;
        }
        $uri = $uri->withFragment('')->withPath($uri->getPath() ?: '/');
        return 'url:' . hash('sha256', (string) $uri);
    }

    public static function json(mixed $value): string
    {
        return json_encode($value, self::JSON_FLAGS);
    }

    public static function hash(array $record): string
    {
        return hash('sha256', self::json(self::meaningful($record)));
    }

    public static function meaningful(array $record): array
    {
        unset($record['metadata'], $record['lifecycle']);
        foreach ([$record['amenities'], $record['media']['image_urls']] as $index => $values) {
            $values = array_map(static fn (string $value): string => UnicodeNormalizer::normalize($value), $values);
            $values = array_values(array_unique($values));
            sort($values, SORT_STRING);
            if ($index === 0) {
                $record['amenities'] = $values;
            } else {
                $record['media']['image_urls'] = $values;
            }
        }
        return self::canonical($record);
    }

    public static function changedFields(array $previous, array $current): array
    {
        return self::differences(self::meaningful($previous), self::meaningful($current));
    }

    private static function differences(array $previous, array $current, string $prefix = ''): array
    {
        $fields = [];
        foreach (array_unique(array_merge(array_keys($previous), array_keys($current))) as $key) {
            $old = $previous[$key] ?? null;
            $new = $current[$key] ?? null;
            if ($old === $new) {
                continue;
            }
            $path = $prefix . $key;
            if (is_array($old) && is_array($new) && !array_is_list($old) && !array_is_list($new)) {
                array_push($fields, ...self::differences($old, $new, $path . '.'));
            } else {
                $fields[] = $path;
            }
        }
        return $fields;
    }

    private static function canonical(mixed $value): mixed
    {
        if (is_string($value)) {
            return UnicodeNormalizer::normalize($value);
        }
        if (!is_array($value)) {
            return $value;
        }
        if (!array_is_list($value)) {
            ksort($value, SORT_STRING);
        }
        foreach ($value as $key => $item) {
            // Number fields in these sections use fixed six-place decimal strings in the hash.
            if (in_array($key, ['latitude', 'longitude', 'total_area_m2', 'living_area_m2', 'land_area_m2', 'built_area_m2'], true) && $item !== null) {
                $rounded = round((float) $item, 6, PHP_ROUND_HALF_UP);
                $value[$key] = number_format($rounded == 0.0 ? 0.0 : $rounded, 6, '.', '');
            } else {
                $value[$key] = self::canonical($item);
            }
        }
        return $value;
    }
}
