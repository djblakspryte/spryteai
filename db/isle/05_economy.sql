-- Isle economy tables belong in the SpryteBridge MariaDB database.
-- Run once as a DBA. This does not alter SpryteAI's PostgreSQL/PokeCreds tables.
--
-- After applying, grant the bot account access only to these economy tables:
-- GRANT SELECT, INSERT, UPDATE ON `YOUR_DATABASE_NAME`.`spryte_isle_wallets` TO 'YOUR_BOT_USER'@'YOUR_BOT_HOST';
-- GRANT SELECT, INSERT ON `YOUR_DATABASE_NAME`.`spryte_isle_ledger` TO 'YOUR_BOT_USER'@'YOUR_BOT_HOST';
-- GRANT SELECT, INSERT, UPDATE ON `YOUR_DATABASE_NAME`.`spryte_isle_daily_claims` TO 'YOUR_BOT_USER'@'YOUR_BOT_HOST';
-- GRANT SELECT ON `YOUR_DATABASE_NAME`.`spryte_isle_grow_catalog` TO 'YOUR_BOT_USER'@'YOUR_BOT_HOST';
-- GRANT SELECT, INSERT ON `YOUR_DATABASE_NAME`.`spryte_isle_grow_purchases` TO 'YOUR_BOT_USER'@'YOUR_BOT_HOST';\n-- GRANT SELECT, INSERT ON `YOUR_DATABASE_NAME`.`spryte_isle_grow_redemptions` TO 'YOUR_BOT_USER'@'YOUR_BOT_HOST';\n-- GRANT SELECT, UPDATE ON `YOUR_DATABASE_NAME`.`spryte_isle_grow_redemptions` TO 'YOUR_BRIDGE_USER'@'YOUR_BRIDGE_HOST';
-- The bot also needs SELECT on spryte_discord_links and the existing SpryteBridge telemetry tables.
--
-- Catalog prices are intentionally not seeded here. Add rows only after the
-- approved species tiers and prices have been finalized for this server.

CREATE TABLE IF NOT EXISTS spryte_isle_wallets (
    server_id VARCHAR(64) NOT NULL,
    steam_id CHAR(17) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    credits BIGINT UNSIGNED NOT NULL DEFAULT 0,
    lifetime_earned BIGINT UNSIGNED NOT NULL DEFAULT 0,
    lifetime_spent BIGINT UNSIGNED NOT NULL DEFAULT 0,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
        ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (server_id, steam_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS spryte_isle_ledger (
    entry_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    server_id VARCHAR(64) NOT NULL,
    steam_id CHAR(17) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    amount BIGINT NOT NULL,
    balance_after BIGINT UNSIGNED NOT NULL,
    entry_type VARCHAR(32) NOT NULL,
    reference_id VARCHAR(128) NULL,
    interaction_id BIGINT UNSIGNED NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (entry_id),
    UNIQUE KEY uq_spryte_isle_ledger_interaction (interaction_id),
    KEY idx_spryte_isle_ledger_player (server_id, steam_id, entry_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS spryte_isle_daily_claims (
    server_id VARCHAR(64) NOT NULL,
    steam_id CHAR(17) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    claimed_at DATETIME(3) NULL,
    PRIMARY KEY (server_id, steam_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS spryte_isle_grow_catalog (
    server_id VARCHAR(64) NOT NULL,
    species VARCHAR(128) NOT NULL,
    tier VARCHAR(32) NOT NULL,
    price BIGINT UNSIGNED NOT NULL,
    enabled TINYINT(1) NOT NULL DEFAULT 1,
    updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
        ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (server_id, species),
    KEY idx_spryte_isle_grow_catalog_store (server_id, enabled, tier, price)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS spryte_isle_grow_purchases (
    purchase_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    server_id VARCHAR(64) NOT NULL,
    steam_id CHAR(17) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    discord_id BIGINT UNSIGNED NOT NULL,
    species VARCHAR(128) NOT NULL,
    tier VARCHAR(32) NOT NULL,
    price BIGINT UNSIGNED NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'available',
    interaction_id BIGINT UNSIGNED NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (purchase_id),
    UNIQUE KEY uq_spryte_isle_purchase_interaction (interaction_id),
    KEY idx_spryte_isle_purchase_player (server_id, steam_id, purchase_id),
    KEY idx_spryte_isle_purchase_pending (server_id, status, purchase_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS spryte_isle_grow_redemptions (
    redemption_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    purchase_id BIGINT UNSIGNED NOT NULL,
    server_id VARCHAR(64) NOT NULL,
    steam_id CHAR(17) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'pending',
    requested_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    processed_at DATETIME(3) NULL,
    PRIMARY KEY (redemption_id),
    UNIQUE KEY uq_spryte_isle_redemption_purchase (purchase_id),
    KEY idx_spryte_isle_redemption_queue (server_id, status, redemption_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
