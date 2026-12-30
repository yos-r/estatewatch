<?php

declare(strict_types=1);

use EstateWatch\Persistence\Database;
use EstateWatch\Queue\{Broker, Jobs, Lifecycle, Operations, Policy};
use Psr\Log\NullLogger;

require dirname(__DIR__) . '/vendor/autoload.php';
if (getenv('ESTATEWATCH_FIXTURES') !== '1') {
    throw new RuntimeException('Run this only in the disposable fixture project.');
}
$root = dirname(__DIR__, 3);
$sources = array_column(json_decode(file_get_contents($root . '/shared/source-configs/sources.json'),
    true, flags: JSON_THROW_ON_ERROR), null, 'code');
$sources = ['mubawab' => $sources['mubawab']];
$logger = new NullLogger();
$operations = new Operations(new Lifecycle(Database::connect(), new Policy($root), $logger),
    new Jobs($root, $sources), new Broker($root, $logger), $logger);
echo json_encode($operations->schedule($sources, new DateTimeImmutable($argv[1]), false), JSON_THROW_ON_ERROR);
