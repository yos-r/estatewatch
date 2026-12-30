<?php

declare(strict_types=1);

use EstateWatch\Queue\Jobs;
use EstateWatch\Scrape;
use PHPUnit\Framework\TestCase;

final class JobsTest extends TestCase
{
    private string $shared = __DIR__ . '/../../../shared';

    public function testSharedContractAndRegistry(): void
    {
        $registry = array_column(json_decode(file_get_contents($this->shared . '/source-configs/sources.json'), true), null, 'code');
        $jobs = new Jobs(dirname($this->shared), $registry);
        $fixture = file_get_contents($this->shared . '/fixtures/queue/job.json');
        $job = $jobs->decode($fixture);
        self::assertSame('immoland', $jobs->validate($job)['code']);
        foreach (['vinci' => 'php', 'century21' => 'php', 'tecnocasa' => 'php', 'immoland' => 'python', 'remax' => 'python'] as $code => $language) {
            $created = $jobs->create(Scrape::source($registry, $code, verifiedOnly: true), 1, 1);
            $roundTrip = $jobs->decode(json_encode($created, JSON_THROW_ON_ERROR));
            self::assertSame($language, $roundTrip->worker_language);
            self::assertSame($code, $roundTrip->source_code);
            self::assertNotSame($created->job_id, $created->correlation_id);
        }
    }

    public function testRejectsInvalidSharedCorpusAndMalformedJson(): void
    {
        $registry = array_column(json_decode(file_get_contents($this->shared . '/source-configs/sources.json'), true), null, 'code');
        $jobs = new Jobs(dirname($this->shared), $registry);
        $base = json_decode(file_get_contents($this->shared . '/fixtures/queue/job.json'), true);
        $invalid = ['malformed' => '{', 'oversize' => str_repeat(' ', Jobs::MAX_BYTES + 1)];
        foreach (json_decode(file_get_contents($this->shared . '/fixtures/queue/invalid-overrides.json'), true) as $label => $changes) {
            $invalid[$label] = json_encode(array_replace($base, $changes), JSON_PRESERVE_ZERO_FRACTION | JSON_THROW_ON_ERROR);
        }
        foreach ($invalid as $label => $body) {
            try {
                $jobs->decode($body);
                self::fail("Accepted $label");
            } catch (InvalidArgumentException $failure) {
                self::assertNotSame('', $failure->getMessage(), $label);
            }
        }
    }
}
