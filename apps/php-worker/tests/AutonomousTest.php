<?php

declare(strict_types=1);

use EstateWatch\Queue\Cron;
use EstateWatch\Queue\Policy;
use PHPUnit\Framework\TestCase;

final class AutonomousTest extends TestCase
{
    public function testCronUsesUtcAndOnlyMatchesTheCurrentSlot(): void
    {
        $cron = new Cron('0 */6 * * *');
        self::assertTrue($cron->matches(new DateTimeImmutable('2026-12-30T07:00:05+01:00')));
        self::assertFalse($cron->matches(new DateTimeImmutable('2026-12-30T07:01:00+01:00')));
        self::assertTrue((new Cron('0 0 30 12 7'))->matches(new DateTimeImmutable('2026-12-30T00:00:00Z')));
        self::assertTrue((new Cron('0 0 1 12 7'))->matches(new DateTimeImmutable('2026-12-27T00:00:00Z')));
        self::assertFalse((new Cron('0 0 * 12 7'))->matches(new DateTimeImmutable('2026-12-30T00:00:00Z')));
        self::assertTrue((new Cron('0-1/5 0 * * *'))->matches(new DateTimeImmutable('2026-12-30T00:00:00Z')));
    }

    public function testParisCronFollowsWinterAndSummerTime(): void
    {
        $cron = new Cron('0 19 * * *', new DateTimeZone('Europe/Paris'));
        self::assertTrue($cron->matches(new DateTimeImmutable('2026-12-30T18:00:00Z')));
        self::assertFalse($cron->matches(new DateTimeImmutable('2026-12-30T17:00:00Z')));
        self::assertTrue($cron->matches(new DateTimeImmutable('2027-07-01T17:00:00Z')));
        self::assertFalse($cron->matches(new DateTimeImmutable('2027-07-01T18:00:00Z')));
    }

    public function testCronRejectsInvalidFields(): void
    {
        foreach (['* * * *', '60 * * * *', '*/0 * * * *', '* * 0 * *', '* 9-3 * * *'] as $expression) {
            try {
                new Cron($expression);
                self::fail('Accepted invalid cron');
            } catch (InvalidArgumentException $failure) {
                self::assertStringStartsWith('invalid_schedule_', $failure->getMessage());
            }
        }
    }

    public function testRetryPolicySeparatesPartialPermanentAndTransientFailures(): void
    {
        $tiers = getenv('ESTATEWATCH_RETRY_MS');
        putenv('ESTATEWATCH_RETRY_MS=5000,15000,30000');
        try {
            $policy = new Policy(dirname(__DIR__, 3));
            $result = ['status' => 'failed', 'failure_category' => 'rate_limit'];
            self::assertSame([5000, 5000], $policy->delay($result, 1));
            self::assertSame([15000, 15000], $policy->delay($result + ['retry_after_seconds' => 8], 1));
            self::assertSame([31001, null], $policy->delay($result + ['retry_after_seconds' => 31.001], 2));
            self::assertSame([null, null], $policy->delay($result, 4));
            self::assertSame([null, null], $policy->delay(['status' => 'partial'] + $result, 1));
            self::assertSame([null, null], $policy->delay(['failure_category' => 'parsing_failure'] + $result, 1));
            self::assertSame('database_unavailable', Policy::databaseFailure(2013));
            self::assertSame('database_failure', Policy::databaseFailure(1062));
        } finally {
            putenv($tiers === false ? 'ESTATEWATCH_RETRY_MS' : 'ESTATEWATCH_RETRY_MS=' . $tiers);
        }
    }
}
