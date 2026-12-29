CREATE TABLE IF NOT EXISTS sources (
    code VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    display_name VARCHAR(100) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS listings (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    source_code VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    identity_key VARCHAR(220) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
    external_id VARCHAR(200),
    reference VARCHAR(200),
    url VARCHAR(2048) NOT NULL,
    title VARCHAR(500) NOT NULL,
    amount DECIMAL(16,3),
    currency CHAR(3) NOT NULL,
    content_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    first_seen_at DATETIME(6) NOT NULL,
    last_seen_at DATETIME(6) NOT NULL,
    record JSON NOT NULL,
    UNIQUE KEY listing_source_identity (source_code, identity_key),
    INDEX listings_last_seen (last_seen_at),
    FOREIGN KEY (source_code) REFERENCES sources(code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS listing_snapshots (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    listing_id BIGINT UNSIGNED NOT NULL,
    seen_at DATETIME(6) NOT NULL,
    content_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    amount DECIMAL(16,3),
    record JSON NOT NULL,
    INDEX snapshots_listing (listing_id, id),
    FOREIGN KEY (listing_id) REFERENCES listings(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS scrape_runs (
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    source_code VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6) NOT NULL,
    status ENUM('success', 'partial', 'failed', 'blocked') NOT NULL,
    metrics JSON NOT NULL,
    INDEX runs_source_time (source_code, started_at),
    FOREIGN KEY (source_code) REFERENCES sources(code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
