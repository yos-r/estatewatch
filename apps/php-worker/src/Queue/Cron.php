<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use DateTimeImmutable;
use DateTimeZone;
use InvalidArgumentException;

final class Cron
{
    private array $values;

    public function __construct(
        string $expression,
        private readonly DateTimeZone $timezone = new DateTimeZone('UTC'),
    ) {
        $fields = preg_split('/\s+/', trim($expression));
        if (count($fields) !== 5) {
            throw new InvalidArgumentException('invalid_schedule_expression');
        }
        $this->values = [];
        foreach ([[0, 59], [0, 23], [1, 31], [1, 12], [0, 7]] as $index => [$min, $max]) {
            $field = $fields[$index];
            $values = [];
            foreach (explode(',', $field) as $part) {
                if (!preg_match('~^(\*|\d{1,2})(?:-(\d{1,2}))?(?:/(\d{1,2}))?$~D', $part, $match)) {
                    throw new InvalidArgumentException('invalid_schedule_field');
                }
                $start = $match[1] === '*' ? $min : (int) $match[1];
                $end = $match[1] === '*' ? $max : (($match[2] ?? '') === '' ? $start : (int) $match[2]);
                $step = isset($match[3]) ? (int) $match[3] : 1;
                if ($start < $min || $end > $max || $end < $start || $step < 1
                    || ($match[1] === '*' && ($match[2] ?? '') !== '')
                    || (isset($match[3]) && $match[1] !== '*' && ($match[2] ?? '') === '')) {
                    throw new InvalidArgumentException('invalid_schedule_range');
                }
                for ($value = $start; $value <= $end; $value += $step) {
                    $values[$index === 4 && $value === 7 ? 0 : $value] = true;
                }
            }
            $this->values[] = [$values, str_starts_with($field, '*')];
        }
    }

    public function matches(DateTimeImmutable $time): bool
    {
        $time = $time->setTimezone($this->timezone);
        [$minute, $hour, $day, $month, $weekday] = array_map('intval', explode(' ', $time->format('i G j n w')));
        [$dom, $domWildcard] = $this->values[2];
        [$dow, $dowWildcard] = $this->values[4];
        $dayMatch = isset($dom[$day]);
        $weekdayMatch = isset($dow[$weekday]);
        return isset($this->values[0][0][$minute], $this->values[1][0][$hour], $this->values[3][0][$month])
            && (($domWildcard || $dowWildcard) ? $dayMatch && $weekdayMatch : $dayMatch || $weekdayMatch);
    }
}
