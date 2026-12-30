<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use InvalidArgumentException;
use PhpAmqpLib\Channel\AMQPChannel;
use PhpAmqpLib\Connection\AMQPStreamConnection;
use PhpAmqpLib\Exception\AMQPProtocolException;
use PhpAmqpLib\Exception\AMQPTimeoutException;
use PhpAmqpLib\Message\AMQPMessage;
use Psr\Log\LoggerInterface;
use RuntimeException;
use Throwable;

final class Broker
{
    private readonly Policy $policy;

    public function __construct(string $root, private readonly LoggerInterface $logger)
    {
        $this->policy = new Policy($root);
    }

    private function session(callable $use): mixed
    {
        $connection = $channel = null;
        try {
            $heartbeat = self::setting('RABBITMQ_HEARTBEAT', 30, 2, 3600);
            $port = self::setting('RABBITMQ_PORT', 5672, 1, 65535);
            $connection = new AMQPStreamConnection(
                getenv('RABBITMQ_HOST') ?: 'rabbitmq', $port,
                getenv('RABBITMQ_USER') ?: 'estatewatch', getenv('RABBITMQ_PASSWORD') ?: 'estatewatch-queue-local',
                getenv('RABBITMQ_VHOST') ?: 'estatewatch',
                connection_timeout: 5.0, read_write_timeout: max(15, 2 * $heartbeat),
                keepalive: true, heartbeat: $heartbeat, channel_rpc_timeout: 10.0,
            );
            $channel = $connection->channel();
            $this->declare($channel);
            return $use($channel);
        } catch (Throwable $failure) {
            $this->logger->error('broker_operation_failed', ['type' => $failure::class, 'connected' => $connection !== null]);
            throw $failure;
        } finally {
            foreach ([$channel, $connection] as $resource) {
                try {
                    $resource?->close();
                } catch (Throwable) {
                    // A lost session has already relinquished its unsettled deliveries.
                }
            }
        }
    }

    private function declare(AMQPChannel $channel): void
    {
        $topology = $this->policy->topology;
        foreach (['exchange', 'retry_exchange', 'dead_exchange'] as $name) {
            $channel->exchange_declare($topology[$name], 'direct', false, true, false);
        }
        foreach ($topology['queues'] as $route) {
            $key = $route['routing_key'];
            $channel->queue_declare($route['name'], false, true, false, false);
            $channel->queue_bind($route['name'], $topology['exchange'], $key);
            $channel->queue_declare($route['name'] . '.dead', false, true, false, false);
            $channel->queue_bind($route['name'] . '.dead', $topology['dead_exchange'], $key);
            foreach ($this->policy->tiers as $tier) {
                $queue = $route['name'] . '.retry.' . $tier;
                $channel->queue_declare($queue, false, true, false, false, false, new \PhpAmqpLib\Wire\AMQPTable([
                    'x-message-ttl' => $tier, 'x-dead-letter-exchange' => $topology['exchange'],
                    'x-dead-letter-routing-key' => $key,
                ]));
                $channel->queue_bind($queue, $topology['retry_exchange'], $key . '.' . $tier);
            }
        }
    }

    public function send(
        object $job, string $kind, int $tier, ?string $category, ?string $finished, object $original,
    ): array
    {
        $context = ['job_id' => $job->job_id, 'correlation_id' => $job->correlation_id,
            'source_code' => $job->source_code, 'attempt' => $job->attempt];
        $body = $kind === 'dead' ? ['failure_category' => $category, 'failure_details' => $category,
            'failed_at' => $finished, 'attempt_count' => $job->attempt, 'job_id' => $job->job_id,
            'correlation_id' => $job->correlation_id, 'source_code' => $job->source_code, 'original_message' => $original] : $job;
        return $this->confirmed($job->worker_language, $kind, $tier, $body, $context);
    }

    public function quarantine(string $language, string $reason, array $context, string $body): void
    {
        $this->confirmed($language, 'dead', 0, ['failure_category' => 'invalid_message',
            'failure_details' => $reason, 'failed_at' => Jobs::timestamp(microtime(true)),
            'body_sha256' => hash('sha256', $body), 'x_death' => $context['x_death'] ?? []], $context);
    }

