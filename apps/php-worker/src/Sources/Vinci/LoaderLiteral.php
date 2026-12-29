<?php

declare(strict_types=1);

namespace EstateWatch\Sources\Vinci;

use UnexpectedValueException;

/** Reads the observed TanStack literal subset. Never evaluates script code. */
final class LoaderLiteral
{
    public function __construct(private readonly string $script, private int $offset) {}

    public function value(int $depth = 0): mixed
    {
        if ($depth > 20) {
            throw new UnexpectedValueException('Vinci payload nesting exceeds limit');
        }
        $this->take('\\$R\\[\d+\]=');
        if ($this->take('\{') !== null) {
            $object = [];
            if ($this->take('\}') !== null) {
                return $object;
            }
            do {
                $key = $this->take('[A-Za-z_][A-Za-z_0-9]*:');
                if ($key === null) {
                    throw new UnexpectedValueException('Invalid Vinci object key');
                }
                $object[substr($key, 0, -1)] = $this->value($depth + 1);
            } while ($this->take(',') !== null);
            $this->expect('\}');
            return $object;
        }
        if ($this->take('\[') !== null) {
            $items = [];
            if ($this->take('\]') !== null) {
                return $items;
            }
            do {
                $items[] = $this->value($depth + 1);
            } while ($this->take(',') !== null);
            $this->expect('\]');
            return $items;
        }
        $token = $this->take(<<<'REGEX'
"(?:[^"\\\x00-\x1f]|\\.)*"|null|!0|!1|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?
REGEX);
        return match ($token) {
            null => throw new UnexpectedValueException('Unsupported Vinci literal'),
            'null' => null,
            '!0' => true,
            '!1' => false,
            // Keep numeric tokens as strings so money never passes through a float.
            default => $token[0] === '"' ? $this->string($token) : $token,
        };
    }

    private function string(string $token): string
    {
        $json = preg_replace_callback(<<<'REGEX'
~\\(.)~s
REGEX, static fn (array $match): string => $match[1] === "'" ? "'" : $match[0], $token);
        return json_decode($json, true, flags: JSON_THROW_ON_ERROR);
    }

    private function expect(string $pattern): void
    {
        if ($this->take($pattern) === null) {
            throw new UnexpectedValueException('Incomplete Vinci literal');
        }
    }

    private function take(string $pattern): ?string
    {
        if (preg_match('~\G(?:' . $pattern . ')~', $this->script, $match, 0, $this->offset) !== 1) {
            return null;
        }
        $this->offset += strlen($match[0]);
        return $match[0];
    }
}
