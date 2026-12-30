<?php

declare(strict_types=1);

namespace EstateWatch\Persistence;

use PDO;

final class Database
{
    public static function connect(): PDO
    {
        $host = getenv('DB_HOST') ?: '127.0.0.1';
        $port = getenv('DB_PORT') ?: '3306';
        $name = getenv('DB_NAME') ?: 'estatewatch';
        $database = new PDO(
            "mysql:host={$host};port={$port};dbname={$name};charset=utf8mb4",
            getenv('DB_USER') ?: 'estatewatch',
            getenv('DB_PASSWORD') ?: 'estatewatch-local',
            [PDO::ATTR_EMULATE_PREPARES => false, PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
                PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC, PDO::ATTR_TIMEOUT => 5]
        );
        $database->exec("SET time_zone = '+00:00', SESSION innodb_lock_wait_timeout = 5");
        return $database;
    }
}
