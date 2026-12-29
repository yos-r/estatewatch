<?php

declare(strict_types=1);

namespace EstateWatch\Normalization;

final class Terms
{
    private array $dictionary;

    public function __construct(string $file)
    {
        $this->dictionary = json_decode(file_get_contents($file), true, flags: JSON_THROW_ON_ERROR);
    }

    public function lookup(string $group, ?string $label): ?string
    {
        if ($label === null) {
            return null;
        }
        $key = self::key($label);
        foreach ($this->dictionary[$group] as $code => $labels) {
            if (in_array($key, array_map(self::key(...), $labels), true)) {
                return $code;
            }
        }
        return null;
    }

    public function priceOnRequest(?string $label): ?bool
    {
        return $label !== null && in_array(self::key($label), $this->dictionary['price_on_request'], true) ? true : null;
    }

    public static function text(?string $value): ?string
    {
        if ($value === null) {
            return null;
        }
        $trimmed = trim(preg_replace('/\p{Zs}/u', ' ', $value));
        return $trimmed === '' ? null : $trimmed;
    }

    public static function redactContacts(?string $value): ?string
    {
        return $value === null ? null : preg_replace(
            '/[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)(?:\+216[ .-]*)?[24579]\d(?:[ .-]*\d{2}){3}(?!\d)/iu',
            '[contact removed]',
            $value
        );
    }

    public static function key(string $value): string
    {
        return mb_strtolower(\Normalizer::normalize(self::text($value) ?? ''));
    }

    public static function money(?string $value): ?string
    {
        if ($value === null) {
            return null;
        }
        $value = preg_replace('/(?:\s*(?:TND|DT|dinars?|د\.?\s*ت|دينار))$/iu', '', self::text($value) ?? '');
        $value = strtr(trim($value), ['٠'=>'0','١'=>'1','٢'=>'2','٣'=>'3','٤'=>'4','٥'=>'5','٦'=>'6','٧'=>'7','٨'=>'8','٩'=>'9','٫'=>'.','٬'=>',']);
        // A lone punctuation separator with three digits is ambiguous without source context.
        if (preg_match('/^\d{1,3}(?: \d{3})+(?:[.,]\d{1,3})?$/D', $value)) {
            $value = str_replace(' ', '', $value);
        } elseif (preg_match('/^\d{1,3}(?:,\d{3})+\.\d{1,3}$/D', $value)) {
            $value = str_replace(',', '', $value);
        } elseif (preg_match('/^\d{1,3}(?:\.\d{3})+,\d{1,3}$/D', $value)) {
            $value = str_replace('.', '', $value);
        } elseif (preg_match('/^\d{1,3}[.,]\d{3}$/D', $value)) {
            return null;
        }
        return self::plainMoney(str_replace(',', '.', $value));
    }

    public static function plainMoney(?string $value): ?string
    {
        if ($value === null || !preg_match('/^(\d+)(?:\.(\d{1,3}))?$/D', $value, $parts)) {
            return null;
        }
        $whole = ltrim($parts[1], '0') ?: '0';
        return strlen($whole) <= 13 ? $whole . '.' . str_pad($parts[2] ?? '', 3, '0') : null;
    }

    public static function area(?string $value): ?float
    {
        $value = preg_replace('/\s*(?:m²|m2|m\^2|م²|م2)$/iu', '', self::text($value) ?? '');
        $value = str_replace(',', '.', $value);
        return preg_match('/^\d+(?:\.\d+)?$/D', $value) && is_finite((float) $value) && (float) $value > 0 ? round((float) $value, 6) ?: null : null;
    }

    public static function typology(?string $text): ?string
    {
        return preg_match('/\bS\s*\+?\s*(\d{1,2})\b/iu', self::text($text) ?? '', $parts) ? 'S+' . (int) $parts[1] : null;
    }
}
