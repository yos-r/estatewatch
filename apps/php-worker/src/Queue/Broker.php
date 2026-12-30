<?php

declare(strict_types=1);

namespace EstateWatch\Queue;

use DateTimeImmutable;
use InvalidArgumentException;
use PhpAmqpLib\Channel\AMQPChannel;
use PhpAmqpLib\Connection\AMQPStreamConnection;
use PhpAmqpLib\Exception\AMQPTimeoutException;
use PhpAmqpLib\Message\AMQPMessage;
use Psr\Log\LoggerInterface;
use RuntimeException;
use Throwable;

final class Broker
{
    private array $topology;

    public function __construct(string $root, private readonly LoggerInterface $logger)
    {
        $this->topology = json_decode(file_get_contents($root . '/shared/source-configs/queue-topology.json'),
            true, flags: JSON_THROW_ON_ERROR);
    }

    private function session(callable $use): mixed
    {
        $connection = $channel = null;
        try {
            $heartbeat = filter_var(getenv('RABBITMQ_HEARTBEAT') ?: '900', FILTER_VALIDATE_INT,
                ['options' => ['min_range' => 1, 'max_range' => 3600]]);
            $port = filter_var(getenv('RABBITMQ_PORT') ?: '5672', FILTER_VALIDATE_INT,
                ['options' => ['min_range' => 1, 'max_range' => 65535]]);
            if ($heartbeat === false || $port === false) {
                throw new InvalidArgumentException('invalid_broker_settings');
            }
            $connection = new AMQPStreamConnection(
                getenv('RABBITMQ_HOST') ?: 'rabbitmq', $port,
                getenv('RABBITMQ_USER') ?: 'estatewatch', getenv('RABBITMQ_PASSWORD') ?: 'estatewatch-queue-local',
                getenv('RABBITMQ_VHOST') ?: 'estatewatch',
                connection_timeout: 5.0, read_write_timeout: max(15, 2 * $heartbeat),
                keepalive: true, heartbeat: $heartbeat, channel_rpc_timeout: 10.0,
            );
            $channel = $connection->channel();
            $channel->exchange_declare($this->topology['exchange'], 'direct', false, true, false);
            foreach ($this->topology['queues'] as $queue) {
                $channel->queue_declare($queue['name'], false, true, false, false);
                $channel->queue_bind($queue['name'], $this->topology['exchange'], $queue['routing_key']);
            }
            return $use($channel);
        } catch (Throwable $failure) {
            $this->logger->error('broker_operation_failed', ['type' => $failure::class, 'connected' => $connection !== null]);
            throw $failure;
        } finally {
            foreach ([$channel, $connection] as $resource) {
                try {
                    $resource?->close();
                } catch (Throwable $failure) {
                    $this->logger->warning('broker_cleanup_failed', ['type' => $failure::class]);
                }
            }
        }
    }

    public function publish(Jobs $jobs, object $job): array
    {
        $jobs->validate($job);
        return $this->session(function (AMQPChannel $channel) use ($job): array {
            $route = $this->topology['queues'][$job->worker_language];
            $acked = $nacked = $returned = false;
            $channel->set_ack_handler(static function () use (&$acked): void { $acked = true; });
            $channel->set_nack_handler(static function () use (&$nacked): void { $nacked = true; });
            $channel->set_return_listener(static function () use (&$returned): void { $returned = true; });
            $channel->confirm_select();
            $publishedAt = time();
            $context = [
                'job_id' => $job->job_id, 'correlation_id' => $job->correlation_id, 'source_code' => $job->source_code,
                'queue' => $route['name'], 'routing_key' => $route['routing_key'],
                'published_at' => Jobs::timestamp($publishedAt),
            ];
            try {
                $message = new AMQPMessage(json_encode($job, JSON_THROW_ON_ERROR), [
                    'content_type' => 'application/json', 'delivery_mode' => AMQPMessage::DELIVERY_MODE_PERSISTENT,
                    'message_id' => $job->job_id, 'correlation_id' => $job->correlation_id, 'timestamp' => $publishedAt,
                ]);
                $channel->basic_publish($message, $this->topology['exchange'], $route['routing_key'], true);
                $channel->wait_for_pending_acks_returns(10.0);
            } catch (Throwable $failure) {
                $this->logger->error('publication_outcome_unknown', $context + ['type' => $failure::class]);
                throw $failure;
            }
            if ($returned || $nacked || !$acked) {
                $reason = $returned ? 'unroutable_message' : ($nacked ? 'broker_nacked_message' : 'missing_publisher_confirm');
                $this->logger->error('publication_failed', $context + ['outcome' => $reason]);
                throw new RuntimeException($reason);
            }
            $result = $context + ['outcome' => 'confirmed_and_routed'];
            $this->logger->info('job_published', $result);
            return $result;
        });
    }