    private function confirmed(string $language, string $kind, int $tier, array|object $body, array $context): array
    {
        return $this->session(function (AMQPChannel $channel) use ($language, $kind, $tier, $body, $context): array {
            $topology = $this->policy->topology;
            $route = $topology['queues'][$language];
            $key = $route['routing_key'] . ($kind === 'retry' ? '.' . $tier : '');
            $exchange = $topology[match ($kind) {'retry' => 'retry_exchange', 'dead' => 'dead_exchange', default => 'exchange'}];
            $acked = $nacked = $returned = false;
            $channel->set_ack_handler(static function () use (&$acked): void { $acked = true; });
            $channel->set_nack_handler(static function () use (&$nacked): void { $nacked = true; });
            $channel->set_return_listener(static function () use (&$returned): void { $returned = true; });
            $channel->confirm_select();
            $publishedAt = time();
            $context += [
                'queue' => $route['name'] . match ($kind) {'retry' => '.retry.' . $tier, 'dead' => '.dead', default => ''},
                'routing_key' => $key, 'published_at' => Jobs::timestamp($publishedAt), 'dispatch_kind' => $kind,
            ];
            $message = new AMQPMessage(json_encode($body, JSON_THROW_ON_ERROR), [
                'content_type' => 'application/json', 'delivery_mode' => AMQPMessage::DELIVERY_MODE_PERSISTENT,
                'message_id' => $context['job_id'] ?? '', 'correlation_id' => $context['correlation_id'] ?? '',
                'timestamp' => $publishedAt,
            ]);
            try {
                $channel->basic_publish($message, $exchange, $key, true);
                $channel->wait_for_pending_acks_returns(10.0);
            } catch (Throwable $failure) {
                $this->logger->error('publication_outcome_unknown', $context + ['type' => $failure::class]);
                throw $failure;
            }
            if ($returned || $nacked || !$acked) {
                throw new RuntimeException($returned ? 'unroutable_message' : 'missing_positive_confirm');
            }
            $result = $context + ['outcome' => 'confirmed_and_routed'];
            $this->logger->info(match ($kind) {'retry' => 'job_retry_published', 'dead' => 'job_dead_lettered',
                default => 'job_published'}, $result);
            return $result;
        });
    }

    public function consume(string $entrypoint): void
    {
        if (getenv('ESTATEWATCH_FIXTURES') !== '1' && getenv('ESTATEWATCH_QUEUE_LIVE') !== '1') {
            throw new InvalidArgumentException('set ESTATEWATCH_QUEUE_LIVE=1 to allow reviewed live queue work');
        }
        $grace = self::setting('ESTATEWATCH_SHUTDOWN_SECONDS', 45, 1, 300);
        $limit = self::setting('ESTATEWATCH_BROKER_RECONNECTS', 8, 0, 30);
        $stopping = null;
        pcntl_async_signals(true);
        foreach ([SIGINT, SIGTERM] as $signal) {
            pcntl_signal($signal, static function () use (&$stopping, $grace): void {
                $stopping ??= microtime(true) + $grace;
            });
        }
        $deadline = static function () use (&$stopping): ?float { return $stopping; };
        for ($failures = 0; $stopping === null;) {
            $opened = microtime(true);
            try {
                $this->session(fn(AMQPChannel $channel) => $this->serve($channel, $entrypoint, $deadline));
                break;
            } catch (Throwable $failure) {
                if ($stopping !== null) {
                    break;
                }
                if ($failure instanceof InvalidArgumentException
                    || ($failure instanceof AMQPProtocolException && !in_array($failure->getCode(), [320, 541], true))
                    || preg_match('/ACCESS_REFUSED|authentication|NOT_ALLOWED/i', $failure->getMessage())) {
                    throw $failure;
                }
                if (microtime(true) - $opened > 30) {
                    $failures = 0;
                }
                if (++$failures > $limit) {
                    throw $failure;
                }
                $milliseconds = min(8000, 250 * 2 ** ($failures - 1)) + random_int(0, 250);
                $this->logger->warning('broker_reconnecting', ['attempt' => $failures, 'delay_ms' => $milliseconds, 'type' => $failure::class]);
                usleep($milliseconds * 1000);
            }
        }
        $this->logger->info('worker_shutdown');
    }

