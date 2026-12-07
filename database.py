from __future__ import annotations

import json
import logging
import re
import secrets
import time
from pathlib import Path
from contextlib import asynccontextmanager
from contextvars import ContextVar
from collections.abc import Sequence
from typing import Any, AsyncIterator

import asyncpg

from config import config, require_config

log = logging.getLogger(__name__)

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_SCHEMA_LOCK_KEY = 0x5350525954454149  # "SPRYTEAI" as a stable advisory-lock key.
_CURRENT_COMMUNITY_ID: ContextVar[int | None] = ContextVar("spryteai_community_id", default=None)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(dict(result[key]), value)
        else:
            result[key] = value
    return result


def _json_object(value: Any, *, field: str = "JSON object") -> dict[str, Any]:
    """Return a PostgreSQL JSON/JSONB value as a plain dict.

    asyncpg returns json/jsonb as text unless a custom codec is installed.  Some
    deployments may install a codec and return a mapping instead, so community
    configuration code must safely support both representations.
    """
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)

    parsed: Any = value
    if isinstance(parsed, (bytes, bytearray, memoryview)):
        parsed = bytes(parsed).decode("utf-8")

    # Handle normal JSON text and tolerate one level of accidental double
    # encoding from an older deployment.
    for _ in range(2):
        if not isinstance(parsed, str):
            break
        text = parsed.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            log.warning("Unable to decode %s from PostgreSQL; using an empty object", field)
            return {}

    if isinstance(parsed, dict):
        return dict(parsed)

    try:
        return dict(parsed)
    except (TypeError, ValueError):
        log.warning("Expected %s to be a JSON object, got %s; using an empty object", field, type(parsed).__name__)
        return {}


USER_COLUMNS = {
    "ServerID", "UserID", "UserName", "Experience", "ExpLevel", "Reputation",
    "LastMessage", "PokeLastMessage", "ServRank", "Warnings", "Infractions", "Credits", "Claimed",
    "LastClaimed", "TimesReceived", "LastReceived", "TimesTransferred",
    "LastTransferred", "Bot", "InviteCode", "Invites", "Joined", "UserNames",
    "NickNames", "steamID", "total_pokemon",
    "list_msg_id", "info_msg_id", "position",
}

# SpryteAI is pre-release: one authoritative schema replaces the historical
# migration/compatibility chain. The database may be reset while the product is
# still private, so runtime code targets the clean schema directly.
CLEAN_SCHEMA_VERSION = "2026-09-20-clean-v9"
CLEAN_SCHEMA_PATH = Path(__file__).resolve().parent / "db" / "schema_v9_clean.sql"

# A version marker alone is not enough to prove the database is usable. These
# relations are required by active SpryteAI systems and are validated on every
# startup so an interrupted/older bootstrap cannot masquerade as a healthy
# clean schema.
REQUIRED_SCHEMA_RELATIONS = (
    "community_players",
    "player_wallets",
    "pokecord_poke_data",
    "pokecord_pokedex",
    "pokecord_inventory",
    "community_world_state",
    "community_facilities",
    "community_raids",
    "community_raid_participants",
    "community_raid_actions",
    "community_raid_rewards",
)


