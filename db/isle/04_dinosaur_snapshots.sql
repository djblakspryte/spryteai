CREATE TABLE IF NOT EXISTS spryte_dinosaur_snapshots (
    server_id VARCHAR(64) NOT NULL,
    steam_id VARCHAR(17) NOT NULL,
    life_id BIGINT UNSIGNED NOT NULL,
    species VARCHAR(128) NOT NULL,
    growth DOUBLE NOT NULL,
    observed_at DATETIME(3) NOT NULL,
    stored_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    telemetry_json LONGTEXT NOT NULL CHECK (JSON_VALID(telemetry_json)),
    PRIMARY KEY (server_id, steam_id, life_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
