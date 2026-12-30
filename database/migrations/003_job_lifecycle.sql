CREATE TABLE IF NOT EXISTS scrape_job_state (
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    state ENUM('created','queued','running','retry_scheduled','succeeded','partial','blocked','dead_lettered') NOT NULL,
    attempt TINYINT UNSIGNED NOT NULL DEFAULT 1 CHECK (attempt BETWEEN 1 AND 4),
    max_attempts TINYINT UNSIGNED NOT NULL DEFAULT 4 CHECK (max_attempts BETWEEN 1 AND 4),
    occurrence VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL UNIQUE,
    parent_job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    scheduled_at DATETIME(6) NULL,
    published_at DATETIME(6) NULL,
    consumed_at DATETIME(6) NULL,
    started_at DATETIME(6) NULL,
    finished_at DATETIME(6) NULL,
    next_at DATETIME(6) NULL,
    category VARCHAR(64) NULL,
    dispatch ENUM('main','retry','dead') NULL,
    tier_ms INT UNSIGNED NULL,
    INDEX recover_jobs (state, next_at),
    INDEX pending_dispatch (dispatch, next_at),
    FOREIGN KEY (job_id) REFERENCES scrape_jobs(id),
    FOREIGN KEY (parent_job_id) REFERENCES scrape_jobs(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS scrape_job_attempts (
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    attempt TINYINT UNSIGNED NOT NULL,
    run_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    worker_id VARCHAR(128) NOT NULL,
    started_at DATETIME(6) NOT NULL,
    finished_at DATETIME(6) NULL,
    retry_not_before DATETIME(6) NULL,
    outcome ENUM('running','success','partial','blocked','failed','interrupted') NOT NULL,
    category VARCHAR(64) NULL,
    PRIMARY KEY (job_id, attempt),
    FOREIGN KEY (job_id) REFERENCES scrape_job_state(job_id)
) ENGINE=InnoDB;

-- procedure
CREATE PROCEDURE IF NOT EXISTS ew_claim(IN job CHAR(36), IN delivery INT, IN token CHAR(32), IN worker VARCHAR(128))
BEGIN
    DECLARE current_state VARCHAR(24);
    DECLARE current_attempt INT;
    DECLARE eligible DATETIME(6);
    DECLARE lock_name VARCHAR(64);
    DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
    START TRANSACTION;
    SELECT CONCAT('estatewatch:source:', source_code) INTO lock_name FROM scrape_jobs WHERE id = job;
    IF COALESCE(IS_USED_LOCK(lock_name), 0) <> CONNECTION_ID() THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'source_lock_required';
    END IF;
    SELECT state, attempt, next_at INTO current_state, current_attempt, eligible
        FROM scrape_job_state WHERE job_id = job FOR UPDATE;
    IF current_state = 'running' THEN
        SELECT 'recover' AS action, current_attempt AS attempt, run_id FROM scrape_job_attempts
            WHERE job_id = job AND attempt = current_attempt;
    ELSEIF current_state IN ('created','queued','retry_scheduled') AND delivery = current_attempt THEN
        IF eligible > UTC_TIMESTAMP(6) THEN
            SELECT 'wait' AS action;
        ELSE
            UPDATE scrape_job_state SET state = 'running', dispatch = NULL, tier_ms = NULL, next_at = NULL,
                consumed_at = COALESCE(consumed_at, UTC_TIMESTAMP(6)), started_at = COALESCE(started_at, UTC_TIMESTAMP(6))
                WHERE job_id = job;
            INSERT INTO scrape_job_attempts (job_id, attempt, run_id, worker_id, started_at, outcome)
                VALUES (job, current_attempt, token, worker, UTC_TIMESTAMP(6), 'running');
            SELECT 'execute' AS action, current_attempt AS attempt, token AS run_id;
        END IF;
    ELSE
        SELECT 'duplicate' AS action;
    END IF;
    COMMIT;
END;

-- procedure
CREATE PROCEDURE IF NOT EXISTS ew_finish(
    IN job CHAR(36), IN token CHAR(32), IN result VARCHAR(24), IN reason VARCHAR(64),
    IN delay_ms BIGINT UNSIGNED, IN retry_tier INT UNSIGNED
)
BEGIN
    DECLARE current_attempt INT;
    DECLARE maximum INT;
    DECLARE next_state VARCHAR(24);
    DECLARE lock_name VARCHAR(64);
    DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
    START TRANSACTION;
    SELECT CONCAT('estatewatch:source:', source_code) INTO lock_name FROM scrape_jobs WHERE id = job;
    IF COALESCE(IS_USED_LOCK(lock_name), 0) <> CONNECTION_ID() THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'source_lock_required';
    END IF;
    IF result IS NULL OR result NOT IN ('success','partial','blocked','failed','interrupted') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_attempt_outcome';
    END IF;
    SELECT attempt, max_attempts INTO current_attempt, maximum FROM scrape_job_state
        WHERE job_id = job AND state = 'running' FOR UPDATE;
    UPDATE scrape_job_attempts SET finished_at = UTC_TIMESTAMP(6), outcome = result, category = reason
        WHERE job_id = job AND attempt = current_attempt AND run_id = token AND outcome = 'running';
    IF ROW_COUNT() <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_attempt_transition';
    END IF;
    IF result IN ('failed','interrupted') AND delay_ms IS NOT NULL AND current_attempt < maximum THEN
        SET next_state = 'retry_scheduled';
        UPDATE scrape_job_state SET state = next_state, attempt = current_attempt + 1,
            next_at = TIMESTAMPADD(MICROSECOND, delay_ms * 1000, UTC_TIMESTAMP(6)),
            category = reason, dispatch = IF(retry_tier IS NULL, 'main', 'retry'), tier_ms = retry_tier
            WHERE job_id = job;
    ELSE
        SET next_state = CASE result WHEN 'success' THEN 'succeeded' WHEN 'partial' THEN 'partial'
            WHEN 'blocked' THEN 'blocked' ELSE 'dead_lettered' END;
        UPDATE scrape_job_state SET state = next_state, finished_at = UTC_TIMESTAMP(6), category = reason,
            dispatch = IF(next_state = 'dead_lettered', 'dead', NULL) WHERE job_id = job;
    END IF;
    COMMIT;
    SELECT next_state AS state;
END;