class Database:
    def __init__(self) -> None:
        self._pool: asyncpg.Pool | None = None
        self._bot_config_cache: tuple[float, asyncpg.Record] | None = None
        self._server_config_cache: dict[int, tuple[float, asyncpg.Record]] = {}
        self._config_cache_ttl = max(
            0.0,
            float(config.get("database", {}).get("config_cache_ttl", 15)),
        )

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("Database pool has not been initialized")
        return self._pool

    @property
    def current_community_id(self) -> int | None:
        return _CURRENT_COMMUNITY_ID.get()

    def activate_community(self, community_id: int | None) -> None:
        _CURRENT_COMMUNITY_ID.set(int(community_id) if community_id is not None else None)

    @staticmethod
    def json_object(value: Any, *, field: str = "JSON object") -> dict[str, Any]:
        return _json_object(value, field=field)

    @asynccontextmanager
    async def tenant_connection(self, community_id: int | None = None) -> AsyncIterator[asyncpg.Connection]:
        cid = int(community_id) if community_id is not None else self.current_community_id
        async with self.pool.acquire() as connection:
            if cid is not None:
                await connection.execute(
                    "SELECT set_config('spryteai.community_id', $1, false)", str(cid)
                )
            try:
                yield connection
            finally:
                if cid is not None:
                    try:
                        await connection.execute("RESET spryteai.community_id")
                    except Exception:
                        log.exception("Unable to reset PostgreSQL community context")

    async def connect(self) -> None:
        if self._pool is not None:
            return

        db_config = config.get("database", {})
        host = require_config(("database", "host"), label="DATABASE_HOST")
        database = require_config(("database", "database"), label="DATABASE_NAME")
        user = require_config(("database", "user"), label="DATABASE_USER")
        password = require_config(("database", "password"), label="DATABASE_PASSWORD")
        port = int(db_config.get("port", 5432) or 5432)

        min_size = max(1, int(db_config.get("pool_min_size", 1)))
        max_size = max(min_size, int(db_config.get("pool_size", 10)))
        command_timeout = max(1.0, float(db_config.get("command_timeout", 30)))
        max_queries = max(1_000, int(db_config.get("max_queries_per_connection", 50_000)))
        max_idle = max(30.0, float(db_config.get("max_inactive_connection_lifetime", 300)))
        statement_cache_size = max(0, int(db_config.get("statement_cache_size", 256)))

        pool_kwargs = dict(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            min_size=min_size,
            max_size=max_size,
            command_timeout=command_timeout,
            max_queries=max_queries,
            max_inactive_connection_lifetime=max_idle,
            statement_cache_size=statement_cache_size,
            server_settings={"application_name": "SpryteAI"},
        )

        try:
            self._pool = await asyncpg.create_pool(**pool_kwargs)
        except asyncpg.InvalidCatalogNameError:
            await self._create_database(host, port, database, user, password)
            self._pool = await asyncpg.create_pool(**pool_kwargs)

        await self.ensure_schema()
        log.info(
            "PostgreSQL pool initialized (min=%s max=%s timeout=%ss cache=%s)",
            min_size,
            max_size,
            command_timeout,
            statement_cache_size,
        )

    async def _create_database(self, host: str, port: int, database: str, user: str, password: str) -> None:
        if not _IDENTIFIER_RE.fullmatch(str(database)) or not _IDENTIFIER_RE.fullmatch(str(user)):
            raise RuntimeError("Database name and user must be simple PostgreSQL identifiers for auto-creation")

        connection = await asyncpg.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database="postgres",
            server_settings={"application_name": "SpryteAI-database-bootstrap"},
        )
        try:
            exists = await connection.fetchval(
                "SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname = $1)", database
            )
            if exists:
                return
            log.warning("Database %s does not exist; attempting to create it", database)
            await connection.execute(f'CREATE DATABASE "{database}" WITH OWNER = "{user}"')
        finally:
            await connection.close()

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            self.invalidate_config_cache()
            log.info("PostgreSQL connection pool closed")

    async def _install_clean_schema(
        self,
        connection: asyncpg.Connection,
        schema_sql: str,
        *,
        reason: str,
    ) -> None:
        """Destructively install the authoritative pre-release schema.

        SpryteAI is still pre-release and has no production users.  A schema
        without the clean-v9 marker, or a marker for another version, is
        intentionally replaced instead of being migrated through the historic
        Pokecord compatibility chain.
        """
        log.warning("Resetting SpryteAI public schema to %s (%s)", CLEAN_SCHEMA_VERSION, reason)
        await connection.execute("DROP SCHEMA IF EXISTS public CASCADE")
        await connection.execute("CREATE SCHEMA public")
        await connection.execute(schema_sql)

        installed = await connection.fetchval(
            "SELECT schema_version FROM public.schema_meta WHERE singleton=TRUE"
        )
        if str(installed or "") != CLEAN_SCHEMA_VERSION:
            raise RuntimeError(
                f"Clean schema installation did not produce {CLEAN_SCHEMA_VERSION!r}; "
                f"database reported {installed!r}"
            )

        missing = []
        for relation in REQUIRED_SCHEMA_RELATIONS:
            exists = await connection.fetchval(
                "SELECT to_regclass($1) IS NOT NULL", f"public.{relation}"
            )
            if not exists:
                missing.append(relation)
        if missing:
            raise RuntimeError(
                "Clean schema installation is incomplete; missing required relation(s): "
                + ", ".join(missing)
            )

    async def ensure_schema(self) -> None:
        if not CLEAN_SCHEMA_PATH.exists():
            raise RuntimeError(f"Missing clean database schema: {CLEAN_SCHEMA_PATH}")

        schema_sql = CLEAN_SCHEMA_PATH.read_text(encoding="utf-8")
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute("SELECT pg_advisory_xact_lock($1)", _SCHEMA_LOCK_KEY)

                meta_exists = bool(
                    await connection.fetchval(
                        "SELECT to_regclass('public.schema_meta') IS NOT NULL"
                    )
                )
                current = None
                if meta_exists:
                    current = await connection.fetchval(
                        "SELECT schema_version FROM public.schema_meta WHERE singleton=TRUE"
                    )

                missing_relations = []
                if str(current or "") == CLEAN_SCHEMA_VERSION:
                    for relation in REQUIRED_SCHEMA_RELATIONS:
                        exists = await connection.fetchval(
                            "SELECT to_regclass($1) IS NOT NULL", f"public.{relation}"
                        )
                        if not exists:
                            missing_relations.append(relation)

                if str(current or "") != CLEAN_SCHEMA_VERSION or missing_relations:
                    if missing_relations:
                        reason = (
                            f"schema marker {current!r} is present but required relation(s) "
                            f"are missing: {', '.join(missing_relations)}"
                        )
                    elif current is None:
                        public_table_count = int(
                            await connection.fetchval(
                                """
                                SELECT COUNT(*)
                                FROM pg_catalog.pg_tables
                                WHERE schemaname = 'public'
                                """
                            )
                            or 0
                        )
                        reason = (
                            "fresh database"
                            if public_table_count == 0
                            else f"unmarked/legacy schema with {public_table_count} public tables"
                        )
                    else:
                        reason = f"schema version {current!r} does not match {CLEAN_SCHEMA_VERSION!r}"

                    await self._install_clean_schema(
                        connection,
                        schema_sql,
                        reason=reason,
                    )

                await connection.execute(
                    """
                    INSERT INTO botconfig (blacklist, first_run, description)
                    SELECT ARRAY[]::BIGINT[], FALSE, 'Powered by SpryteAI'
                    WHERE NOT EXISTS (SELECT 1 FROM botconfig)
                    """
                )

            await self._bootstrap_communities(connection)
            await self._ensure_isle_wallet_schema(connection)

        self.invalidate_config_cache()

    async def _ensure_isle_wallet_schema(self, connection: asyncpg.Connection) -> None:
        """Install the separate IsleCreds wallet without resetting existing data."""
        async with connection.transaction():
            await connection.execute(
                """
                CREATE TABLE IF NOT EXISTS isle_player_wallets (
                    community_id BIGINT NOT NULL,
                    player_id BIGINT NOT NULL,
                    balance BIGINT NOT NULL DEFAULT 0 CHECK (balance >= 0),
                    lifetime_earned BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_earned >= 0),
                    lifetime_spent BIGINT NOT NULL DEFAULT 0 CHECK (lifetime_spent >= 0),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (community_id, player_id),
                    FOREIGN KEY (community_id, player_id)
                        REFERENCES community_players(community_id, player_id) ON DELETE CASCADE
                )
                """
            )
            await connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_isle_wallets_balance
                ON isle_player_wallets(community_id, balance DESC, player_id)
                """
            )

    async def _bootstrap_communities(self, connection: asyncpg.Connection) -> None:
        rows = await connection.fetch('SELECT "ServerID", "ServerName" FROM serverconfig ORDER BY "ServerID"')
        configured_guild = int(config.get("guild_id") or 0)
        for row in rows:
            guild_id = int(row["ServerID"])
            name = str(row["ServerName"] or f"Discord {guild_id}")
            owner = None
            if configured_guild and guild_id == configured_guild:
                owners = await connection.fetchval('SELECT owner FROM serverconfig WHERE "ServerID"=$1', guild_id)
                if owners:
                    try:
                        owner = int(owners[0])
                    except (TypeError, ValueError, IndexError):
                        owner = None
            await connection.execute(
                """
                INSERT INTO communities (community_id, slug, name, owner_discord_user_id)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (community_id) DO UPDATE
                SET name = CASE WHEN communities.name LIKE 'Discord %' THEN EXCLUDED.name ELSE communities.name END,
                    updated_at = NOW()
                """,
                guild_id, f"discord-{guild_id}", name, owner,
            )
            await connection.execute(
                """
                INSERT INTO community_discord_guilds (guild_id, community_id, guild_name, is_primary)
                VALUES ($1, $1, $2, TRUE)
                ON CONFLICT (guild_id) DO NOTHING
                """,
                guild_id, name,
            )

        # Seed platform identities from Discord member rows already known to
        # SpryteAI. Discord snowflakes are reused as the player's positive ID;
        # Twitch-only players use the negative sequence created by the schema.
        await connection.execute(
            """
            INSERT INTO community_players (community_id, player_id, display_name)
            SELECT cg.community_id, u."UserID", MAX(u."UserName")
            FROM users u
            JOIN community_discord_guilds cg ON cg.guild_id = u."ServerID"
            GROUP BY cg.community_id, u."UserID"
            ON CONFLICT (community_id, player_id) DO NOTHING
            """
        )
        await connection.execute(
            """
            INSERT INTO community_player_identities
                (community_id, player_id, platform, platform_user_id, platform_login)
            SELECT cg.community_id, u."UserID", 'discord', u."UserID"::TEXT, MAX(u."UserName")
            FROM users u
            JOIN community_discord_guilds cg ON cg.guild_id = u."ServerID"
            GROUP BY cg.community_id, u."UserID"
            ON CONFLICT (community_id, platform, platform_user_id) DO NOTHING
            """
        )

    async def ensure_community_for_guild(
        self, guild_id: int, guild_name: str | None = None, owner_id: int | None = None
    ) -> int:
        guild_id = int(guild_id)
        row = await self.fetchrow(
            'SELECT community_id FROM community_discord_guilds WHERE guild_id=$1', guild_id
        )
        if row:
            return int(row["community_id"])
        name = str(guild_name or f"Discord {guild_id}")
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO communities (community_id, slug, name, owner_discord_user_id)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (community_id) DO NOTHING
                    """, guild_id, f"discord-{guild_id}", name, owner_id,
                )
                await connection.execute(
                    """
                    INSERT INTO community_discord_guilds (guild_id, community_id, guild_name, is_primary)
                    VALUES ($1, $1, $2, TRUE)
                    ON CONFLICT (guild_id) DO UPDATE SET guild_name=EXCLUDED.guild_name
                    """, guild_id, name,
                )
        return guild_id

    async def community_id_for_guild(self, guild: Any) -> int:
        guild_id = int(getattr(guild, "id", guild))
        row = await self.fetchrow(
            'SELECT community_id FROM community_discord_guilds WHERE guild_id=$1', guild_id
        )
        if row:
            cid = int(row["community_id"])
        else:
            cid = await self.ensure_community_for_guild(
                guild_id, getattr(guild, "name", None), getattr(getattr(guild, "owner", None), "id", None)
            )
        self.activate_community(cid)
        return cid

    async def primary_guild_id_for_community(self, community_id: int) -> int | None:
        value = await self.fetchval(
            """
            SELECT guild_id FROM community_discord_guilds
            WHERE community_id=$1
            ORDER BY is_primary DESC, created_at, guild_id
            LIMIT 1
            """, int(community_id),
        )
        return int(value) if value is not None else None

    async def get_community_record(self, community_id: int) -> asyncpg.Record | None:
        return await self.fetchrow('SELECT * FROM communities WHERE community_id=$1', int(community_id))

    async def get_community_config_by_id(self, community_id: int) -> dict[str, Any]:
        row = await self.fetchrow('SELECT config, features FROM communities WHERE community_id=$1', int(community_id))
        override = _json_object(row["config"], field="communities.config") if row else {}
        merged = _deep_merge(config, override)
        merged["community_id"] = int(community_id)
        if row:
            merged["features"] = _json_object(row["features"], field="communities.features")
        return merged

    async def get_community_config_for_guild(self, guild: Any) -> dict[str, Any]:
        cid = await self.community_id_for_guild(guild)
        return await self.get_community_config_by_id(cid)

    async def replace_community_override(
        self, community_id: int, override: dict[str, Any], *, changed_by: int | None = None
    ) -> None:
        payload = json.dumps(override)
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                old = await connection.fetchval('SELECT config FROM communities WHERE community_id=$1 FOR UPDATE', int(community_id))
                await connection.execute(
                    'INSERT INTO community_config_history (community_id, config, changed_by) VALUES ($1,$2::JSONB,$3)',
                    int(community_id), json.dumps(_json_object(old, field="communities.config")), changed_by,
                )
                await connection.execute(
                    'UPDATE communities SET config=$2::JSONB, updated_at=NOW() WHERE community_id=$1',
                    int(community_id), payload,
                )

    async def patch_community_override(
        self, community_id: int, patch: dict[str, Any], *, changed_by: int | None = None
    ) -> dict[str, Any]:
        row = await self.fetchrow('SELECT config FROM communities WHERE community_id=$1', int(community_id))
        current = _json_object(row["config"], field="communities.config") if row else {}
        updated = _deep_merge(current, patch)
        await self.replace_community_override(community_id, updated, changed_by=changed_by)
        return updated

    async def set_community_feature(self, community_id: int, feature: str, enabled: bool) -> None:
        await self.execute(
            """
            UPDATE communities
            SET features = jsonb_set(COALESCE(features, '{}'::JSONB), ARRAY[$2::TEXT], to_jsonb($3::BOOLEAN), TRUE),
                updated_at=NOW()
            WHERE community_id=$1
            """, int(community_id), str(feature), bool(enabled),
        )

    async def community_feature_enabled(self, community_id: int, feature: str, default: bool = True) -> bool:
        value = await self.fetchval(
            'SELECT features ->> $2 FROM communities WHERE community_id=$1', int(community_id), str(feature)
        )
        if value is None:
            return default
        return str(value).lower() in {'true', '1', 'yes', 'on'}

    async def resolve_discord_player(
        self, guild: Any, user: Any, *, display_name: str | None = None
    ) -> tuple[int, int]:
        cid = await self.community_id_for_guild(guild)
        user_id = int(getattr(user, "id", user))
        name = str(
            display_name
            or getattr(user, "display_name", None)
            or getattr(user, "name", None)
            or user_id
        )

        await self.execute(
            """
            INSERT INTO community_players (
                community_id,
                player_id,
                display_name
            )
            VALUES ($1, $2, $3)
            ON CONFLICT (community_id, player_id) DO UPDATE
            SET display_name = EXCLUDED.display_name,
                updated_at = NOW()
            """,
            cid,
            user_id,
            name,
        )

        await self.execute(
            """
            INSERT INTO community_player_identities (
                community_id,
                player_id,
                platform,
                platform_user_id,
                platform_login
            )
            VALUES ($1, $2, 'discord', $3, $4)
            ON CONFLICT (community_id, platform, platform_user_id) DO UPDATE
            SET player_id = EXCLUDED.player_id,
                platform_login = EXCLUDED.platform_login,
                linked_at = NOW()
            """,
            cid,
            user_id,
            str(user_id),
            name,
        )

        self.activate_community(cid)
        return cid, user_id

    async def resolve_twitch_player(
        self, community_id: int, twitch_user_id: str, twitch_login: str | None = None
    ) -> int:
        cid = int(community_id)
        twitch_user_id = str(twitch_user_id)
        row = await self.fetchrow(
            """
            SELECT player_id FROM community_player_identities
            WHERE community_id=$1 AND platform='twitch' AND platform_user_id=$2
            """, cid, twitch_user_id,
        )
        if row:
            self.activate_community(cid)
            return int(row["player_id"])
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                player_id = await connection.fetchval(
                    """
                    INSERT INTO community_players (community_id, display_name)
                    VALUES ($1,$2) RETURNING player_id
                    """, cid, twitch_login or twitch_user_id,
                )
                await connection.execute(
                    """
                    INSERT INTO community_player_identities
                        (community_id, player_id, platform, platform_user_id, platform_login)
                    VALUES ($1,$2,'twitch',$3,$4)
                    """, cid, int(player_id), twitch_user_id, twitch_login,
                )
        self.activate_community(cid)
        return int(player_id)

    async def get_overlay_token(self, community_id: int, overlay_type: str = "pokemon") -> str | None:
        value = await self.fetchval(
            """
            SELECT token
            FROM community_overlay_tokens
            WHERE community_id = $1 AND overlay_type = $2
            """,
            int(community_id),
            str(overlay_type),
        )
        return str(value) if value is not None else None

    async def get_or_create_overlay_token(
        self, community_id: int, overlay_type: str = "pokemon"
    ) -> str:
        cid = int(community_id)
        kind = str(overlay_type)
        existing = await self.get_overlay_token(cid, kind)
        if existing:
            return existing

        while True:
            token = secrets.token_urlsafe(32)
            try:
                value = await self.fetchval(
                    """
                    INSERT INTO community_overlay_tokens (community_id, overlay_type, token)
                    VALUES ($1, $2, $3)
                    ON CONFLICT (community_id, overlay_type) DO NOTHING
                    RETURNING token
                    """,
                    cid,
                    kind,
                    token,
                )
                if value is not None:
                    return str(value)
                existing = await self.get_overlay_token(cid, kind)
                if existing:
                    return existing
            except asyncpg.UniqueViolationError:
                continue

    async def rotate_overlay_token(
        self, community_id: int, overlay_type: str = "pokemon"
    ) -> str:
        cid = int(community_id)
        kind = str(overlay_type)
        while True:
            token = secrets.token_urlsafe(32)
            try:
                await self.execute(
                    """
                    INSERT INTO community_overlay_tokens (community_id, overlay_type, token, rotated_at)
                    VALUES ($1, $2, $3, NOW())
                    ON CONFLICT (community_id, overlay_type) DO UPDATE
                    SET token = EXCLUDED.token,
                        rotated_at = NOW()
                    """,
                    cid,
                    kind,
                    token,
                )
                return token
            except asyncpg.UniqueViolationError:
                continue

    async def create_twitch_link_code(
        self, guild: Any, discord_user: Any, ttl_seconds: int = 600
    ) -> str:
        cid, _ = await self.resolve_discord_player(guild, discord_user)
        user_id = int(getattr(discord_user, "id", discord_user))

        await self.execute(
            """
            DELETE FROM community_link_codes
            WHERE expires_at < NOW()
               OR (community_id = $1 AND discord_user_id = $2)
            """,
            cid,
            user_id,
        )

        ttl = max(60, int(ttl_seconds))

        while True:
            code = secrets.token_hex(3).upper()
            try:
                await self.execute(
                    """
                    INSERT INTO community_link_codes (
                        code,
                        community_id,
                        discord_user_id,
                        expires_at
                    )
                    VALUES (
                        $1,
                        $2,
                        $3,
                        NOW() + ($4::INTEGER * INTERVAL '1 second')
                    )
                    """,
                    code,
                    cid,
                    user_id,
                    ttl,
                )
                return code
            except asyncpg.UniqueViolationError:
                continue

    async def consume_twitch_link_code(
        self, code: str, twitch_user_id: str, twitch_login: str, *, expected_community_id: int | None = None
    ) -> tuple[int, int] | None:
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                if expected_community_id is None:
                    pending = await connection.fetchrow(
                        'DELETE FROM community_link_codes WHERE code=$1 AND expires_at>=NOW() RETURNING community_id, discord_user_id',
                        str(code).strip().upper(),
                    )
                else:
                    pending = await connection.fetchrow(
                        'DELETE FROM community_link_codes WHERE code=$1 AND community_id=$2 AND expires_at>=NOW() RETURNING community_id, discord_user_id',
                        str(code).strip().upper(), int(expected_community_id),
                    )
                if not pending:
                    return None
                cid = int(pending['community_id'])
                discord_id = int(pending['discord_user_id'])
                target_player = discord_id
                await connection.execute(
                    """
                    INSERT INTO community_players (community_id, player_id, display_name)
                    VALUES ($1,$2,$3) ON CONFLICT (community_id, player_id) DO NOTHING
                    """, cid, target_player, twitch_login,
                )
                source = await connection.fetchrow(
                    """
                    SELECT player_id FROM community_player_identities
                    WHERE community_id=$1 AND platform='twitch' AND platform_user_id=$2
                    FOR UPDATE
                    """, cid, str(twitch_user_id),
                )
                if source and int(source['player_id']) != target_player:
                    await self._merge_players(connection, cid, int(source['player_id']), target_player)
                await connection.execute(
                    """
                    INSERT INTO community_player_identities
                        (community_id, player_id, platform, platform_user_id, platform_login)
                    VALUES ($1,$2,'twitch',$3,$4)
                    ON CONFLICT (community_id, platform, platform_user_id) DO UPDATE
                    SET player_id=EXCLUDED.player_id, platform_login=EXCLUDED.platform_login, linked_at=NOW()
                    """, cid, target_player, str(twitch_user_id), twitch_login,
                )
        self.activate_community(cid)
        return cid, discord_id

    async def _merge_players(
        self, connection: asyncpg.Connection, community_id: int, source_player: int, target_player: int
    ) -> None:
        if source_player == target_player:
            return
        # Preserve every Pokémon. Conflicting UIDs are moved to the next free UID.
        rows = await connection.fetch(
            'SELECT uid FROM pokecord_poke_data WHERE community_id=$1 AND "ownerid"=$2 ORDER BY uid FOR UPDATE',
            community_id, source_player,
        )
        next_uid = int(await connection.fetchval(
            'SELECT COALESCE(MAX(uid),0)+1 FROM pokecord_poke_data WHERE community_id=$1 AND "ownerid"=$2',
            community_id, target_player,
        ))
        for row in rows:
            uid = int(row['uid'])
            conflict = await connection.fetchval(
                'SELECT 1 FROM pokecord_poke_data WHERE community_id=$1 AND "ownerid"=$2 AND uid=$3',
                community_id, target_player, uid,
            )
            new_uid = next_uid if conflict else uid
            if conflict:
                next_uid += 1
            await connection.execute(
                'UPDATE pokecord_poke_data SET "ownerid"=$3, uid=$4 WHERE community_id=$1 AND "ownerid"=$2 AND uid=$5',
                community_id, source_player, target_player, new_uid, uid,
            )
        # Pokédex: union entries, preserving earliest catch timestamp.
        await connection.execute(
            """
            INSERT INTO pokecord_pokedex (community_id,player_id,dex_id,name,first_caught_at)
            SELECT $1,$3,dex_id,name,first_caught_at FROM pokecord_pokedex WHERE community_id=$1 AND player_id=$2
            ON CONFLICT (community_id,player_id,dex_id) DO UPDATE
            SET first_caught_at=LEAST(pokecord_pokedex.first_caught_at,EXCLUDED.first_caught_at), name=EXCLUDED.name
            """, community_id, source_player, target_player,
        )
        await connection.execute('DELETE FROM pokecord_pokedex WHERE community_id=$1 AND player_id=$2', community_id, source_player)
        # Inventory: sum quantities.
        await connection.execute(
            """
            INSERT INTO pokecord_inventory (community_id,player_id,item_name,quantity,item_api_id,purchase_cost,sprite_url)
            SELECT $1,$3,item_name,quantity,item_api_id,purchase_cost,sprite_url
            FROM pokecord_inventory WHERE community_id=$1 AND player_id=$2
            ON CONFLICT (community_id,player_id,item_name) DO UPDATE
            SET quantity=pokecord_inventory.quantity+EXCLUDED.quantity, updated_at=NOW()
            """, community_id, source_player, target_player,
        )
        await connection.execute('DELETE FROM pokecord_inventory WHERE community_id=$1 AND player_id=$2', community_id, source_player)
        # Badges: keep highest win count and earliest first win.
        await connection.execute(
            """
            INSERT INTO pokecord_gym_badges (community_id,player_id,region,leader,badge,wins,first_won_at,last_won_at)
            SELECT $1,$3,region,leader,badge,wins,first_won_at,last_won_at
            FROM pokecord_gym_badges WHERE community_id=$1 AND player_id=$2
            ON CONFLICT (community_id,player_id,region,leader) DO UPDATE
            SET wins=GREATEST(pokecord_gym_badges.wins,EXCLUDED.wins),
                first_won_at=LEAST(pokecord_gym_badges.first_won_at,EXCLUDED.first_won_at),
                last_won_at=GREATEST(pokecord_gym_badges.last_won_at,EXCLUDED.last_won_at)
            """, community_id, source_player, target_player,
        )
        await connection.execute('DELETE FROM pokecord_gym_badges WHERE community_id=$1 AND player_id=$2', community_id, source_player)
        # Species mastery: sum counters and XP, keeping the strongest level.
        mastery_rows = await connection.fetch(
            'SELECT * FROM pokecord_species_mastery WHERE community_id=$1 AND player_id=$2',
            community_id, source_player,
        )
        for row in mastery_rows:
            await connection.execute(
                """
                INSERT INTO pokecord_species_mastery(
                    community_id,player_id,dex_id,species_name,catches,shiny_catches,battles,wins,
                    gym_wins,evolutions,raid_wins,mastery_xp,mastery_level,first_seen_at,updated_at
                ) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,NOW())
                ON CONFLICT(community_id,player_id,dex_id) DO UPDATE SET
                    species_name=EXCLUDED.species_name,
                    catches=pokecord_species_mastery.catches+EXCLUDED.catches,
                    shiny_catches=pokecord_species_mastery.shiny_catches+EXCLUDED.shiny_catches,
                    battles=pokecord_species_mastery.battles+EXCLUDED.battles,
                    wins=pokecord_species_mastery.wins+EXCLUDED.wins,
                    gym_wins=pokecord_species_mastery.gym_wins+EXCLUDED.gym_wins,
                    evolutions=pokecord_species_mastery.evolutions+EXCLUDED.evolutions,
                    raid_wins=pokecord_species_mastery.raid_wins+EXCLUDED.raid_wins,
                    mastery_xp=pokecord_species_mastery.mastery_xp+EXCLUDED.mastery_xp,
                    mastery_level=GREATEST(pokecord_species_mastery.mastery_level,EXCLUDED.mastery_level),
                    first_seen_at=LEAST(pokecord_species_mastery.first_seen_at,EXCLUDED.first_seen_at),
                    updated_at=NOW()
                """,
                community_id,target_player,row['dex_id'],row['species_name'],row['catches'],row['shiny_catches'],
                row['battles'],row['wins'],row['gym_wins'],row['evolutions'],row['raid_wins'],row['mastery_xp'],
                row['mastery_level'],row['first_seen_at'],
            )
        await connection.execute(
            'DELETE FROM pokecord_species_mastery WHERE community_id=$1 AND player_id=$2',
            community_id, source_player,
        )

        # Shared-world resources: preserve all earned/spent material history.
        source_resources = await connection.fetchrow(
            'SELECT * FROM community_player_resources WHERE community_id=$1 AND player_id=$2 FOR UPDATE',
            community_id, source_player,
        )
        if source_resources is not None:
            await connection.execute(
                """
                INSERT INTO community_player_resources(
                    community_id,player_id,materials,lifetime_earned,lifetime_spent,last_center_heal_at,updated_at
                ) VALUES($1,$2,$3,$4,$5,$6,NOW())
                ON CONFLICT(community_id,player_id) DO UPDATE SET
                    materials=community_player_resources.materials+EXCLUDED.materials,
                    lifetime_earned=community_player_resources.lifetime_earned+EXCLUDED.lifetime_earned,
                    lifetime_spent=community_player_resources.lifetime_spent+EXCLUDED.lifetime_spent,
                    last_center_heal_at=GREATEST(community_player_resources.last_center_heal_at,EXCLUDED.last_center_heal_at),
                    updated_at=NOW()
                """,
                community_id,target_player,source_resources['materials'],source_resources['lifetime_earned'],
                source_resources['lifetime_spent'],source_resources['last_center_heal_at'],
            )
            await connection.execute(
                'DELETE FROM community_player_resources WHERE community_id=$1 AND player_id=$2',
                community_id, source_player,
            )

        # Player economy is platform-neutral. Merge Twitch/Discord balances.
        source_wallet = await connection.fetchrow(
            'SELECT * FROM player_wallets WHERE community_id=$1 AND player_id=$2 FOR UPDATE',
            community_id, source_player,
        )
        if source_wallet is not None:
            await connection.execute(
                """
                INSERT INTO player_wallets(community_id,player_id,credits,lifetime_earned,lifetime_spent,updated_at)
                VALUES($1,$2,$3,$4,$5,NOW())
                ON CONFLICT(community_id,player_id) DO UPDATE SET
                    credits=player_wallets.credits+EXCLUDED.credits,
                    lifetime_earned=player_wallets.lifetime_earned+EXCLUDED.lifetime_earned,
                    lifetime_spent=player_wallets.lifetime_spent+EXCLUDED.lifetime_spent,
                    updated_at=NOW()
                """,
                community_id,target_player,source_wallet['credits'],source_wallet['lifetime_earned'],source_wallet['lifetime_spent'],
            )
            await connection.execute(
                'DELETE FROM player_wallets WHERE community_id=$1 AND player_id=$2',
                community_id, source_player,
            )

        # Keep this community's UID allocator ahead of all Pokémon now owned by the target player.
        max_uid = int(await connection.fetchval(
            'SELECT COALESCE(MAX(uid),0) FROM pokecord_poke_data WHERE community_id=$1 AND "ownerid"=$2',
            community_id, target_player,
        ) or 0)
        await connection.execute(
            '''
            INSERT INTO pokecord_user_state (community_id, "ownerid", "next_uid")
            VALUES ($1, $2, $3)
            ON CONFLICT (community_id, "ownerid") DO UPDATE
            SET "next_uid" = GREATEST(pokecord_user_state."next_uid", EXCLUDED."next_uid")
            ''',
            community_id, target_player, max_uid + 1,
        )
        await connection.execute(
            'DELETE FROM community_players WHERE community_id=$1 AND player_id=$2', community_id, source_player
        )
        await connection.execute('DELETE FROM pokecord_user_state WHERE community_id=$1 AND "ownerid"=$2', community_id, source_player)

    async def discord_id_for_twitch(self, community_id: int, twitch_user_id: str) -> int | None:
        value = await self.fetchval(
            """
            SELECT d.platform_user_id
            FROM community_player_identities t
            JOIN community_player_identities d
              ON d.community_id=t.community_id AND d.player_id=t.player_id AND d.platform='discord'
            WHERE t.community_id=$1 AND t.platform='twitch' AND t.platform_user_id=$2
            """, int(community_id), str(twitch_user_id),
        )
        return int(value) if value is not None else None

    async def unlink_twitch_for_discord(self, community_id: int, discord_user_id: int) -> bool:
        result = await self.execute(
            '''
            DELETE FROM community_player_identities t
            USING community_player_identities d
            WHERE t.community_id=$1
              AND d.community_id=t.community_id
              AND d.player_id=t.player_id
              AND d.platform='discord'
              AND d.platform_user_id=$2
              AND t.platform='twitch'
            ''',
            int(community_id), str(int(discord_user_id)),
        )
        try:
            return int(str(result).split()[-1]) > 0
        except (ValueError, IndexError):
            return False

    async def list_twitch_links(self, community_id: int) -> list[asyncpg.Record]:
        return await self.fetch(
            '''
            SELECT d.platform_user_id AS discord_user_id,
                   t.platform_user_id AS twitch_user_id,
                   t.platform_login AS twitch_login,
                   t.player_id
            FROM community_player_identities t
            JOIN community_player_identities d
              ON d.community_id=t.community_id
             AND d.player_id=t.player_id
             AND d.platform='discord'
            WHERE t.community_id=$1 AND t.platform='twitch'
            ORDER BY t.linked_at
            ''',
            int(community_id),
        )

    async def unbind_twitch_channel(self, community_id: int) -> None:
        await self.execute(
            'UPDATE community_twitch_channels SET enabled=FALSE, updated_at=NOW() WHERE community_id=$1',
            int(community_id),
        )

    async def bind_twitch_channel(
        self, community_id: int, broadcaster_user_id: str, broadcaster_login: str,
        broadcaster_display_name: str | None, oauth_account: str
    ) -> None:
        await self.execute(
            """
            INSERT INTO community_twitch_channels
                (community_id,broadcaster_user_id,broadcaster_login,broadcaster_display_name,oauth_account)
            VALUES ($1,$2,$3,$4,$5)
            ON CONFLICT (community_id) DO UPDATE
            SET broadcaster_user_id=EXCLUDED.broadcaster_user_id,
                broadcaster_login=EXCLUDED.broadcaster_login,
                broadcaster_display_name=EXCLUDED.broadcaster_display_name,
                oauth_account=EXCLUDED.oauth_account, enabled=TRUE, updated_at=NOW()
            """, int(community_id), str(broadcaster_user_id), str(broadcaster_login), broadcaster_display_name, str(oauth_account),
        )

    async def twitch_channel_for_community(self, community_id: int) -> asyncpg.Record | None:
        return await self.fetchrow('SELECT * FROM community_twitch_channels WHERE community_id=$1 AND enabled=TRUE', int(community_id))

    async def community_for_twitch_broadcaster(self, broadcaster_user_id: str) -> int | None:
        value = await self.fetchval(
            'SELECT community_id FROM community_twitch_channels WHERE broadcaster_user_id=$1 AND enabled=TRUE',
            str(broadcaster_user_id),
        )
        return int(value) if value is not None else None

    async def list_twitch_communities(self) -> list[asyncpg.Record]:
        return await self.fetch(
            '''
            SELECT tc.*
            FROM community_twitch_channels tc
            JOIN communities c ON c.community_id=tc.community_id
            WHERE tc.enabled=TRUE
              AND c.enabled=TRUE
              AND COALESCE((c.features ->> 'twitch')::BOOLEAN, TRUE)=TRUE
            ORDER BY tc.community_id
            '''
        )

    async def ensure_world_state(self, community_id: int) -> asyncpg.Record:
        row = await self.fetchrow(
            '''
            INSERT INTO community_world_state (community_id)
            VALUES ($1)
            ON CONFLICT (community_id) DO UPDATE SET community_id=EXCLUDED.community_id
            RETURNING *
            ''',
            int(community_id),
        )
        if row is None:
            raise RuntimeError(f"Unable to initialize world state for community {community_id}")
        return row

    async def get_world_state(self, community_id: int) -> asyncpg.Record:
        row = await self.fetchrow(
            'SELECT * FROM community_world_state WHERE community_id=$1', int(community_id)
        )
        return row if row is not None else await self.ensure_world_state(int(community_id))

    async def update_world_state(self, community_id: int, **changes: Any) -> asyncpg.Record:
        allowed = {
            'region', 'location', 'weather', 'day_phase', 'season',
            'invasion_faction', 'invasion_progress', 'modifiers',
        }
        filtered = {key: value for key, value in changes.items() if key in allowed}
        if not filtered:
            return await self.get_world_state(community_id)
        await self.ensure_world_state(community_id)
        columns: list[str] = []
        values: list[Any] = [int(community_id)]
        for index, (key, value) in enumerate(filtered.items(), start=2):
            if key == 'invasion_progress':
                value = max(0, min(100, int(value)))
            if key == 'modifiers':
                value = json.dumps(value if isinstance(value, dict) else {})
                columns.append(f'{key}=${index}::JSONB')
            else:
                columns.append(f'{key}=${index}')
            values.append(value)
        query = (
            'UPDATE community_world_state SET '
            + ', '.join(columns)
            + ', updated_at=NOW() WHERE community_id=$1 RETURNING *'
        )
        row = await self.fetchrow(query, *values)
        if row is None:
            raise RuntimeError('Unable to update community world state')
        return row

    async def add_world_event(
        self,
        community_id: int,
        event_type: str,
        title: str,
        *,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
        duration_seconds: int | None = None,
        active: bool | None = None,
    ) -> asyncpg.Record:
        await self.ensure_world_state(community_id)
        is_active = bool(duration_seconds is not None) if active is None else bool(active)
        row = await self.fetchrow(
            """
            INSERT INTO community_world_events
                (community_id,event_type,title,description,metadata,ends_at,active)
            VALUES (
                $1,$2,$3,$4,$5::JSONB,
                CASE WHEN $6::BIGINT IS NULL THEN NULL
                     ELSE NOW() + ($6::TEXT || ' seconds')::INTERVAL END,
                $7
            )
            RETURNING *
            """,
            int(community_id), str(event_type), str(title), description,
            json.dumps(metadata or {}),
            int(duration_seconds) if duration_seconds is not None else None,
            is_active,
        )
        if row is None:
            raise RuntimeError('Unable to create world event')
        return row

    async def get_world_events(
        self, community_id: int, *, limit: int = 10, active_only: bool = False
    ) -> list[asyncpg.Record]:
        safe_limit = max(1, min(int(limit), 50))
        if active_only:
            return await self.fetch(
                '''
                SELECT * FROM community_world_events
                WHERE community_id=$1
                  AND active=TRUE
                  AND (ends_at IS NULL OR ends_at > NOW())
                ORDER BY starts_at DESC
                LIMIT $2
                ''',
                int(community_id), safe_limit,
            )
        return await self.fetch(
            '''
            SELECT * FROM community_world_events
            WHERE community_id=$1
            ORDER BY created_at DESC
            LIMIT $2
            ''',
            int(community_id), safe_limit,
        )

    async def get_active_world_effects(self, community_id: int) -> dict[str, Any]:
        effects: dict[str, Any] = {
            'shiny_multiplier': 1.0,
            'research_multiplier': 1.0,
            'materials_multiplier': 1.0,
            'rarity_multipliers': {},
        }
        rows = await self.get_world_events(community_id, limit=50, active_only=True)
        for row in rows:
            metadata = _json_object(row['metadata'], field='community_world_events.metadata')
            raw = metadata.get('effects', {})
            if not isinstance(raw, dict):
                continue
            for key in ('shiny_multiplier', 'research_multiplier', 'materials_multiplier'):
                try:
                    multiplier = float(raw.get(key, 1.0))
                except (TypeError, ValueError):
                    multiplier = 1.0
                effects[key] = max(0.1, min(20.0, float(effects[key]) * multiplier))
            rarity = raw.get('rarity_multipliers', {})
            if isinstance(rarity, dict):
                target = effects['rarity_multipliers']
                for tier, value in rarity.items():
                    try:
                        multiplier = float(value)
                    except (TypeError, ValueError):
                        continue
                    key = str(tier).lower()
                    target[key] = max(0.0, min(20.0, float(target.get(key, 1.0)) * multiplier))
        return effects

    async def record_world_activity(
        self,
        community_id: int,
        activity_type: str,
        *,
        research_xp: int = 0,
        activity_score: int = 1,
        amount: int = 1,
    ) -> asyncpg.Record:
        await self.ensure_world_state(community_id)
        activity_type = str(activity_type).lower().strip()
        research_facility = await self.get_facility_level(community_id, 'research-lab')
        research_multiplier = 1.0 + (max(0, research_facility - 1) * 0.05)
        timed_effects = await self.get_active_world_effects(community_id)
        research_multiplier *= float(timed_effects.get('research_multiplier', 1.0) or 1.0)
        research_xp = max(0, int(round(int(research_xp) * research_multiplier)))
        counter = {
            'catch': 'catch_count',
            'battle': 'battle_count',
            'raid': 'raid_count',
        }.get(activity_type)
        counter_sql = f', {counter}={counter}+$4' if counter else ''
        async with self.tenant_connection(int(community_id)) as connection:
            async with connection.transaction():
                previous = await connection.fetchrow(
                    'SELECT research_level,research_xp FROM community_world_state WHERE community_id=$1 FOR UPDATE',
                    int(community_id),
                )
                old_level = int(previous['research_level']) if previous else 1
                row = await connection.fetchrow(
                    f'''
                    UPDATE community_world_state
                    SET research_xp=research_xp+$2,
                        activity_score=activity_score+$3
                        {counter_sql},
                        research_level=LEAST(20, 1 + ((research_xp+$2) / 250)::INTEGER),
                        updated_at=NOW()
                    WHERE community_id=$1
                    RETURNING *
                    ''',
                    int(community_id), max(0, int(research_xp)),
                    max(0, int(activity_score)), max(0, int(amount)),
                )
                if row is None:
                    raise RuntimeError('Unable to update community world activity')
                new_level = int(row['research_level'])
                if new_level > old_level:
                    await connection.execute(
                        '''
                        INSERT INTO community_world_events
                            (community_id,event_type,title,description,metadata,active)
                        VALUES ($1,'research-level',$2,$3,$4::JSONB,FALSE)
                        ''',
                        int(community_id),
                        f'Research Level {new_level} reached!',
                        'Community activity advanced the Research Lab and unlocked future world systems.',
                        json.dumps({'old_level': old_level, 'new_level': new_level}),
                    )
                return row

    @staticmethod
    def facility_upgrade_cost(level: int) -> int:
        """World Materials required to advance from *level* to level+1."""
        return max(100, min(900, int(level) * 100))

    async def ensure_facilities(self, community_id: int) -> None:
        await self.execute(
            """
            INSERT INTO community_facilities (community_id, facility_key)
            SELECT $1, key
            FROM unnest($2::TEXT[]) AS key
            ON CONFLICT (community_id, facility_key) DO NOTHING
            """,
            int(community_id),
            [
                'pokemon-center', 'poke-mart', 'research-lab', 'day-care',
                'safari-zone', 'battle-tower', 'community-gym',
            ],
        )

    async def get_facilities(self, community_id: int) -> list[asyncpg.Record]:
        await self.ensure_facilities(community_id)
        return await self.fetch(
            """SELECT * FROM community_facilities
               WHERE community_id=$1 ORDER BY facility_key""",
            int(community_id),
        )

    async def get_facility(self, community_id: int, facility_key: str) -> asyncpg.Record:
        await self.ensure_facilities(community_id)
        row = await self.fetchrow(
            """SELECT * FROM community_facilities
               WHERE community_id=$1 AND facility_key=$2""",
            int(community_id), str(facility_key),
        )
        if row is None:
            raise ValueError(f'Unknown facility: {facility_key}')
        return row

    async def get_facility_level(self, community_id: int, facility_key: str) -> int:
        row = await self.get_facility(community_id, facility_key)
        return max(1, min(10, int(row['level'])))

    async def get_player_wallet(self, community_id: int, player_id: int) -> asyncpg.Record:
        row = await self.fetchrow(
            """
            INSERT INTO player_wallets (community_id, player_id)
            VALUES ($1, $2)
            ON CONFLICT (community_id, player_id) DO UPDATE
            SET updated_at = player_wallets.updated_at
            RETURNING *
            """,
            int(community_id), int(player_id),
        )
        if row is None:
            raise RuntimeError("Unable to initialize player wallet")
        return row

    async def change_player_credits(
        self, community_id: int, player_id: int, amount: int
    ) -> asyncpg.Record:
        await self.get_player_wallet(community_id, player_id)
        delta = int(amount)
        row = await self.fetchrow(
            """
            UPDATE player_wallets
            SET credits = GREATEST(0, credits + $3),
                lifetime_earned = lifetime_earned + CASE WHEN $3 > 0 THEN $3 ELSE 0 END,
                lifetime_spent = lifetime_spent + CASE WHEN $3 < 0 THEN LEAST(credits, -$3) ELSE 0 END,
                updated_at = NOW()
            WHERE community_id=$1 AND player_id=$2
            RETURNING *
            """,
            int(community_id), int(player_id), delta,
        )
        if row is None:
            raise RuntimeError("Unable to update player wallet")
        return row

    async def spend_player_credits(
        self, community_id: int, player_id: int, amount: int, *, connection: asyncpg.Connection | None = None
    ) -> asyncpg.Record | None:
        cost = max(0, int(amount))
        await self.get_player_wallet(community_id, player_id)
        executor = connection or self.pool
        return await executor.fetchrow(
            """
            UPDATE player_wallets
            SET credits=credits-$3, lifetime_spent=lifetime_spent+$3, updated_at=NOW()
            WHERE community_id=$1 AND player_id=$2 AND credits >= $3
            RETURNING *
            """,
            int(community_id), int(player_id), cost,
        )

    async def transfer_player_credits(
        self, community_id: int, from_player_id: int, to_player_id: int, amount: int
    ) -> int:
        requested = max(0, int(amount))
        if requested <= 0 or int(from_player_id) == int(to_player_id):
            return 0
        await self.get_player_wallet(community_id, from_player_id)
        await self.get_player_wallet(community_id, to_player_id)
        async with self.tenant_connection(int(community_id)) as connection:
            async with connection.transaction():
                source = await connection.fetchrow(
                    "SELECT credits FROM player_wallets WHERE community_id=$1 AND player_id=$2 FOR UPDATE",
                    int(community_id), int(from_player_id),
                )
                actual = min(requested, int(source["credits"] or 0) if source else 0)
                if actual <= 0:
                    return 0
                await connection.execute(
                    """UPDATE player_wallets SET credits=credits-$3,lifetime_spent=lifetime_spent+$3,updated_at=NOW()
                       WHERE community_id=$1 AND player_id=$2""",
                    int(community_id), int(from_player_id), actual,
                )
                await connection.execute(
                    """UPDATE player_wallets SET credits=credits+$3,lifetime_earned=lifetime_earned+$3,updated_at=NOW()
                       WHERE community_id=$1 AND player_id=$2""",
                    int(community_id), int(to_player_id), actual,
                )
                return actual

    async def get_player_world_resources(
        self, community_id: int, player_id: int
    ) -> asyncpg.Record:
        row = await self.fetchrow(
            """
            INSERT INTO community_player_resources (community_id, player_id)
            VALUES ($1,$2)
            ON CONFLICT (community_id, player_id) DO UPDATE
            SET player_id=EXCLUDED.player_id
            RETURNING *
            """,
            int(community_id), int(player_id),
        )
        if row is None:
            raise RuntimeError('Unable to initialize world resources')
        return row

    async def award_world_materials(
        self, community_id: int, player_id: int, amount: int
    ) -> asyncpg.Record:
        amount = max(0, int(amount))
        base_amount = amount
        timed_effects = await self.get_active_world_effects(community_id)
        material_multiplier = max(0.1, float(timed_effects.get('materials_multiplier', 1.0) or 1.0))
        amount = max(1, int(round(base_amount * material_multiplier))) if base_amount > 0 else 0
        row = await self.fetchrow(
            """
            INSERT INTO community_player_resources
                (community_id,player_id,materials,lifetime_earned)
            VALUES ($1,$2,$3,$3)
            ON CONFLICT (community_id,player_id) DO UPDATE
            SET materials=community_player_resources.materials+EXCLUDED.materials,
                lifetime_earned=community_player_resources.lifetime_earned+EXCLUDED.lifetime_earned,
                updated_at=NOW()
            RETURNING *
            """,
            int(community_id), int(player_id), amount,
        )
        if row is None:
            raise RuntimeError('Unable to award World Materials')
        return row

    async def contribute_to_facility(
        self, community_id: int, player_id: int, facility_key: str, amount: int
    ) -> dict[str, Any]:
        amount = max(1, int(amount))
        await self.ensure_facilities(community_id)
        await self.get_player_world_resources(community_id, player_id)
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                resource = await connection.fetchrow(
                    """SELECT * FROM community_player_resources
                       WHERE community_id=$1 AND player_id=$2 FOR UPDATE""",
                    int(community_id), int(player_id),
                )
                facility = await connection.fetchrow(
                    """SELECT * FROM community_facilities
                       WHERE community_id=$1 AND facility_key=$2 FOR UPDATE""",
                    int(community_id), str(facility_key),
                )
                if facility is None:
                    raise ValueError(f'Unknown facility: {facility_key}')
                balance = int(resource['materials'] or 0) if resource else 0
                old_level = int(facility['level'])
                if old_level >= 10:
                    raise ValueError('That facility is already at the maximum level.')
                current_xp = int(facility['facility_xp'])
                remaining_to_max = max(0, self.facility_upgrade_cost(old_level) - current_xp)
                for pending_level in range(old_level + 1, 10):
                    remaining_to_max += self.facility_upgrade_cost(pending_level)
                contributed = min(amount, remaining_to_max)
                if balance < contributed:
                    raise ValueError(f'You only have {balance:,} World Materials.')
                level = old_level
                xp = current_xp + contributed
                while level < 10:
                    cost = self.facility_upgrade_cost(level)
                    if xp < cost:
                        break
                    xp -= cost
                    level += 1
                if level >= 10:
                    xp = 0
                await connection.execute(
                    """UPDATE community_player_resources
                       SET materials=materials-$3,
                           lifetime_spent=lifetime_spent+$3,
                           updated_at=NOW()
                       WHERE community_id=$1 AND player_id=$2""",
                    int(community_id), int(player_id), contributed,
                )
                updated = await connection.fetchrow(
                    """UPDATE community_facilities
                       SET level=$3,facility_xp=$4,
                           lifetime_contributions=lifetime_contributions+$5,
                           updated_at=NOW()
                       WHERE community_id=$1 AND facility_key=$2
                       RETURNING *""",
                    int(community_id), str(facility_key), level, xp, contributed,
                )
                if level > old_level:
                    await connection.execute(
                        """INSERT INTO community_world_events
                           (community_id,event_type,title,description,metadata,active)
                           VALUES ($1,'facility-upgrade',$2,$3,$4::JSONB,FALSE)""",
                        int(community_id),
                        f'{str(facility_key).replace("-", " ").title()} reached Level {level}!',
                        'Community contributions unlocked a stronger permanent facility benefit.',
                        json.dumps({
                            'facility': str(facility_key),
                            'old_level': old_level,
                            'new_level': level,
                            'contributor_player_id': int(player_id),
                        }),
                    )
                remaining = balance - contributed
                return {
                    'facility': updated,
                    'old_level': old_level,
                    'new_level': level,
                    'levels_gained': level - old_level,
                    'remaining_materials': remaining,
                    'contributed': contributed,
                    'next_cost': None if level >= 10 else self.facility_upgrade_cost(level),
                }

    async def get_active_outbreak(self, community_id: int) -> asyncpg.Record | None:
        await self.execute(
            """UPDATE community_outbreaks SET active=FALSE
               WHERE community_id=$1 AND active=TRUE AND ends_at<=NOW()""",
            int(community_id),
        )
        return await self.fetchrow(
            """SELECT * FROM community_outbreaks
               WHERE community_id=$1 AND active=TRUE AND ends_at>NOW()
               ORDER BY starts_at DESC LIMIT 1""",
            int(community_id),
        )

    async def start_outbreak(
        self,
        community_id: int,
        dex_id: int,
        species_name: str,
        *,
        duration_seconds: int = 1800,
        encounter_chance: float = 0.35,
        shiny_multiplier: float = 1.5,
        trigger_type: str = 'manual',
        metadata: dict[str, Any] | None = None,
    ) -> asyncpg.Record:
        duration_seconds = max(300, min(int(duration_seconds), 86_400))
        encounter_chance = max(0.05, min(0.95, float(encounter_chance)))
        shiny_multiplier = max(0.1, min(20.0, float(shiny_multiplier)))
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    """UPDATE community_outbreaks SET active=FALSE
                       WHERE community_id=$1 AND active=TRUE""",
                    int(community_id),
                )
                row = await connection.fetchrow(
                    """
                    INSERT INTO community_outbreaks
                        (community_id,dex_id,species_name,encounter_chance,shiny_multiplier,
                         trigger_type,ends_at,metadata)
                    VALUES ($1,$2,$3,$4,$5,$6,NOW()+($7::TEXT||' seconds')::INTERVAL,$8::JSONB)
                    RETURNING *
                    """,
                    int(community_id), int(dex_id), str(species_name), encounter_chance,
                    shiny_multiplier, str(trigger_type), duration_seconds,
                    json.dumps(metadata or {}),
                )
                await connection.execute(
                    """INSERT INTO community_world_events
                       (community_id,event_type,title,description,metadata,ends_at)
                       VALUES ($1,'mass-outbreak',$2,$3,$4::JSONB,$5)""",
                    int(community_id),
                    f'{str(species_name).replace("-", " ").title()} Mass Outbreak!',
                    'The local ecosystem shifted. This species is appearing far more often for a limited time.',
                    json.dumps({
                        'outbreak_id': int(row['outbreak_id']),
                        'dex_id': int(dex_id),
                        'species_name': str(species_name),
                        'encounter_chance': encounter_chance,
                        'shiny_multiplier': shiny_multiplier,
                        'trigger_type': str(trigger_type),
                    }),
                    row['ends_at'],
                )
                return row

    async def end_outbreak(self, community_id: int) -> asyncpg.Record | None:
        row = await self.fetchrow(
            """UPDATE community_outbreaks SET active=FALSE
               WHERE outbreak_id=(
                   SELECT outbreak_id FROM community_outbreaks
                   WHERE community_id=$1 AND active=TRUE
                   ORDER BY starts_at DESC LIMIT 1
               ) RETURNING *""",
            int(community_id),
        )
        if row is not None:
            await self.add_world_event(
                int(community_id), 'outbreak-ended',
                f"{str(row['species_name']).replace('-', ' ').title()} outbreak ended",
                description=f"The outbreak ended after {int(row['catch_count']):,} community catches.",
                metadata={'outbreak_id': int(row['outbreak_id']), 'catch_count': int(row['catch_count'])},
            )
        return row

    async def record_outbreak_catch(
        self, community_id: int, outbreak_id: int
    ) -> asyncpg.Record | None:
        row = await self.fetchrow(
            """UPDATE community_outbreaks
               SET catch_count=catch_count+1
               WHERE community_id=$1 AND outbreak_id=$2 AND active=TRUE AND ends_at>NOW()
               RETURNING *""",
            int(community_id), int(outbreak_id),
        )
        if row is not None and int(row['catch_count']) in {10, 25, 50, 100}:
            await self.add_world_event(
                int(community_id), 'outbreak-milestone',
                f"Outbreak milestone: {int(row['catch_count'])} catches!",
                description=(
                    f"The community has caught {int(row['catch_count'])} "
                    f"{str(row['species_name']).replace('-', ' ').title()} during this outbreak."
                ),
                metadata={'outbreak_id': int(outbreak_id), 'catch_count': int(row['catch_count'])},
            )
        return row

    async def heal_at_pokemon_center(
        self, community_id: int, player_id: int
    ) -> dict[str, Any]:
        level = await self.get_facility_level(community_id, 'pokemon-center')
        cooldown_hours = max(6, 24 - ((level - 1) * 2))
        await self.get_player_world_resources(community_id, player_id)
        async with self.pool.acquire() as connection:
            async with connection.transaction():
                resource = await connection.fetchrow(
                    """SELECT *,NOW() AS db_now FROM community_player_resources
                       WHERE community_id=$1 AND player_id=$2 FOR UPDATE""",
                    int(community_id), int(player_id),
                )
                last = resource['last_center_heal_at'] if resource else None
                now = resource['db_now'] if resource else None
                if last is not None and now is not None:
                    elapsed = (now - last).total_seconds()
                    cooldown = cooldown_hours * 3600
                    if elapsed < cooldown:
                        return {
                            'healed': False,
                            'reason': 'cooldown',
                            'cooldown_seconds': int(cooldown - elapsed),
                            'facility_level': level,
                            'pokemon_count': 0,
                        }
                status = await connection.execute(
                    """UPDATE pokecord_poke_data
                       SET "battle_hp"="hp","status"=NULL,"status_turns"=0
                       WHERE community_id=$1 AND "ownerid"=$2""",
                    int(community_id), int(player_id),
                )
                count = int(status.split()[-1]) if status and status.split()[-1].isdigit() else 0
                if count <= 0:
                    return {
                        'healed': False,
                        'reason': 'no-pokemon',
                        'cooldown_seconds': 0,
                        'facility_level': level,
                        'pokemon_count': 0,
                    }
                await connection.execute(
                    """UPDATE community_player_resources
                       SET last_center_heal_at=NOW(),updated_at=NOW()
                       WHERE community_id=$1 AND player_id=$2""",
                    int(community_id), int(player_id),
                )
                return {
                    'healed': True,
                    'reason': 'healed',
                    'cooldown_seconds': cooldown_hours * 3600,
                    'facility_level': level,
                    'pokemon_count': count,
                }

    async def ensure_pokemon_profile(
        self,
        community_id: int,
        owner_id: int,
        uid: int,
        *,
        dex_id: int,
        species_name: str,
        personality: str,
        temperament: str,
        origin_platform: str = 'discord',
        origin_location: str | None = None,
        origin_weather: str | None = None,
        origin_event: str | None = None,
    ) -> asyncpg.Record:
        row = await self.fetchrow(
            '''
            INSERT INTO pokecord_pokemon_profiles
                (community_id,ownerid,uid,dex_id,species_name,personality,temperament,
                 origin_platform,origin_location,origin_weather,origin_event)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
            ON CONFLICT (community_id,ownerid,uid) DO UPDATE
            SET dex_id=EXCLUDED.dex_id,
                species_name=EXCLUDED.species_name,
                origin_location=COALESCE(pokecord_pokemon_profiles.origin_location,EXCLUDED.origin_location),
                origin_weather=COALESCE(pokecord_pokemon_profiles.origin_weather,EXCLUDED.origin_weather),
                updated_at=NOW()
            RETURNING *
            ''',
            int(community_id), int(owner_id), int(uid), int(dex_id), str(species_name),
            str(personality), str(temperament), str(origin_platform), origin_location,
            origin_weather, origin_event,
        )
        if row is None:
            raise RuntimeError('Unable to initialize Pokémon personality profile')
        return row

    async def get_pokemon_profile(
        self, community_id: int, owner_id: int, uid: int
    ) -> asyncpg.Record | None:
        return await self.fetchrow(
            '''SELECT * FROM pokecord_pokemon_profiles
               WHERE community_id=$1 AND ownerid=$2 AND uid=$3''',
            int(community_id), int(owner_id), int(uid),
        )

    async def record_pokemon_memory(
        self,
        community_id: int,
        owner_id: int,
        uid: int,
        event_type: str,
        summary: str,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> asyncpg.Record:
        row = await self.fetchrow(
            '''
            INSERT INTO pokecord_pokemon_memories
                (community_id,ownerid,uid,event_type,summary,metadata)
            VALUES ($1,$2,$3,$4,$5,$6::JSONB)
            RETURNING *
            ''',
            int(community_id), int(owner_id), int(uid), str(event_type), str(summary),
            json.dumps(metadata or {}),
        )
        if row is None:
            raise RuntimeError('Unable to record Pokémon memory')
        return row

    async def get_pokemon_memories(
        self, community_id: int, owner_id: int, uid: int, *, limit: int = 10
    ) -> list[asyncpg.Record]:
        return await self.fetch(
            '''
            SELECT * FROM pokecord_pokemon_memories
            WHERE community_id=$1 AND ownerid=$2 AND uid=$3
            ORDER BY created_at DESC,memory_id DESC
            LIMIT $4
            ''',
            int(community_id), int(owner_id), int(uid), max(1, min(int(limit), 25)),
        )

    async def add_pokemon_bond(
        self, community_id: int, owner_id: int, uid: int, amount: int
    ) -> asyncpg.Record | None:
        day_care_level = await self.get_facility_level(community_id, 'day-care')
        multiplier = 1.0 + (max(0, day_care_level - 1) * 0.05)
        amount = max(0, int(round(int(amount) * multiplier)))
        row = await self.fetchrow(
            '''
            UPDATE pokecord_pokemon_profiles
            SET bond_xp=bond_xp+$4,
                bond_level=LEAST(10,1+((bond_xp+$4)/25)::INTEGER),
                updated_at=NOW()
            WHERE community_id=$1 AND ownerid=$2 AND uid=$3
            RETURNING *
            ''',
            int(community_id), int(owner_id), int(uid), max(0, int(amount)),
        )
        return row

    async def evolve_pokemon_profile(
        self, community_id: int, owner_id: int, uid: int, *, dex_id: int, species_name: str
    ) -> asyncpg.Record | None:
        return await self.fetchrow(
            '''
            UPDATE pokecord_pokemon_profiles
            SET dex_id=$4,species_name=$5,updated_at=NOW()
            WHERE community_id=$1 AND ownerid=$2 AND uid=$3
            RETURNING *
            ''',
            int(community_id), int(owner_id), int(uid), int(dex_id), str(species_name),
        )

    @staticmethod
    def _mastery_level_for_xp(xp: int) -> int:
        thresholds = (0, 25, 60, 110, 180, 270, 380, 510, 660, 830)
        level = 1
        for index, threshold in enumerate(thresholds, start=1):
            if int(xp) >= threshold:
                level = index
        return min(10, level)

    async def record_mastery_event(
        self,
        community_id: int,
        player_id: int,
        dex_id: int,
        species_name: str,
        event: str,
        *,
        amount: int = 1,
    ) -> asyncpg.Record:
        event = str(event).lower().strip()
        amount = max(1, int(amount))
        deltas = {
            'catch':          {'catches': 1, 'xp': 5},
            'shiny_catch':    {'catches': 1, 'shiny_catches': 1, 'xp': 35},
            'battle':         {'battles': 1, 'xp': 2},
            'battle_win':     {'battles': 1, 'wins': 1, 'xp': 7},
            'gym_win':        {'battles': 1, 'wins': 1, 'gym_wins': 1, 'xp': 20},
            'evolution':      {'evolutions': 1, 'xp': 12},
            'raid_win':       {'raid_wins': 1, 'xp': 25},
        }
        if event not in deltas:
            raise ValueError(f'Unsupported mastery event: {event}')
        values = deltas[event]
        catches = int(values.get('catches', 0)) * amount
        shiny_catches = int(values.get('shiny_catches', 0)) * amount
        battles = int(values.get('battles', 0)) * amount
        wins = int(values.get('wins', 0)) * amount
        gym_wins = int(values.get('gym_wins', 0)) * amount
        evolutions = int(values.get('evolutions', 0)) * amount
        raid_wins = int(values.get('raid_wins', 0)) * amount
        xp_gain = int(values.get('xp', 0)) * amount
        if event in {'battle', 'battle_win', 'gym_win', 'raid_win'}:
            tower_level = await self.get_facility_level(community_id, 'battle-tower')
            tower_multiplier = 1.0 + (max(0, tower_level - 1) * 0.03)
            xp_gain = max(xp_gain, int(round(xp_gain * tower_multiplier)))
        row = await self.fetchrow(
            '''
            INSERT INTO pokecord_species_mastery
                (community_id,player_id,dex_id,species_name,catches,shiny_catches,battles,wins,
                 gym_wins,evolutions,raid_wins,mastery_xp,mastery_level)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,1)
            ON CONFLICT (community_id,player_id,dex_id) DO UPDATE
            SET species_name=EXCLUDED.species_name,
                catches=pokecord_species_mastery.catches+EXCLUDED.catches,
                shiny_catches=pokecord_species_mastery.shiny_catches+EXCLUDED.shiny_catches,
                battles=pokecord_species_mastery.battles+EXCLUDED.battles,
                wins=pokecord_species_mastery.wins+EXCLUDED.wins,
                gym_wins=pokecord_species_mastery.gym_wins+EXCLUDED.gym_wins,
                evolutions=pokecord_species_mastery.evolutions+EXCLUDED.evolutions,
                raid_wins=pokecord_species_mastery.raid_wins+EXCLUDED.raid_wins,
                mastery_xp=pokecord_species_mastery.mastery_xp+EXCLUDED.mastery_xp,
                updated_at=NOW()
            RETURNING *
            ''',
            int(community_id), int(player_id), int(dex_id), str(species_name),
            catches, shiny_catches, battles, wins, gym_wins, evolutions, raid_wins, xp_gain,
        )
        if row is None:
            raise RuntimeError('Unable to update species mastery')
        level = self._mastery_level_for_xp(int(row['mastery_xp']))
        if level != int(row['mastery_level']):
            row = await self.fetchrow(
                '''UPDATE pokecord_species_mastery SET mastery_level=$4,updated_at=NOW()
                   WHERE community_id=$1 AND player_id=$2 AND dex_id=$3 RETURNING *''',
                int(community_id), int(player_id), int(dex_id), int(level),
            )
        return row

    async def get_species_mastery(
        self, community_id: int, player_id: int, dex_id: int
    ) -> asyncpg.Record | None:
        return await self.fetchrow(
            '''SELECT * FROM pokecord_species_mastery
               WHERE community_id=$1 AND player_id=$2 AND dex_id=$3''',
            int(community_id), int(player_id), int(dex_id),
        )

    async def list_species_mastery(
        self, community_id: int, player_id: int, *, limit: int = 20
    ) -> list[asyncpg.Record]:
        return await self.fetch(
            '''
            SELECT * FROM pokecord_species_mastery
            WHERE community_id=$1 AND player_id=$2
            ORDER BY mastery_level DESC,mastery_xp DESC,dex_id
            LIMIT $3
            ''',
            int(community_id), int(player_id), max(1, min(int(limit), 50)),
        )



    # ----- Phase 3: community raid persistence -----
    async def get_active_raid(self, community_id: int) -> asyncpg.Record | None:
        await self.execute(
            """UPDATE community_raids SET status='expired',completed_at=NOW()
               WHERE community_id=$1 AND status='active' AND ends_at <= NOW()""",
            int(community_id),
        )
        return await self.fetchrow(
            """SELECT * FROM community_raids
               WHERE community_id=$1 AND status='active' AND ends_at > NOW()
               ORDER BY raid_id DESC LIMIT 1""",
            int(community_id),
        )

    async def create_raid(
        self, community_id: int, *, boss_dex_id: int, boss_species_name: str,
        boss_level: int, boss_max_hp: int, duration_minutes: int = 30,
        created_by: int | None = None, metadata: dict[str, Any] | None = None,
    ) -> asyncpg.Record:
        existing = await self.get_active_raid(community_id)
        if existing is not None:
            raise ValueError('A raid is already active in this community.')
        row = await self.fetchrow(
            """INSERT INTO community_raids
               (community_id,boss_dex_id,boss_species_name,boss_level,boss_max_hp,boss_current_hp,
                ends_at,created_by,metadata)
               VALUES ($1,$2,$3,$4,$5,$5,NOW()+($6::TEXT || ' minutes')::INTERVAL,$7,$8::JSONB)
               RETURNING *""",
            int(community_id), int(boss_dex_id), str(boss_species_name),
            max(1,min(100,int(boss_level))), max(1,int(boss_max_hp)),
            max(5,min(180,int(duration_minutes))), int(created_by) if created_by is not None else None,
            json.dumps(metadata or {}),
        )
        if row is None:
            raise RuntimeError('Unable to create raid')
        return row

    async def set_raid_log_message(self, raid_id: int, channel_id: int, message_id: int) -> None:
        await self.execute(
            "UPDATE community_raids SET log_channel_id=$2,log_message_id=$3 WHERE raid_id=$1",
            int(raid_id), int(channel_id), int(message_id),
        )

    async def join_raid(
        self, raid_id: int, community_id: int, player_id: int, *, pokemon_uid: int,
        pokemon_dex_id: int, pokemon_species_name: str, platform: str,
    ) -> asyncpg.Record:
        row = await self.fetchrow(
            """INSERT INTO community_raid_participants
               (raid_id,community_id,player_id,pokemon_uid,pokemon_dex_id,pokemon_species_name,platform)
               VALUES ($1,$2,$3,$4,$5,$6,$7)
               ON CONFLICT (raid_id,player_id) DO UPDATE
               SET pokemon_uid=EXCLUDED.pokemon_uid,pokemon_dex_id=EXCLUDED.pokemon_dex_id,
                   pokemon_species_name=EXCLUDED.pokemon_species_name,platform=EXCLUDED.platform
               RETURNING *""",
            int(raid_id),int(community_id),int(player_id),int(pokemon_uid),int(pokemon_dex_id),
            str(pokemon_species_name),str(platform),
        )
        if row is None:
            raise RuntimeError('Unable to join raid')
        return row

    async def get_raid_participant(self, raid_id: int, player_id: int) -> asyncpg.Record | None:
        return await self.fetchrow(
            "SELECT * FROM community_raid_participants WHERE raid_id=$1 AND player_id=$2",
            int(raid_id),int(player_id),
        )

    async def list_raid_participants(self, raid_id: int, *, limit: int = 50) -> list[asyncpg.Record]:
        return await self.fetch(
            """SELECT * FROM community_raid_participants WHERE raid_id=$1
               ORDER BY damage_dealt DESC,joined_at ASC LIMIT $2""",
            int(raid_id),max(1,min(100,int(limit))),
        )

    async def recent_raid_actions(self, raid_id: int, *, limit: int = 8) -> list[asyncpg.Record]:
        rows = await self.fetch(
            """SELECT * FROM community_raid_actions WHERE raid_id=$1
               ORDER BY action_id DESC LIMIT $2""",
            int(raid_id),max(1,min(20,int(limit))),
        )
        return list(reversed(rows))

    async def apply_raid_attack(
        self, raid_id: int, community_id: int, player_id: int, *, move_name: str,
        requested_damage: int, pokemon_hp_after: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with self.tenant_connection(int(community_id)) as connection:
            async with connection.transaction():
                raid = await connection.fetchrow(
                    "SELECT * FROM community_raids WHERE raid_id=$1 AND community_id=$2 AND status='active' AND ends_at > NOW() FOR UPDATE",
                    int(raid_id),int(community_id),
                )
                if raid is None:
                    raise ValueError('That raid is no longer active.')
                participant = await connection.fetchrow(
                    "SELECT * FROM community_raid_participants WHERE raid_id=$1 AND player_id=$2 FOR UPDATE",
                    int(raid_id),int(player_id),
                )
                if participant is None:
                    raise ValueError('Join the raid before attacking.')
                previous_hp = int(raid['boss_current_hp'])
                actual = min(previous_hp,max(0,int(requested_damage)))
                new_hp = max(0, previous_hp-actual)
                phase = 4 if new_hp <= int(raid['boss_max_hp'])*0.25 else 3 if new_hp <= int(raid['boss_max_hp'])*0.50 else 2 if new_hp <= int(raid['boss_max_hp'])*0.75 else 1
                status = 'defeated' if new_hp <= 0 else 'active'
                updated = await connection.fetchrow(
                    """UPDATE community_raids SET boss_current_hp=$2,phase=$3,status=$4,
                       completed_at=CASE WHEN $4='defeated' THEN NOW() ELSE completed_at END
                       WHERE raid_id=$1 RETURNING *""",
                    int(raid_id),new_hp,phase,status,
                )
                await connection.execute(
                    """UPDATE community_raid_participants SET damage_dealt=damage_dealt+$3,
                       attacks=attacks+1,last_action_at=NOW() WHERE raid_id=$1 AND player_id=$2""",
                    int(raid_id),int(player_id),actual,
                )
                await connection.execute(
                    """INSERT INTO community_raid_actions
                       (raid_id,community_id,player_id,action_type,move_name,damage,boss_hp_after,pokemon_hp_after,metadata)
                       VALUES ($1,$2,$3,'attack',$4,$5,$6,$7,$8::JSONB)""",
                    int(raid_id),int(community_id),int(player_id),str(move_name),actual,new_hp,
                    int(pokemon_hp_after) if pokemon_hp_after is not None else None,json.dumps(metadata or {}),
                )
                return {'raid': updated, 'damage': actual, 'defeated': new_hp <= 0}

    async def mark_raid_rewarded(self, raid_id: int, player_id: int, community_id: int, *, credits: int, materials: int, mastery_xp: int = 25) -> bool:
        async with self.tenant_connection(int(community_id)) as connection:
            async with connection.transaction():
                changed = await connection.fetchval(
                    """UPDATE community_raid_participants SET rewarded=TRUE
                       WHERE raid_id=$1 AND player_id=$2 AND rewarded=FALSE RETURNING rewarded""",
                    int(raid_id),int(player_id),
                )
                if not changed:
                    return False
                await connection.execute(
                    """INSERT INTO community_raid_rewards(raid_id,community_id,player_id,credits,materials,mastery_xp)
                       VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT (raid_id,player_id) DO NOTHING""",
                    int(raid_id),int(community_id),int(player_id),max(0,int(credits)),max(0,int(materials)),max(0,int(mastery_xp)),
                )
                return True

    async def cancel_raid(self, raid_id: int, community_id: int) -> asyncpg.Record | None:
        return await self.fetchrow(
            """UPDATE community_raids SET status='cancelled',completed_at=NOW()
               WHERE raid_id=$1 AND community_id=$2 AND status='active' RETURNING *""",
            int(raid_id),int(community_id),
        )

    def invalidate_config_cache(self, guild_id: int | None = None) -> None:
        self._bot_config_cache = None
        if guild_id is None:
            self._server_config_cache.clear()
        else:
            self._server_config_cache.pop(int(guild_id), None)

    def _invalidate_for_write(self, query: str) -> None:
        stripped = query.lstrip()
        if not re.match(r"(?is)^(UPDATE|INSERT|DELETE|TRUNCATE|ALTER)\b", stripped):
            return
        if re.search(r"(?i)\bserverconfig\b", query):
            self._server_config_cache.clear()
        if re.search(r"(?i)\bbotconfig\b", query):
            self._bot_config_cache = None

    async def execute(self, query: str, *args: Any) -> str:
        try:
            async with self.tenant_connection() as connection:
                result = await connection.execute(query, *args)
            self._invalidate_for_write(query)
            return result
        except Exception:
            log.exception("Database execute failed")
            raise

    async def fetchrow(self, query: str, *args: Any) -> asyncpg.Record | None:
        try:
            async with self.tenant_connection() as connection:
                row = await connection.fetchrow(query, *args)
            self._invalidate_for_write(query)
            return row
        except Exception:
            log.exception("Database fetchrow failed")
            raise

    async def fetchval(self, query: str, *args: Any, column: int = 0) -> Any:
        try:
            async with self.tenant_connection() as connection:
                value = await connection.fetchval(query, *args, column=column)
            self._invalidate_for_write(query)
            return value
        except Exception:
            log.exception("Database fetchval failed")
            raise

    async def fetch(self, query: str, *args: Any) -> list[asyncpg.Record]:
        try:
            async with self.tenant_connection() as connection:
                rows = list(await connection.fetch(query, *args))
            self._invalidate_for_write(query)
            return rows
        except Exception:
            log.exception("Database fetch failed")
            raise

    async def _game_ids(self, guild_id: int, user_id: int) -> tuple[int, int]:
        row = await self.fetchrow(
            'SELECT community_id FROM community_discord_guilds WHERE guild_id=$1', int(guild_id)
        )
        community_id = int(row['community_id']) if row else await self.ensure_community_for_guild(int(guild_id))
        self.activate_community(community_id)
        return community_id, int(user_id)

    async def get_player_pokedex(self, community_id: int, player_id: int) -> list[asyncpg.Record]:
        self.activate_community(int(community_id))
        return await self.fetch(
            '''
            SELECT dex_id, name, first_caught_at
            FROM pokecord_pokedex
            WHERE community_id=$1 AND player_id=$2
            ORDER BY dex_id
            ''',
            int(community_id), int(player_id),
        )

    async def record_player_pokedex(
        self, community_id: int, player_id: int, dex_id: int, name: str, *,
        caught_at: int = 0, connection: asyncpg.Connection | None = None
    ) -> None:
        self.activate_community(int(community_id))
        if connection is not None:
            await connection.execute(
                '''
                INSERT INTO pokecord_pokedex (community_id,player_id,dex_id,name,first_caught_at)
                VALUES ($1,$2,$3,$4,$5)
                ON CONFLICT (community_id,player_id,dex_id) DO UPDATE SET name=EXCLUDED.name
                ''',
                int(community_id), int(player_id), int(dex_id), str(name), int(caught_at),
            )
            return
        await self.execute(
            '''
            INSERT INTO pokecord_pokedex (community_id,player_id,dex_id,name,first_caught_at)
            VALUES ($1,$2,$3,$4,$5)
            ON CONFLICT (community_id,player_id,dex_id) DO UPDATE SET name=EXCLUDED.name
            ''',
            int(community_id), int(player_id), int(dex_id), str(name), int(caught_at),
        )

    async def get_pokedex_entries(self, guild_id: int, user_id: int) -> list[asyncpg.Record]:
        guild_id, user_id = await self._game_ids(guild_id, user_id)
        return await self.fetch(
            """
            SELECT dex_id, name, first_caught_at
            FROM pokecord_pokedex
            WHERE community_id = $1 AND player_id = $2
            ORDER BY dex_id
            """,
            int(guild_id),
            int(user_id),
        )

    async def record_pokedex_entry(
        self,
        guild_id: int,
        user_id: int,
        dex_id: int,
        name: str,
        *,
        caught_at: int = 0,
        connection: asyncpg.Connection | None = None,
    ) -> None:
        community_id, player_id = await self._game_ids(guild_id, user_id)
        await self.record_player_pokedex(
            community_id, player_id, dex_id, name, caught_at=caught_at, connection=connection
        )

    async def get_inventory(
        self,
        guild_id: int,
        user_id: int,
        *,
        search: str = "",
        limit: int | None = None,
    ) -> list[asyncpg.Record]:
        guild_id, user_id = await self._game_ids(guild_id, user_id)
        needle = str(search or "").strip().lower().replace(" ", "-")
        safe_limit = 10_000 if limit is None else max(1, min(int(limit), 10_000))
        return await self.fetch(
            """
            SELECT item_name, quantity, item_api_id, purchase_cost, sprite_url
            FROM pokecord_inventory
            WHERE community_id = $1
              AND player_id = $2
              AND quantity > 0
              AND ($3::TEXT = '' OR item_name LIKE '%' || $3::TEXT || '%')
            ORDER BY item_name
            LIMIT $4
            """,
            int(guild_id), int(user_id), needle, safe_limit,
        )

    async def get_inventory_item(
        self,
        guild_id: int,
        user_id: int,
        item_name: str,
        *,
        connection: asyncpg.Connection | None = None,
        for_update: bool = False,
    ) -> asyncpg.Record | None:
        guild_id, user_id = await self._game_ids(guild_id, user_id)
        executor = connection or self.pool
        lock = " FOR UPDATE" if for_update and connection is not None else ""
        return await executor.fetchrow(
            """
            SELECT item_name, quantity, item_api_id, purchase_cost, sprite_url
            FROM pokecord_inventory
            WHERE community_id = $1 AND player_id = $2 AND item_name = $3 AND quantity > 0
            """ + lock,
            int(guild_id), int(user_id), str(item_name),
        )

    async def add_inventory_item(
        self,
        guild_id: int,
        user_id: int,
        item_name: str,
        *,
        quantity: int = 1,
        item_api_id: int | None = None,
        purchase_cost: int | None = None,
        sprite_url: str | None = None,
        connection: asyncpg.Connection | None = None,
    ) -> asyncpg.Record:
        guild_id, user_id = await self._game_ids(guild_id, user_id)
        executor = connection or self.pool
        row = await executor.fetchrow(
            """
            INSERT INTO pokecord_inventory (
                community_id, player_id, item_name, quantity,
                item_api_id, purchase_cost, sprite_url
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (community_id, player_id, item_name) DO UPDATE
            SET quantity = pokecord_inventory.quantity + EXCLUDED.quantity,
                item_api_id = COALESCE(EXCLUDED.item_api_id, pokecord_inventory.item_api_id),
                purchase_cost = COALESCE(EXCLUDED.purchase_cost, pokecord_inventory.purchase_cost),
                sprite_url = COALESCE(EXCLUDED.sprite_url, pokecord_inventory.sprite_url),
                updated_at = NOW()
            RETURNING item_name, quantity, item_api_id, purchase_cost, sprite_url
            """,
            int(guild_id), int(user_id), str(item_name), max(0, int(quantity)),
            item_api_id, purchase_cost, sprite_url,
        )
        if row is None:
            raise RuntimeError("Unable to update Pokémon inventory")
        return row

    async def consume_inventory_item(
        self,
        guild_id: int,
        user_id: int,
        item_name: str,
        *,
        quantity: int = 1,
        connection: asyncpg.Connection | None = None,
    ) -> asyncpg.Record | None:
        guild_id, user_id = await self._game_ids(guild_id, user_id)
        executor = connection or self.pool
        return await executor.fetchrow(
            """
            UPDATE pokecord_inventory
            SET quantity = quantity - $4, updated_at = NOW()
            WHERE community_id = $1
              AND player_id = $2
              AND item_name = $3
              AND quantity >= $4
            RETURNING item_name, quantity, item_api_id, purchase_cost, sprite_url
            """,
            int(guild_id), int(user_id), str(item_name), max(1, int(quantity)),
        )

    async def execute_many_in_transaction(self, statements: Sequence[tuple[str, Sequence[Any]]]) -> None:
        async with self.tenant_connection() as connection:
            async with connection.transaction():
                for query, args in statements:
                    await connection.execute(query, *args)
                    self._invalidate_for_write(query)

    # Compatibility wrapper retained so the existing cogs need minimal changes.
    async def query_postgresDatabase(
        self,
        query: str,
        *args: Any,
        returnValue: bool = False,
        returnMultiple: bool = False,
    ) -> Any:
        if not returnValue:
            await self.execute(query, *args)
            return None
        if returnMultiple:
            return await self.fetch(query, *args)
        return await self.fetchrow(query, *args)

    async def get_bot_config(self) -> asyncpg.Record:
        now = time.monotonic()
        if self._bot_config_cache is not None:
            cached_at, row = self._bot_config_cache
            if now - cached_at <= self._config_cache_ttl:
                return row

        row = await self.fetchrow("SELECT * FROM botconfig LIMIT 1")
        if row is None:
            await self.ensure_schema()
            row = await self.fetchrow("SELECT * FROM botconfig LIMIT 1")
        if row is None:
            raise RuntimeError("Unable to initialize botconfig")
        self._bot_config_cache = (time.monotonic(), row)
        return row

    async def get_server_config(self, guild: Any) -> asyncpg.Record:
        guild_id = int(guild.id)
        now = time.monotonic()
        cached = self._server_config_cache.get(guild_id)
        if cached is not None:
            cached_at, row = cached
            if now - cached_at <= self._config_cache_ttl:
                return row

        row = await self.fetchrow('SELECT * FROM serverconfig WHERE "ServerID" = $1', guild_id)
        if row is None:
            await self.add_guild_postgresql(guild)
            row = await self.fetchrow('SELECT * FROM serverconfig WHERE "ServerID" = $1', guild_id)
        if row is None:
            raise RuntimeError(f"Unable to initialize server config for guild {guild_id}")
        self._server_config_cache[guild_id] = (time.monotonic(), row)
        return row

    async def add_guild_postgresql(self, guild: Any) -> None:
        default_prefix = str(config.get("bot", {}).get("prefix", "!"))
        await self.execute(
            """
            INSERT INTO serverconfig ("ServerID", "ServerName", prefix)
            VALUES ($1, $2, $3)
            ON CONFLICT ("ServerID") DO UPDATE SET "ServerName" = EXCLUDED."ServerName"
            """,
            guild.id,
            guild.name,
            default_prefix,
        )
        self.invalidate_config_cache(guild.id)
        await self.ensure_community_for_guild(
            guild.id, guild.name, getattr(getattr(guild, "owner", None), "id", None)
        )

    async def get_player_postgresData(self, member: Any, guild: Any, data: str | None = None) -> asyncpg.Record:
        if data is not None and data not in USER_COLUMNS:
            raise ValueError(f"Unsupported users column: {data}")

        if data is None:
            query = 'SELECT * FROM users WHERE "UserID" = $1 AND "ServerID" = $2'
        else:
            query = f'SELECT "{data}" FROM users WHERE "UserID" = $1 AND "ServerID" = $2'

        result = await self.fetchrow(query, member.id, guild.id)
        if result is None:
            await self.add_user_to_postgresDB(member, guild)
            result = await self.fetchrow(query, member.id, guild.id)

        if result is None:
            raise RuntimeError(f"Unable to initialize user {member.id} in guild {guild.id}")
        return result

    async def add_user_to_postgresDB(self, member: Any, guild: Any) -> asyncpg.Record:
        await self.resolve_discord_player(guild, member)
        now = int(time.time())
        nickname = member.nick if getattr(member, "nick", None) else member.name

        result = await self.fetchrow(
            """
            INSERT INTO users (
                "ServerID", "UserID", "UserName", "Experience", "ExpLevel", "Reputation",
                "LastMessage", "ServRank", "Warnings", "Infractions", "Credits", "Claimed",
                "LastClaimed", "TimesReceived", "LastReceived", "TimesTransferred",
                "LastTransferred", "Bot", "InviteCode", "NickNames", "UserNames"
            )
            VALUES ($1, $2, $3, 0, 1, 0, $4, 999999, 0, 0, 0, 0,
                    NULL, 0, NULL, 0, NULL, $5, NULL, $6, $7)
            ON CONFLICT ("ServerID", "UserID") DO NOTHING
            RETURNING *
            """,
            guild.id,
            member.id,
            member.name,
            now,
            bool(member.bot),
            [nickname],
            [member.name],
        )

        if result is None:
            result = await self.fetchrow(
                'SELECT * FROM users WHERE "ServerID" = $1 AND "UserID" = $2',
                guild.id,
                member.id,
            )
        if result is None:
            raise RuntimeError(f"Unable to add user {member.id} to guild {guild.id}")

        log.debug("Added/confirmed user %s (%s) in guild %s", member.name, member.id, guild.id)
        return result

    async def award_message_experience(
        self,
        member: Any,
        guild: Any,
        experience_gain: int,
        cooldown: int,
    ) -> asyncpg.Record | None:
        """Ensure a user exists and atomically award message XP in one round trip.

        For behavioral compatibility, a user's very first stored message creates
        the row but does not award XP; later eligible messages return both the
        new XP total and the previous/current level needed by the listener.
        """
        now = int(time.time())
        nickname = member.nick if getattr(member, "nick", None) else member.name
        return await self.fetchrow(
            """
            WITH inserted AS (
                INSERT INTO users (
                    "ServerID", "UserID", "UserName", "Experience", "ExpLevel",
                    "LastMessage", "Bot", "NickNames", "UserNames"
                )
                VALUES ($1, $2, $3, 0, 1, $4, $5, $6, $7)
                ON CONFLICT ("ServerID", "UserID") DO NOTHING
                RETURNING 1
            )
            UPDATE users
            SET "Experience" = COALESCE("Experience", 0) + $8,
                "LastMessage" = $4
            WHERE community_id = $1
              AND player_id = $2
              AND NOT EXISTS (SELECT 1 FROM inserted)
              AND ($4 - COALESCE("LastMessage", 0)) >= $9
            RETURNING "Experience", "ExpLevel"
            """,
            guild.id,
            member.id,
            member.name,
            now,
            bool(member.bot),
            [nickname],
            [member.name],
            int(experience_gain),
            max(0, int(cooldown)),
        )

    async def remove_user_from_postgresDB(self, member: Any, guild: Any) -> None:
        status = await self.execute(
            'DELETE FROM users WHERE "ServerID" = $1 AND "UserID" = $2',
            guild.id,
            member.id,
        )
        log.info("Removed user %s (%s) from guild %s: %s", member.name, member.id, guild.id, status)
