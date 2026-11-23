-- Run once as DBA in the SpryteBridge database.
CREATE TABLE IF NOT EXISTS spryte_discord_links (
    discord_id BIGINT UNSIGNED NOT NULL PRIMARY KEY,
    steam_id CHAR(17) CHARACTER SET ascii COLLATE ascii_bin NOT NULL UNIQUE,
    linked_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS spryte_discord_link_requests (
    discord_id BIGINT UNSIGNED NOT NULL PRIMARY KEY,
    state_hash BINARY(32) NOT NULL UNIQUE,
    expires_at DATETIME NOT NULL,
    steam_id CHAR(17) CHARACTER SET ascii COLLATE ascii_bin NULL,
    code_hash BINARY(32) NULL
) ENGINE=InnoDB;

-- Grant the bot SELECT, INSERT, UPDATE, DELETE on both new tables.
-- Retain SELECT-only access to the existing spryte_v2_* telemetry tables.
-- Give the web service its own DB user, with SELECT and UPDATE on
-- spryte_discord_link_requests only. It cannot read telemetry or create links.

-- Replace the database, user and client-host placeholders before use:
-- GRANT SELECT, INSERT, UPDATE, DELETE ON `YOUR_DATABASE_NAME`.`spryte_discord_links` TO 'YOUR_BOT_USER'@'YOUR_BOT_HOST';
-- GRANT SELECT, INSERT, UPDATE, DELETE ON `YOUR_DATABASE_NAME`.`spryte_discord_link_requests` TO 'YOUR_BOT_USER'@'YOUR_BOT_HOST';
-- GRANT SELECT, UPDATE (steam_id, code_hash) ON `YOUR_DATABASE_NAME`.`spryte_discord_link_requests` TO 'YOUR_CALLBACK_USER'@'YOUR_CALLBACK_HOST';
