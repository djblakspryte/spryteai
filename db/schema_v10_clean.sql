-- SpryteAI clean pre-release schema v8
-- DESTRUCTIVE bootstrap for a fresh database. No legacy data migration is performed.


CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS botconfig (
    blacklist BIGINT[],
    first_run BOOLEAN DEFAULT FALSE,
    creator BIGINT,
    description TEXT DEFAULT 'Powered by SpryteAI'
);

CREATE TABLE IF NOT EXISTS serverconfig (
    "ServerID" BIGINT PRIMARY KEY,
    prefix TEXT NOT NULL DEFAULT '!',
    first_run SMALLINT DEFAULT 0,
    "Min_Bet" BIGINT DEFAULT 5,
    "Mid_Bet" BIGINT DEFAULT 7,
    "Max_Bet" BIGINT DEFAULT 10,
    "ContributorRole" BIGINT DEFAULT 0,
    "ModRole" BIGINT DEFAULT 0,
    "AdminRole" BIGINT DEFAULT 0,
    welcome_chan_id BIGINT DEFAULT 0,
    leave_chan_id BIGINT DEFAULT 0,
    exp_mult SMALLINT DEFAULT 1,
    exp_cooldown INTEGER DEFAULT 60,
    slot_channels BIGINT[],
    "ServerName" TEXT,
    levelup_bool SMALLINT DEFAULT 1,
    embed_footer TEXT DEFAULT 'Powered by SpryteAI',
    "paymentBool" BOOLEAN DEFAULT TRUE,
    log_chan_id BIGINT,
    report_chan_id BIGINT,
    infrac_chan_id BIGINT,
    invitemsg_bool SMALLINT,
    owner BIGINT[]
);

CREATE TABLE IF NOT EXISTS users (
    "UserID" BIGINT NOT NULL,
    "ServerID" BIGINT NOT NULL,
    "UserName" TEXT,
    "Experience" BIGINT DEFAULT 0,
    "ExpLevel" BIGINT DEFAULT 1,
    "Reputation" BIGINT DEFAULT 0,
    "ServRank" BIGINT DEFAULT 999999,
    "Warnings" SMALLINT DEFAULT 0,
    "Infractions" SMALLINT DEFAULT 0,
    "Credits" BIGINT DEFAULT 0,
    "TimesReceived" SMALLINT DEFAULT 0,
    "TimesTransferred" SMALLINT DEFAULT 0,
    "InviteCode" TEXT,
    "LastMessage" BIGINT,
    "PokeLastMessage" BIGINT,
    "LastClaimed" BIGINT DEFAULT 158000,
    "LastReceived" BIGINT DEFAULT 158000,
    "LastTransferred" BIGINT DEFAULT 158000,
    "Bot" BOOLEAN,
    "Claimed" SMALLINT DEFAULT 0,
    "Invites" INTEGER DEFAULT 0,
    "Joined" BIGINT,
    "UserNames" TEXT[],
    "NickNames" TEXT[],
    "steamID" BIGINT,
    PRIMARY KEY ("ServerID", "UserID")
);

ALTER TABLE users ADD COLUMN IF NOT EXISTS "PokeLastMessage" BIGINT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS "total_pokemon" INTEGER DEFAULT 0;
ALTER TABLE users ADD COLUMN IF NOT EXISTS "pokedex" TEXT[][];
ALTER TABLE users ADD COLUMN IF NOT EXISTS "pokecord_items" TEXT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS "list_msg_id" BIGINT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS "info_msg_id" BIGINT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS "position" INTEGER DEFAULT 0;

CREATE TABLE IF NOT EXISTS pokecord_poke_data (
    "index" INTEGER NOT NULL,
    "uid" INTEGER NOT NULL,
    "type" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "lvl" INTEGER NOT NULL DEFAULT 5,
    "exp" BIGINT NOT NULL DEFAULT 0,
    "color" TEXT,
    "height" INTEGER,
    "weight" INTEGER,
    "nature" TEXT,
    "gender" TEXT,
    "base_exp" INTEGER,
    "base_hp" INTEGER,
    "base_attack" INTEGER,
    "base_defense" INTEGER,
    "base_special_attack" INTEGER,
    "base_special_defense" INTEGER,
    "base_speed" INTEGER,
    "hp_iv" INTEGER,
    "attack_iv" INTEGER,
    "defense_iv" INTEGER,
    "special_attack_iv" INTEGER,
    "special_defense_iv" INTEGER,
    "speed_iv" INTEGER,
    "hp" INTEGER,
    "battle_hp" INTEGER,
    "status" TEXT,
    "status_turns" INTEGER NOT NULL DEFAULT 0,
    "friendship" INTEGER NOT NULL DEFAULT 70,
    "attack" INTEGER,
    "defense" INTEGER,
    "sp_attack" INTEGER,
    "sp_defense" INTEGER,
    "speed" INTEGER,
    "item" TEXT,
    "selected" BOOLEAN NOT NULL DEFAULT FALSE,
    "shiny" BOOLEAN NOT NULL DEFAULT FALSE,
    "lucky" BOOLEAN NOT NULL DEFAULT FALSE,
    "caughton" TEXT,
    "ownerid" BIGINT NOT NULL,
    "originalownerid" TEXT,
    "moves" TEXT[] DEFAULT ARRAY[]::TEXT[],
    "name" TEXT NOT NULL,
    "traded" INTEGER NOT NULL DEFAULT 0,
    "form" TEXT,
    "ivpercentage" DOUBLE PRECISION DEFAULT 0,
    "starred" BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY ("ownerid", "uid")
);

