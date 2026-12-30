<?php

declare(strict_types=1);

use EstateWatch\Queue\Cron;

require '/app/apps/php-worker/vendor/autoload.php';

try {
    $requests = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
    $now = intdiv(time(), 60) * 60;
    $result = [];
    foreach ($requests as $code => $schedule) {
        $cron = new Cron($schedule['cron'], new DateTimeZone($schedule['timezone']));
        $next = null;
        if ($schedule['enabled']) {
            // Find the next configured slot in UTC so repeated or skipped local DST hours follow Cron::matches.
            for ($minute = $now + 60, $end = $now + 366 * 86400; $minute <= $end; $minute += 60) {
                $time = new DateTimeImmutable('@' . $minute);
                if ($cron->matches($time)) {
                    $next = $time->format(DATE_ATOM);
                    break;
                }
            }
        }
        $result[$code] = $next;
    }
    echo json_encode($result, JSON_THROW_ON_ERROR);
} catch (InvalidArgumentException) {
    exit(2);
}