    private function serve(AMQPChannel $channel, string $entrypoint, callable $stopping): void
    {
        $route = $this->policy->topology['queues']['php'];
        $consumer = 'php-' . gethostname() . '-' . getmypid();
        $channel->basic_qos(0, 1, false);
        $channel->setBodySizeLimit(Jobs::MAX_BYTES);
        $pending = $child = $output = null;
        $wake = 0;
        $receivedAt = 0.0;
        $channel->basic_consume($route['name'], $consumer, false, false, false, false,
            static function (AMQPMessage $message) use (&$pending, &$receivedAt): void {
                $pending = $message;
                $receivedAt = microtime(true);
            });
        $this->logger->info('worker_ready', ['queue' => $route['name'], 'consumer_id' => $consumer, 'prefetch' => 1]);
        try {
            while ($channel->is_consuming()) {
                $deadline = $stopping();
                if ($deadline !== null && ($child === null || microtime(true) >= $deadline)) {
                    return;
                }
                if ($child !== null && !($status = proc_get_status($child))['running']) {
                    proc_close($child);
                    $child = null;
                    rewind($output);
                    $result = json_decode(stream_get_contents($output), true);
                    fclose($output);
                    $output = null;
                    if ($status['exitcode'] !== 0 || !is_array($result)) {
                        throw new RuntimeException('delivery_unsettled');
                    }
                    if ($result['action'] === 'wait') {
                        $wake = microtime(true) + 1;
                        $this->logger->info('job_deferred', $result);
                    } else {
                        $channel->basic_ack($pending->getDeliveryTag());
                        $this->logger->info('job_ack_sent', $result);
                        $pending = null;
                        if ($stopping() !== null) {
                            return;
                        }
                    }
                }
                if ($pending !== null && $child === null && $stopping() === null && microtime(true) >= $wake) {
                    $published = $pending->has('timestamp') ? $pending->get('timestamp') : null;
                    $published = is_int($published) && $published >= 0 && $published <= 253402300799 ? $published : null;
                    $now = $receivedAt;
                    $headers = $pending->has('application_headers') ? $pending->get('application_headers')->getNativeData() : [];
                    $input = [
                        'body' => base64_encode($pending->getBody()), 'size' => $pending->getBodySize(),
                        'context' => [
                            'routing_key' => $pending->getRoutingKey(), 'queue' => $route['name'], 'consumer_id' => $consumer,
                            'redelivered' => (bool) $pending->isRedelivered(), 'consumed_at' => Jobs::timestamp($now),
                            'published_at' => $published === null ? null : Jobs::timestamp($published),
                            'queue_wait_ms' => $published === null ? null : max(0, (int) round(($now - $published) * 1000)),
                            'x_death' => self::deathCount($headers),
                        ],
                    ];
                    $output = tmpfile();
                    $child = proc_open([PHP_BINARY, $entrypoint, 'work-delivery'],
                        [0 => ['pipe', 'r'], 1 => $output, 2 => STDERR], $pipes);
                    if (!is_resource($child)) {
                        throw new RuntimeException('delivery_process_start_failed');
                    }
                    fwrite($pipes[0], json_encode($input, JSON_THROW_ON_ERROR));
                    fclose($pipes[0]);
                }
                try {
                    $channel->wait(null, false, $child === null && $pending === null ? 1.0 : 0.2);
                } catch (AMQPTimeoutException) {
                    // Continue polling signals, child status and AMQP frames in the connection owner.
                }
            }
            throw new RuntimeException('consumer_cancelled');
        } finally {
            if (is_resource($child)) {
                $this->logger->warning('worker_left_unsettled_delivery');
                proc_terminate($child, SIGTERM);
                $until = microtime(true) + 2;
                while (proc_get_status($child)['running'] && microtime(true) < $until) {
                    usleep(50_000);
                }
                if (proc_get_status($child)['running']) {
                    proc_terminate($child, SIGKILL);
                }
                proc_close($child);
            }
            if (is_resource($output)) {
                fclose($output);
            }
        }
    }

    private static function deathCount(array $headers): array
    {
        $entries = is_array($headers['x-death'] ?? null) ? array_slice($headers['x-death'], 0, 8) : [];
        $counts = [];
        foreach ($entries as $entry) {
            if (is_array($entry) && is_int($entry['count'] ?? null) && $entry['count'] > 0
                && in_array($entry['reason'] ?? null, ['expired', 'rejected', 'maxlen', 'delivery_limit'], true)) {
                $counts[] = ['reason' => $entry['reason'], 'count' => $entry['count']];
            }
        }
        return $counts;
    }

    private static function setting(string $name, int $default, int $min, int $max): int
    {
        $value = getenv($name);
        $parsed = filter_var($value === false || $value === '' ? $default : $value, FILTER_VALIDATE_INT,
            ['options' => ['min_range' => $min, 'max_range' => $max]]);
        if ($parsed === false) {
            throw new InvalidArgumentException('invalid_' . strtolower($name));
        }
        return $parsed;
    }
}