ALTER TABLE pokecord_poke_data ADD COLUMN IF NOT EXISTS "status" TEXT;
ALTER TABLE pokecord_poke_data ADD COLUMN IF NOT EXISTS "status_turns" INTEGER NOT NULL DEFAULT 0;
ALTER TABLE pokecord_poke_data ADD COLUMN IF NOT EXISTS "friendship" INTEGER NOT NULL DEFAULT 70;

CREATE TABLE IF NOT EXISTS pokecord_user_state (
    "ownerid" BIGINT PRIMARY KEY,
    "next_uid" INTEGER NOT NULL DEFAULT 1 CHECK ("next_uid" >= 1)
);

CREATE TABLE IF NOT EXISTS pokecord_pokedex (
    "ServerID" BIGINT NOT NULL,
    "UserID" BIGINT NOT NULL,
    dex_id INTEGER NOT NULL CHECK (dex_id > 0),
    name TEXT NOT NULL,
    first_caught_at BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY ("ServerID", "UserID", dex_id)
);

CREATE TABLE IF NOT EXISTS pokecord_inventory (
    "ServerID" BIGINT NOT NULL,
    "UserID" BIGINT NOT NULL,
    item_name TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    item_api_id INTEGER,
    purchase_cost INTEGER,
    sprite_url TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY ("ServerID", "UserID", item_name)
);

CREATE TABLE IF NOT EXISTS pokecord_gym_badges (
    "ServerID" BIGINT NOT NULL,
    "UserID" BIGINT NOT NULL,
    region TEXT NOT NULL,
    leader TEXT NOT NULL,
    badge TEXT NOT NULL,
    wins INTEGER NOT NULL DEFAULT 1,
    first_won_at BIGINT NOT NULL,
    last_won_at BIGINT NOT NULL,
    PRIMARY KEY ("ServerID", "UserID", region, leader)
);

CREATE SEQUENCE IF NOT EXISTS community_player_id_seq
    START WITH -1 INCREMENT BY -1 MINVALUE -9223372036854775808 MAXVALUE -1;