    public function consume(Jobs $jobs, callable $execute): void
    {
        if (getenv('ESTATEWATCH_FIXTURES') !== '1' && getenv('ESTATEWATCH_QUEUE_LIVE') !== '1') {
            throw new InvalidArgumentException('set ESTATEWATCH_QUEUE_LIVE=1 to allow reviewed live queue work');
        }
        $this->session(function (AMQPChannel $channel) use ($jobs, $execute): void {
            $route = $this->topology['queues']['php'];
            $consumer = 'php-' . gethostname() . '-' . getmypid();
            $channel->basic_qos(0, 1, false);
            $channel->setBodySizeLimit(Jobs::MAX_BYTES);
            $channel->basic_consume($route['name'], $consumer, false, false, false, false,
                function (AMQPMessage $message) use ($jobs, $execute, $route, $consumer, $channel): void {
                    $context = [
                        'queue' => $route['name'], 'routing_key' => $route['routing_key'], 'consumer_id' => $consumer,
                        'redelivered' => (bool) $message->isRedelivered(),
                    ];
                    $tag = $message->getDeliveryTag();
                    $started = microtime(true);
                    try {
                        if ($message->getBodySize() > Jobs::MAX_BYTES) {
                            throw new InvalidArgumentException('message_too_large');
                        }
                        $job = $jobs->decode($message->getBody());
                        if ($job->worker_language !== 'php' || $message->getRoutingKey() !== $route['routing_key']) {
                            throw new InvalidArgumentException('delivery_route_mismatch');
                        }
                        $source = $jobs->validate($job);
                        $publishedAt = $message->has('timestamp') ? $message->get('timestamp') : null;
                        if (!is_int($publishedAt) || $publishedAt < 0 || $publishedAt > 253402300799) {
                            $publishedAt = null;
                        }
                        $context += [
                            'job_id' => $job->job_id, 'correlation_id' => $job->correlation_id, 'source_code' => $job->source_code,
                            'run_id' => bin2hex(random_bytes(16)), 'attempt' => $job->attempt,
                            'requested_at' => $job->requested_at, 'consumed_at' => Jobs::timestamp($started),
                            'published_at' => $publishedAt === null ? null : Jobs::timestamp($publishedAt),
                            'queue_wait_ms' => $publishedAt === null ? null : max(0, (int) round(($started - $publishedAt) * 1000)),
                        ];
                        Jobs::record($job);
                    } catch (InvalidArgumentException $failure) {
                        $this->logger->warning('job_rejected', $context + ['reason' => $failure->getMessage()]);
                        $channel->basic_reject($tag, false);
                        return;
                    } catch (Throwable $failure) {
                        $this->failDelivery($channel, $tag, $context, $failure);
                        return;
                    }
                    $clock = hrtime(true);
                    try {
                        $result = $execute($source, $job->limits->max_pages, $job->limits->max_listings, $context);
                    } catch (Throwable $failure) {
                        $this->failDelivery($channel, $tag, $context, $failure);
                        return;
                    }
                    $timings = [
                        'outcome' => $result['status'], 'failure_category' => $result['failure_category'],
                        'execution_ms' => (int) round((hrtime(true) - $clock) / 1e6),
                        'end_to_end_ms' => max(0, (int) round((microtime(true) - (float) (new DateTimeImmutable($job->requested_at))->format('U.u')) * 1000)),
                    ];
                    if (in_array($result['failure_category'], ['database_failure', 'unexpected_failure'], true)) {
                        $this->logger->error('job_processing_failed', $context + $timings + ['settlement' => 'nack_without_requeue']);
                        $channel->basic_nack($tag, false, false);
                        return;
                    }
                    $channel->basic_ack($tag);
                    $this->logger->info('job_ack_sent', $context + $timings);
                });
            $this->logger->info('worker_ready', ['queue' => $route['name'], 'consumer_id' => $consumer, 'prefetch' => 1]);
            $stopping = false;
            if (function_exists('pcntl_async_signals')) {
                pcntl_async_signals(true);
                pcntl_signal(SIGINT, static function () use (&$stopping): void { $stopping = true; });
                pcntl_signal(SIGTERM, static function () use (&$stopping): void { $stopping = true; });
            }
            while (!$stopping && $channel->is_consuming()) {
                try {
                    $channel->wait(null, false, 1.0);
                } catch (AMQPTimeoutException) {
                    // Poll the shutdown flag between deliveries.
                }
            }
        });
    }

    private function failDelivery(AMQPChannel $channel, int $tag, array $context, Throwable $failure): void
    {
        $this->logger->error('job_processing_failed', $context + ['type' => $failure::class, 'outcome' => 'nack_without_requeue']);
        $channel->basic_nack($tag, false, false);
    }
}
