CREATE TABLE IF NOT EXISTS scrape_jobs (
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    correlation_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    source_code VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    worker_language ENUM('php', 'python') NOT NULL,
    requested_at DATETIME(6) NOT NULL,
    first_consumed_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    command JSON NOT NULL,
    INDEX jobs_consumed (first_consumed_at),
    FOREIGN KEY (source_code) REFERENCES sources(code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
