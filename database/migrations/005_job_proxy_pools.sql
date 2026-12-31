CREATE TABLE IF NOT EXISTS proxy_pool_cursors (
    pool_id VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    next_position BIGINT UNSIGNED NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS job_proxy_positions (
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    route_position BIGINT UNSIGNED NOT NULL,
    FOREIGN KEY (job_id) REFERENCES scrape_jobs(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- procedure
CREATE PROCEDURE IF NOT EXISTS ew_proxy_route(IN job CHAR(36), IN pool VARCHAR(40), IN route_count INT)
BEGIN
    DECLARE selected_position BIGINT UNSIGNED;
    DECLARE registered_pool VARCHAR(40);
    DECLARE EXIT HANDLER FOR SQLEXCEPTION BEGIN ROLLBACK; RESIGNAL; END;
    START TRANSACTION;
    SELECT command->>'$.proxy_pool' INTO registered_pool FROM scrape_jobs WHERE id = job FOR UPDATE;
    IF registered_pool IS NULL OR BINARY registered_pool <> BINARY pool OR route_count NOT BETWEEN 2 AND 8 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'invalid_job_proxy_pool';
    END IF;
    SELECT MAX(route_position) INTO selected_position FROM job_proxy_positions WHERE job_id = job;
    IF selected_position IS NULL THEN
        INSERT INTO proxy_pool_cursors (pool_id, next_position) VALUES (pool, 1)
            ON DUPLICATE KEY UPDATE next_position = next_position + 1;
        SELECT next_position - 1 INTO selected_position FROM proxy_pool_cursors WHERE pool_id = pool;
        INSERT INTO job_proxy_positions (job_id, route_position) VALUES (job, selected_position);
    END IF;
    COMMIT;
    SELECT MOD(selected_position, route_count) AS route_index;
END;