CREATE TABLE IF NOT EXISTS communities (
    community_id BIGINT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    owner_discord_user_id BIGINT,
    config JSONB NOT NULL DEFAULT '{}'::JSONB,
    features JSONB NOT NULL DEFAULT '{"pokecord": true, "twitch": true, "streaming": true}'::JSONB,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS community_discord_guilds (
    guild_id BIGINT PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    guild_name TEXT,
    is_primary BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_community_discord_guilds_community
    ON community_discord_guilds(community_id);

CREATE TABLE IF NOT EXISTS community_twitch_channels (
    community_id BIGINT PRIMARY KEY REFERENCES communities(community_id) ON DELETE CASCADE,
    broadcaster_user_id TEXT NOT NULL UNIQUE,
    broadcaster_login TEXT NOT NULL,
    broadcaster_display_name TEXT,
    oauth_account TEXT NOT NULL UNIQUE,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS community_players (
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    player_id BIGINT NOT NULL DEFAULT nextval('community_player_id_seq'),
    display_name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (community_id, player_id)
);

CREATE TABLE IF NOT EXISTS community_player_identities (
    community_id BIGINT NOT NULL,
    player_id BIGINT NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('discord', 'twitch')),
    platform_user_id TEXT NOT NULL,
    platform_login TEXT,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (community_id, platform, platform_user_id),
    UNIQUE (community_id, player_id, platform),
    FOREIGN KEY (community_id, player_id)
        REFERENCES community_players(community_id, player_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_community_player_identities_player
    ON community_player_identities(community_id, player_id);

CREATE TABLE IF NOT EXISTS community_link_codes (
    code TEXT PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    discord_user_id BIGINT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_community_link_codes_expiry ON community_link_codes(expires_at);

CREATE TABLE IF NOT EXISTS community_overlay_tokens (
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    overlay_type TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    rotated_at TIMESTAMPTZ,
    PRIMARY KEY (community_id, overlay_type)
);

CREATE TABLE IF NOT EXISTS community_config_history (
    history_id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    config JSONB NOT NULL,
    changed_by BIGINT,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);



-- Preserve legacy duplicate rows before enforcing the intended users key.
CREATE TABLE IF NOT EXISTS users_duplicate_archive (
    archive_id BIGSERIAL PRIMARY KEY,
    archived_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    row_data JSONB NOT NULL
);

WITH ranked AS (
    SELECT ctid AS row_ctid, u.*,
           ROW_NUMBER() OVER (
               PARTITION BY "ServerID", "UserID"
               ORDER BY ctid DESC
           ) AS duplicate_rank
    FROM users AS u
), archived AS (
    INSERT INTO users_duplicate_archive (row_data)
    SELECT to_jsonb(r) - 'row_ctid' - 'duplicate_rank'
    FROM ranked AS r
    WHERE r.duplicate_rank > 1
    RETURNING 1
)
DELETE FROM users AS u
USING ranked AS r
WHERE u.ctid = r.row_ctid
  AND r.duplicate_rank > 1;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint AS c
        WHERE c.conrelid = 'users'::regclass
          AND c.contype IN ('p', 'u')
          AND (
              SELECT ARRAY_AGG(a.attname ORDER BY k.ordinality)
              FROM UNNEST(c.conkey) WITH ORDINALITY AS k(attnum, ordinality)
              JOIN pg_attribute AS a
                ON a.attrelid = c.conrelid AND a.attnum = k.attnum
          ) = ARRAY['ServerID', 'UserID']::NAME[]
    ) THEN
        ALTER TABLE users
            ADD CONSTRAINT users_server_user_key UNIQUE ("ServerID", "UserID");
    END IF;
END $$;

-- Seed a global per-trainer UID allocator from the collection itself. The
-- legacy counter lived in the per-guild users row, even though Pokémon are
-- globally keyed by ownerid; that could collide when one user caught in two guilds.
INSERT INTO pokecord_user_state ("ownerid", "next_uid")
SELECT "ownerid", COALESCE(MAX("uid"), 0) + 1
FROM pokecord_poke_data
GROUP BY "ownerid"
ON CONFLICT ("ownerid") DO UPDATE
SET "next_uid" = GREATEST(pokecord_user_state."next_uid", EXCLUDED."next_uid");

-- Legacy HP rows used NULL to mean full health. Materialize that once rather
-- than scanning the whole Pokémon table every process restart.
UPDATE pokecord_poke_data
SET "battle_hp" = "hp"
WHERE "battle_hp" IS NULL;

-- A trainer should have at most one selected Pokémon. Preserve the newest UID
-- if legacy data contains more than one, then enforce it at the index level.
WITH selected_ranked AS (
    SELECT ctid,
           ROW_NUMBER() OVER (PARTITION BY "ownerid" ORDER BY "uid" DESC) AS rn
    FROM pokecord_poke_data
    WHERE "selected" IS TRUE
)
UPDATE pokecord_poke_data AS p
SET "selected" = FALSE
FROM selected_ranked AS r
WHERE p.ctid = r.ctid
  AND r.rn > 1;

DROP INDEX IF EXISTS idx_pokecord_owner_selected;

CREATE UNIQUE INDEX IF NOT EXISTS uq_pokecord_one_selected_per_owner
    ON pokecord_poke_data ("ownerid")
    WHERE "selected" IS TRUE;

CREATE INDEX IF NOT EXISTS idx_pokecord_owner_collection_order
    ON pokecord_poke_data ("ownerid", "selected" DESC, "starred" DESC, "uid" DESC);

CREATE INDEX IF NOT EXISTS idx_pokecord_owner_name
    ON pokecord_poke_data ("ownerid", "name");

CREATE INDEX IF NOT EXISTS idx_users_xp_leaderboard
    ON users ("ServerID", "ExpLevel" DESC, "Experience" DESC, "UserID")
    WHERE "Bot" IS NOT TRUE;

CREATE INDEX IF NOT EXISTS idx_users_credits_leaderboard
    ON users ("ServerID", "Credits" DESC, "UserID")
    WHERE "Bot" IS NOT TRUE;

DROP INDEX IF EXISTS idx_pokecord_gym_badges_user;
CREATE INDEX IF NOT EXISTS idx_pokecord_gym_badges_user_region_won
    ON pokecord_gym_badges ("ServerID", "UserID", region, first_won_at);

-- These two tables are update-heavy (XP, credits, battle state). Leaving a
-- little page room improves HOT-update opportunities and reduces page splits.
ALTER TABLE users SET (fillfactor = 90);
ALTER TABLE pokecord_poke_data SET (fillfactor = 90);

UPDATE botconfig
SET description = 'Powered by SpryteAI'
WHERE description IS NULL OR description = 'Powered by BlakSpryte';

UPDATE serverconfig
SET embed_footer = 'Powered by SpryteAI'
WHERE embed_footer IS NULL OR embed_footer = 'Powered by BlakSpryte';



-- Normalize legacy Pokédex arrays and serialized item bags. The old columns are
-- intentionally retained as rollback snapshots for one transition period, but
-- SpryteAI no longer reads or writes them after this migration.
CREATE TABLE IF NOT EXISTS pokecord_pokedex (
    "ServerID" BIGINT NOT NULL,
    "UserID" BIGINT NOT NULL,
    dex_id INTEGER NOT NULL CHECK (dex_id > 0),
    name TEXT NOT NULL,
    first_caught_at BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY ("ServerID", "UserID", dex_id)
);

CREATE TABLE IF NOT EXISTS pokecord_inventory (
    "ServerID" BIGINT NOT NULL,
    "UserID" BIGINT NOT NULL,
    item_name TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    item_api_id INTEGER,
    purchase_cost INTEGER,
    sprite_url TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY ("ServerID", "UserID", item_name)
);

-- Legacy Pokédex rows are TEXT[][] pairs: [dex id, species name]. Preserve
-- server-local completion semantics exactly as the old users row did.
WITH legacy_dex AS (
    SELECT
        u."ServerID",
        u."UserID",
        ((u."pokedex")[s.i][1])::INTEGER AS dex_id,
        COALESCE(NULLIF(TRIM((u."pokedex")[s.i][2]), ''), 'unknown') AS name
    FROM users AS u
    CROSS JOIN LATERAL generate_subscripts(u."pokedex", 1) AS s(i)
    WHERE u."pokedex" IS NOT NULL
      AND (u."pokedex")[s.i][1] ~ '^[0-9]+$'
      AND ((u."pokedex")[s.i][1])::INTEGER > 0
), grouped_dex AS (
    SELECT "ServerID", "UserID", dex_id, MAX(name) AS name
    FROM legacy_dex
    GROUP BY "ServerID", "UserID", dex_id
)
INSERT INTO pokecord_pokedex ("ServerID", "UserID", dex_id, name, first_caught_at)
SELECT "ServerID", "UserID", dex_id, name, 0
FROM grouped_dex
ON CONFLICT ("ServerID", "UserID", dex_id) DO UPDATE
SET name = EXCLUDED.name;

-- Convert serialized JSON bags safely. Bad legacy JSON is ignored rather than
-- blocking bot startup; the untouched users.pokecord_items value remains as a
-- recovery snapshot if manual repair is ever needed.
CREATE OR REPLACE FUNCTION spryteai_try_jsonb(value TEXT)
RETURNS JSONB
LANGUAGE plpgsql
IMMUTABLE
AS $$
BEGIN
    IF value IS NULL OR BTRIM(value) = '' THEN
        RETURN NULL;
    END IF;
    RETURN value::JSONB;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END;
$$;

WITH raw_items AS (
    SELECT
        u."ServerID",
        u."UserID",
        LOWER(REPLACE(TRIM(COALESCE(NULLIF(e.value->>'name', ''), e.key)), ' ', '-')) AS item_name,
        CASE
            WHEN COALESCE(e.value->>'total', '') ~ '^[0-9]+$' THEN (e.value->>'total')::INTEGER
            ELSE 0
        END AS quantity,
        CASE
            WHEN COALESCE(e.value->>'id', '') ~ '^[0-9]+$' THEN (e.value->>'id')::INTEGER
            ELSE NULL
        END AS item_api_id,
        CASE
            WHEN COALESCE(e.value->>'cost', '') ~ '^[0-9]+$' THEN (e.value->>'cost')::INTEGER
            ELSE NULL
        END AS purchase_cost,
        NULLIF(e.value->>'sprite', '') AS sprite_url
    FROM users AS u
    CROSS JOIN LATERAL (
        SELECT spryteai_try_jsonb(u."pokecord_items") AS bag
    ) AS parsed
    CROSS JOIN LATERAL jsonb_each(
        CASE WHEN jsonb_typeof(parsed.bag) = 'object' THEN parsed.bag ELSE '{}'::JSONB END
    ) AS e(key, value)
    WHERE jsonb_typeof(e.value) = 'object'
), grouped AS (
    SELECT
        "ServerID",
        "UserID",
        item_name,
        SUM(quantity)::INTEGER AS quantity,
        MAX(item_api_id) AS item_api_id,
        MAX(purchase_cost) AS purchase_cost,
        MAX(sprite_url) AS sprite_url
    FROM raw_items
    WHERE item_name <> '' AND quantity > 0
    GROUP BY "ServerID", "UserID", item_name
)
INSERT INTO pokecord_inventory (
    "ServerID", "UserID", item_name, quantity,
    item_api_id, purchase_cost, sprite_url
)
SELECT
    "ServerID", "UserID", item_name, quantity,
    item_api_id, purchase_cost, sprite_url
FROM grouped
ON CONFLICT ("ServerID", "UserID", item_name) DO UPDATE
SET quantity = GREATEST(pokecord_inventory.quantity, EXCLUDED.quantity),
    item_api_id = COALESCE(EXCLUDED.item_api_id, pokecord_inventory.item_api_id),
    purchase_cost = COALESCE(EXCLUDED.purchase_cost, pokecord_inventory.purchase_cost),
    sprite_url = COALESCE(EXCLUDED.sprite_url, pokecord_inventory.sprite_url),
    updated_at = NOW();

DROP FUNCTION IF EXISTS spryteai_try_jsonb(TEXT);

COMMENT ON COLUMN users."pokedex" IS
    'Legacy Pokédex snapshot; normalized source of truth is pokecord_pokedex.';
COMMENT ON COLUMN users."pokecord_items" IS
    'Legacy item-bag snapshot; normalized source of truth is pokecord_inventory.';



-- Twitch-only players use negative internal IDs so they can never collide with
-- positive Discord snowflakes reused as player IDs.
ALTER SEQUENCE community_player_id_seq
    INCREMENT BY -1 MINVALUE -9223372036854775808 MAXVALUE -1 RESTART WITH -1;

ALTER TABLE pokecord_poke_data ADD COLUMN IF NOT EXISTS community_id BIGINT;

UPDATE pokecord_poke_data
SET community_id = 0
WHERE community_id IS NULL;

ALTER TABLE pokecord_poke_data ALTER COLUMN community_id SET NOT NULL;
ALTER TABLE pokecord_poke_data
    ALTER COLUMN community_id SET DEFAULT NULLIF(current_setting('spryteai.community_id', true), '')::BIGINT;

DO $$
DECLARE
    pk_name TEXT;
BEGIN
    SELECT c.conname INTO pk_name
    FROM pg_constraint c
    WHERE c.conrelid = 'pokecord_poke_data'::regclass AND c.contype = 'p'
    LIMIT 1;
    IF pk_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE pokecord_poke_data DROP CONSTRAINT %I', pk_name);
    END IF;
END $$;

ALTER TABLE pokecord_poke_data
    ADD CONSTRAINT pokecord_poke_data_pkey PRIMARY KEY (community_id, "ownerid", "uid");

CREATE INDEX IF NOT EXISTS idx_pokecord_community_owner
    ON pokecord_poke_data(community_id, "ownerid", "uid");
CREATE INDEX IF NOT EXISTS idx_pokecord_community_selected
    ON pokecord_poke_data(community_id, "ownerid", "selected") WHERE "selected" = TRUE;
CREATE INDEX IF NOT EXISTS idx_pokecord_community_name
    ON pokecord_poke_data(community_id, "ownerid", LOWER("name"));

-- v1 enforced selected Pokémon globally by Discord owner id.  Once the same
-- person can play in several communities, selection must be isolated too.
DROP INDEX IF EXISTS uq_pokecord_one_selected_per_owner;
DROP INDEX IF EXISTS idx_pokecord_owner_collection_order;
DROP INDEX IF EXISTS idx_pokecord_owner_name;
CREATE UNIQUE INDEX IF NOT EXISTS uq_pokecord_one_selected_per_community_owner
    ON pokecord_poke_data(community_id, "ownerid")
    WHERE "selected" IS TRUE;
CREATE INDEX IF NOT EXISTS idx_pokecord_community_collection_order
    ON pokecord_poke_data(community_id, "ownerid", "selected" DESC, "starred" DESC, "uid" DESC);

CREATE OR REPLACE VIEW pokecord_poke_data_scoped AS
SELECT *
FROM pokecord_poke_data
WHERE community_id = NULLIF(current_setting('spryteai.community_id', true), '')::BIGINT
WITH LOCAL CHECK OPTION;

COMMENT ON VIEW pokecord_poke_data_scoped IS
    'Community-scoped Pokecord compatibility view. SpryteAI sets spryteai.community_id per request/task.';



ALTER TABLE pokecord_poke_data
    ADD COLUMN IF NOT EXISTS "friendship" INTEGER NOT NULL DEFAULT 70;

UPDATE pokecord_poke_data
SET "friendship" = LEAST(255, GREATEST(0, COALESCE("friendship", 70)));

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'pokecord_poke_data'::regclass
          AND conname = 'ck_pokecord_friendship_range'
    ) THEN
        ALTER TABLE pokecord_poke_data
            ADD CONSTRAINT ck_pokecord_friendship_range
            CHECK ("friendship" BETWEEN 0 AND 255);
    END IF;
END $$;

-- Existing multi-community views were created before friendship existed.
-- CREATE OR REPLACE appends the new base-table column to the scoped view.
CREATE OR REPLACE VIEW pokecord_poke_data_scoped AS
SELECT *
FROM pokecord_poke_data
WHERE community_id = NULLIF(current_setting('spryteai.community_id', true), '')::BIGINT
WITH LOCAL CHECK OPTION;

COMMENT ON VIEW pokecord_poke_data_scoped IS
    'Community-scoped Pokecord compatibility view. SpryteAI sets spryteai.community_id per request/task.';



CREATE TABLE IF NOT EXISTS community_overlay_tokens (
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    overlay_type TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    rotated_at TIMESTAMPTZ,
    PRIMARY KEY (community_id, overlay_type)
);


CREATE TABLE IF NOT EXISTS community_world_state (
    community_id BIGINT PRIMARY KEY REFERENCES communities(community_id) ON DELETE CASCADE,
    region TEXT NOT NULL DEFAULT 'kanto',
    location TEXT NOT NULL DEFAULT 'route-1',
    weather TEXT NOT NULL DEFAULT 'clear',
    day_phase TEXT NOT NULL DEFAULT 'day',
    season TEXT NOT NULL DEFAULT 'normal',
    invasion_faction TEXT,
    invasion_progress INTEGER NOT NULL DEFAULT 0 CHECK (invasion_progress BETWEEN 0 AND 100),
    research_level INTEGER NOT NULL DEFAULT 1 CHECK (research_level BETWEEN 1 AND 20),
    research_xp BIGINT NOT NULL DEFAULT 0 CHECK (research_xp >= 0),
    activity_score BIGINT NOT NULL DEFAULT 0 CHECK (activity_score >= 0),
    modifiers JSONB NOT NULL DEFAULT '{}'::JSONB,
    catch_count BIGINT NOT NULL DEFAULT 0 CHECK (catch_count >= 0),
    battle_count BIGINT NOT NULL DEFAULT 0 CHECK (battle_count >= 0),
    raid_count BIGINT NOT NULL DEFAULT 0 CHECK (raid_count >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS community_world_events (
    event_id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
    starts_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ends_at TIMESTAMPTZ,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_world_events_community_recent
    ON community_world_events(community_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_world_events_community_active
    ON community_world_events(community_id, active, starts_at DESC);

CREATE TABLE IF NOT EXISTS pokecord_pokemon_profiles (
    community_id BIGINT NOT NULL,
    ownerid BIGINT NOT NULL,
    uid INTEGER NOT NULL,
    dex_id INTEGER NOT NULL,
    species_name TEXT NOT NULL,
    personality TEXT NOT NULL,
    temperament TEXT NOT NULL,
    bond_xp INTEGER NOT NULL DEFAULT 0 CHECK (bond_xp >= 0),
    bond_level INTEGER NOT NULL DEFAULT 1 CHECK (bond_level BETWEEN 1 AND 10),
    title TEXT,
    origin_platform TEXT NOT NULL DEFAULT 'discord',
    origin_location TEXT,
    origin_weather TEXT,
    origin_event TEXT,
    met_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (community_id, ownerid, uid),
    FOREIGN KEY (community_id, ownerid, uid)
        REFERENCES pokecord_poke_data(community_id, "ownerid", "uid") ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_pokemon_profiles_species
    ON pokecord_pokemon_profiles(community_id, ownerid, dex_id);

CREATE TABLE IF NOT EXISTS pokecord_pokemon_memories (
    memory_id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL,
    ownerid BIGINT NOT NULL,
    uid INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (community_id, ownerid, uid)
        REFERENCES pokecord_pokemon_profiles(community_id, ownerid, uid) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_pokemon_memories_recent
    ON pokecord_pokemon_memories(community_id, ownerid, uid, created_at DESC);

CREATE TABLE IF NOT EXISTS pokecord_species_mastery (
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    player_id BIGINT NOT NULL,
    dex_id INTEGER NOT NULL,
    species_name TEXT NOT NULL,
    catches INTEGER NOT NULL DEFAULT 0 CHECK (catches >= 0),
    shiny_catches INTEGER NOT NULL DEFAULT 0 CHECK (shiny_catches >= 0),
    battles INTEGER NOT NULL DEFAULT 0 CHECK (battles >= 0),
    wins INTEGER NOT NULL DEFAULT 0 CHECK (wins >= 0),
    gym_wins INTEGER NOT NULL DEFAULT 0 CHECK (gym_wins >= 0),
    evolutions INTEGER NOT NULL DEFAULT 0 CHECK (evolutions >= 0),
    raid_wins INTEGER NOT NULL DEFAULT 0 CHECK (raid_wins >= 0),
    mastery_xp BIGINT NOT NULL DEFAULT 0 CHECK (mastery_xp >= 0),
    mastery_level INTEGER NOT NULL DEFAULT 1 CHECK (mastery_level BETWEEN 1 AND 10),
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (community_id, player_id, dex_id)
);
CREATE INDEX IF NOT EXISTS idx_species_mastery_player_level
    ON pokecord_species_mastery(community_id, player_id, mastery_level DESC, mastery_xp DESC);

INSERT INTO community_world_state (community_id)
SELECT community_id FROM communities
ON CONFLICT (community_id) DO NOTHING;


-- SpryteAI Phase 2: community facilities, world materials, and mass outbreaks.
-- Migration: 2026-09-20-world-facilities-v7

CREATE TABLE IF NOT EXISTS community_facilities (
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    facility_key TEXT NOT NULL,
    level INTEGER NOT NULL DEFAULT 1 CHECK (level BETWEEN 1 AND 10),
    facility_xp BIGINT NOT NULL DEFAULT 0 CHECK (facility_xp >= 0),
    lifetime_contributions BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_contributions >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (community_id, facility_key)
);

CREATE TABLE IF NOT EXISTS community_player_resources (
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    player_id BIGINT NOT NULL,
    materials BIGINT NOT NULL DEFAULT 0 CHECK (materials >= 0),
    lifetime_earned BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_earned >= 0),
    lifetime_spent BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_spent >= 0),
    last_center_heal_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (community_id, player_id)
);
CREATE INDEX IF NOT EXISTS idx_community_player_resources_materials
    ON community_player_resources (community_id, materials DESC);

CREATE TABLE IF NOT EXISTS community_outbreaks (
    outbreak_id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    dex_id INTEGER NOT NULL CHECK (dex_id > 0),
    species_name TEXT NOT NULL,
    encounter_chance DOUBLE PRECISION NOT NULL DEFAULT 0.35 CHECK (encounter_chance BETWEEN 0 AND 1),
    shiny_multiplier DOUBLE PRECISION NOT NULL DEFAULT 1.5 CHECK (shiny_multiplier >= 0.1),
    catch_count BIGINT NOT NULL DEFAULT 0 CHECK (catch_count >= 0),
    trigger_type TEXT NOT NULL DEFAULT 'manual',
    starts_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ends_at TIMESTAMPTZ NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_community_outbreaks_active
    ON community_outbreaks (community_id, active, ends_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_community_one_active_outbreak
    ON community_outbreaks (community_id)
    WHERE active=TRUE;

INSERT INTO community_facilities (community_id, facility_key)
SELECT c.community_id, f.facility_key
FROM communities c
CROSS JOIN (VALUES
    ('pokemon-center'),
    ('poke-mart'),
    ('research-lab'),
    ('day-care'),
    ('safari-zone'),
    ('battle-tower'),
    ('community-gym')
) AS f(facility_key)
ON CONFLICT (community_id, facility_key) DO NOTHING;

-- Phase 1 milestones are journal entries, not permanent active events.
UPDATE community_world_events
SET active=FALSE
WHERE ends_at IS NULL
  AND event_type IN (
      'research-level','discovery','gym-victory','world-shift','encounter-shift',
      'facility-upgrade','outbreak-ended','outbreak-milestone'
  );

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO schema_migrations(version)
VALUES ('2026-09-20-world-facilities-v7')
ON CONFLICT (version) DO NOTHING;

ANALYZE community_facilities;
ANALYZE community_player_resources;
ANALYZE community_outbreaks;


-- ===== Clean pre-release normalization =====
-- The migration chain above is used only as a convenient source of final DDL.
-- Remove migration/compatibility artifacts from the actual clean schema.
DROP TABLE IF EXISTS users_duplicate_archive;
ALTER TABLE users DROP COLUMN IF EXISTS "pokedex";
ALTER TABLE users DROP COLUMN IF EXISTS "pokecord_items";

-- Explicit community/player names replace legacy ServerID/UserID names in game data.
ALTER TABLE pokecord_pokedex RENAME COLUMN "ServerID" TO community_id;
ALTER TABLE pokecord_pokedex RENAME COLUMN "UserID" TO player_id;
ALTER TABLE pokecord_inventory RENAME COLUMN "ServerID" TO community_id;
ALTER TABLE pokecord_inventory RENAME COLUMN "UserID" TO player_id;
ALTER TABLE pokecord_gym_badges RENAME COLUMN "ServerID" TO community_id;
ALTER TABLE pokecord_gym_badges RENAME COLUMN "UserID" TO player_id;

-- UID allocation must be scoped by community, not globally by player/Discord id.
DROP TABLE IF EXISTS pokecord_user_state;
CREATE TABLE pokecord_user_state (
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    ownerid BIGINT NOT NULL,
    next_uid INTEGER NOT NULL DEFAULT 1 CHECK (next_uid >= 1),
    PRIMARY KEY (community_id, ownerid),
    FOREIGN KEY (community_id, ownerid)
        REFERENCES community_players(community_id, player_id) ON DELETE CASCADE
);

-- Pokémon owner/UID changes during Discord↔Twitch identity merge must
-- carry their profile and memories with them.
ALTER TABLE pokecord_pokemon_memories
    DROP CONSTRAINT IF EXISTS pokecord_pokemon_memories_community_id_ownerid_uid_fkey;
ALTER TABLE pokecord_pokemon_profiles
    DROP CONSTRAINT IF EXISTS pokecord_pokemon_profiles_community_id_ownerid_uid_fkey;
ALTER TABLE pokecord_pokemon_profiles
    ADD CONSTRAINT fk_pokemon_profile_instance
    FOREIGN KEY (community_id, ownerid, uid)
    REFERENCES pokecord_poke_data(community_id, "ownerid", "uid")
    ON UPDATE CASCADE ON DELETE CASCADE;
ALTER TABLE pokecord_pokemon_memories
    ADD CONSTRAINT fk_pokemon_memory_profile
    FOREIGN KEY (community_id, ownerid, uid)
    REFERENCES pokecord_pokemon_profiles(community_id, ownerid, uid)
    ON UPDATE CASCADE ON DELETE CASCADE;

-- Community/player integrity for all normalized game data.
ALTER TABLE pokecord_poke_data
    ADD CONSTRAINT fk_pokemon_player
    FOREIGN KEY (community_id, "ownerid")
    REFERENCES community_players(community_id, player_id) ON DELETE CASCADE;
ALTER TABLE pokecord_pokedex
    ADD CONSTRAINT fk_pokedex_player
    FOREIGN KEY (community_id, player_id)
    REFERENCES community_players(community_id, player_id) ON DELETE CASCADE;
ALTER TABLE pokecord_inventory
    ADD CONSTRAINT fk_inventory_player
    FOREIGN KEY (community_id, player_id)
    REFERENCES community_players(community_id, player_id) ON DELETE CASCADE;
ALTER TABLE pokecord_gym_badges
    ADD CONSTRAINT fk_badges_player
    FOREIGN KEY (community_id, player_id)
    REFERENCES community_players(community_id, player_id) ON DELETE CASCADE;
ALTER TABLE pokecord_species_mastery
    ADD CONSTRAINT fk_mastery_player
    FOREIGN KEY (community_id, player_id)
    REFERENCES community_players(community_id, player_id) ON DELETE CASCADE;
ALTER TABLE community_player_resources
    ADD CONSTRAINT fk_resources_player
    FOREIGN KEY (community_id, player_id)
    REFERENCES community_players(community_id, player_id) ON DELETE CASCADE;

-- Platform-neutral trainer economy used by PokéNav, battling, Gyms, Mart, and future slots.
CREATE TABLE player_wallets (
    community_id BIGINT NOT NULL,
    player_id BIGINT NOT NULL,
    credits BIGINT NOT NULL DEFAULT 0 CHECK (credits >= 0),
    lifetime_earned BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_earned >= 0),
    lifetime_spent BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_spent >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (community_id, player_id),
    FOREIGN KEY (community_id, player_id)
        REFERENCES community_players(community_id, player_id) ON DELETE CASCADE
);
CREATE INDEX idx_player_wallets_credits
    ON player_wallets(community_id, credits DESC, player_id);

-- Separate server-game currency; never mix IsleCreds with Pokémon PokeCreds.
CREATE TABLE isle_player_wallets (
    community_id BIGINT NOT NULL,
    player_id BIGINT NOT NULL,
    balance BIGINT NOT NULL DEFAULT 0 CHECK (balance >= 0),
    lifetime_earned BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_earned >= 0),
    lifetime_spent BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_spent >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (community_id, player_id),
    FOREIGN KEY (community_id, player_id)
        REFERENCES community_players(community_id, player_id) ON DELETE CASCADE
);
CREATE INDEX idx_isle_wallets_balance
    ON isle_player_wallets(community_id, balance DESC, player_id);



-- ===== Phase 3: cross-platform community raids =====
CREATE TABLE community_raids (
    raid_id BIGSERIAL PRIMARY KEY,
    community_id BIGINT NOT NULL REFERENCES communities(community_id) ON DELETE CASCADE,
    boss_dex_id INTEGER NOT NULL CHECK (boss_dex_id > 0),
    boss_species_name TEXT NOT NULL,
    boss_level INTEGER NOT NULL CHECK (boss_level BETWEEN 1 AND 100),
    boss_max_hp BIGINT NOT NULL CHECK (boss_max_hp > 0),
    boss_current_hp BIGINT NOT NULL CHECK (boss_current_hp >= 0),
    phase INTEGER NOT NULL DEFAULT 1 CHECK (phase BETWEEN 1 AND 4),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','defeated','expired','cancelled')),
    starts_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ends_at TIMESTAMPTZ NOT NULL,
    created_by BIGINT,
    log_channel_id BIGINT,
    log_message_id BIGINT,
    metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_community_active_raid ON community_raids(community_id) WHERE status='active';
CREATE INDEX idx_community_raids_recent ON community_raids(community_id, raid_id DESC);

CREATE TABLE community_raid_participants (
    raid_id BIGINT NOT NULL REFERENCES community_raids(raid_id) ON DELETE CASCADE,
    community_id BIGINT NOT NULL,
    player_id BIGINT NOT NULL,
    pokemon_uid INTEGER NOT NULL,
    pokemon_dex_id INTEGER NOT NULL,
    pokemon_species_name TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'discord',
    damage_dealt BIGINT NOT NULL DEFAULT 0 CHECK (damage_dealt >= 0),
    attacks INTEGER NOT NULL DEFAULT 0 CHECK (attacks >= 0),
    joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_action_at TIMESTAMPTZ,
    rewarded BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (raid_id, player_id),
    FOREIGN KEY (community_id, player_id) REFERENCES community_players(community_id, player_id) ON DELETE CASCADE,
    FOREIGN KEY (community_id, player_id, pokemon_uid)
        REFERENCES pokecord_poke_data(community_id, "ownerid", "uid") ON UPDATE CASCADE ON DELETE CASCADE
);
CREATE INDEX idx_raid_participants_damage ON community_raid_participants(raid_id, damage_dealt DESC, player_id);

CREATE TABLE community_raid_actions (
    action_id BIGSERIAL PRIMARY KEY,
    raid_id BIGINT NOT NULL REFERENCES community_raids(raid_id) ON DELETE CASCADE,
    community_id BIGINT NOT NULL,
    player_id BIGINT,
    action_type TEXT NOT NULL,
    move_name TEXT,
    damage BIGINT NOT NULL DEFAULT 0,
    boss_hp_after BIGINT,
    pokemon_hp_after INTEGER,
    metadata JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_raid_actions_recent ON community_raid_actions(raid_id, action_id DESC);

CREATE TABLE community_raid_rewards (
    raid_id BIGINT NOT NULL REFERENCES community_raids(raid_id) ON DELETE CASCADE,
    community_id BIGINT NOT NULL,
    player_id BIGINT NOT NULL,
    credits INTEGER NOT NULL DEFAULT 0 CHECK (credits >= 0),
    materials INTEGER NOT NULL DEFAULT 0 CHECK (materials >= 0),
    mastery_xp INTEGER NOT NULL DEFAULT 0 CHECK (mastery_xp >= 0),
    awarded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (raid_id, player_id),
    FOREIGN KEY (community_id, player_id) REFERENCES community_players(community_id, player_id) ON DELETE CASCADE
);

ANALYZE community_raids;
ANALYZE community_raid_participants;
ANALYZE community_raid_actions;
ANALYZE community_raid_rewards;

-- Replace the historical migration ledger with one authoritative schema marker.
DROP TABLE IF EXISTS schema_migrations;
CREATE TABLE schema_meta (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    schema_version TEXT NOT NULL,
    initialized_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO schema_meta(singleton, schema_version)
VALUES(TRUE, '2026-12-07-clean-v10')
ON CONFLICT(singleton) DO UPDATE
SET schema_version=EXCLUDED.schema_version, updated_at=NOW();

-- Final indexes with explicit community/player naming.
CREATE INDEX IF NOT EXISTS idx_pokedex_player ON pokecord_pokedex(community_id, player_id, dex_id);
CREATE INDEX IF NOT EXISTS idx_inventory_player ON pokecord_inventory(community_id, player_id, item_name) WHERE quantity > 0;
CREATE INDEX IF NOT EXISTS idx_badges_player ON pokecord_gym_badges(community_id, player_id, region, first_won_at);
CREATE INDEX IF NOT EXISTS idx_uid_state_player ON pokecord_user_state(community_id, ownerid);

ANALYZE users;
ANALYZE community_players;
ANALYZE pokecord_poke_data;
ANALYZE pokecord_pokedex;
ANALYZE pokecord_inventory;
ANALYZE pokecord_gym_badges;
ANALYZE community_world_state;
ANALYZE community_facilities;
ANALYZE player_wallets;
