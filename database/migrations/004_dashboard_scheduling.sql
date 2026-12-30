CREATE TABLE IF NOT EXISTS source_schedule_overrides (
    source_code VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    enabled BOOLEAN NOT NULL,
    cron VARCHAR(160) NOT NULL,
    max_pages INT UNSIGNED NOT NULL,
    max_listings INT UNSIGNED NOT NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    FOREIGN KEY (source_code) REFERENCES sources(code)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS scheduler_observations (
    occurrence VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    source_code VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    outcome VARCHAR(40) NOT NULL,
    observed_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    INDEX scheduler_source_time (source_code, observed_at),
    FOREIGN KEY (source_code) REFERENCES sources(code)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS scheduler_status (
    id TINYINT UNSIGNED PRIMARY KEY,
    observed_at DATETIME(6) NOT NULL,
    mode ENUM('disabled','live','fixture') NOT NULL
) ENGINE=InnoDB;
