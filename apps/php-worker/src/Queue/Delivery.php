<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use DateTimeImmutable;
use EstateWatch\Persistence\Database;
use EstateWatch\Scrape;
use InvalidArgumentException;
use Psr\Log\LoggerInterface;

final class Delivery
{
    public static function run(string $root, Jobs $jobs, LoggerInterface $log, array $input): array
    {
        $context = $input['context'];
        $body = base64_decode($input['body'], true);
        $broker = new Broker($root, $log);
        Lifecycle::fixturePause('before_claim');
        try {
            if ($input['size'] > Jobs::MAX_BYTES) {
                throw new InvalidArgumentException('message_too_large');
            }
            $job = $jobs->decode($body, checkSource: false);
            $context += ['job_id' => $job->job_id, 'source_code' => $job->source_code,
                'correlation_id' => $job->correlation_id, 'requested_at' => $job->requested_at, 'attempt' => $job->attempt];
            if (isset($job->proxy_pool)) {
                $context['proxy_pool'] = $job->proxy_pool;
            }
            if (isset($job->proxy_fault)) {
                $context['proxy_fault'] = $job->proxy_fault;
            }
            if ($job->worker_language !== 'php' || $context['routing_key'] !== 'scrape.php') {
                throw new InvalidArgumentException('delivery_route_mismatch');
            }
            $lifecycle = new Lifecycle(Database::connect(), new Policy($root), $log);
            $invalid = null;
            try {
                $source = $jobs->validate($job);
            } catch (InvalidArgumentException $failure) {
                if (!$lifecycle->query('SELECT 1 FROM sources WHERE code = ?', [$job->source_code])->fetchColumn()) {
                    throw $failure;
                }
                $invalid = $failure->getMessage();
            }
            $context['schedule_delay_ms'] = isset($job->scheduled_at, $context['published_at'])
                ? max(0, (int) round(1000 * ((float) (new DateTimeImmutable($context['published_at']))->format('U.u')
                    - (float) (new DateTimeImmutable($job->scheduled_at))->format('U.u')))) : null;
            $result = $lifecycle->work($job, $context, static fn(array $execution, \PDO $db, \Closure $retryAfter): array =>
                Scrape::execute($root, $source, $job->limits->max_pages, $job->limits->max_listings, $log, $execution, $db, $retryAfter), $invalid);
            if ($result['action'] !== 'wait') {
                $receipt = $lifecycle->dispatch($job->job_id, $broker);
                if ($receipt['outcome'] === 'dispatch_busy') {
                    $result = ['action' => 'wait', 'reason' => 'dispatch_busy'];
                }
            }
            $result['end_to_end_ms'] = max(0, (int) round((microtime(true)
                - (float) (new DateTimeImmutable($job->requested_at))->format('U.u')) * 1000));
            return $result + $context;
        } catch (InvalidArgumentException $failure) {
            $broker->quarantine('php', $failure->getMessage(), $context, $body);
            $log->warning('job_rejected', $context + ['reason' => $failure->getMessage()]);
            return ['action' => 'quarantined'] + $context;
        }
    }
}
