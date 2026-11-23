"""Read-only, pooled MariaDB queries against SpryteBridge v0.16 tables."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

import aiomysql


def environment(prefix: str = "ISLE_DB") -> dict[str, Any]:
    keys = tuple(f"{prefix}_{suffix}" for suffix in ("HOST", "NAME", "USER", "PASSWORD"))
    missing = [key for key in keys if not os.getenv(key)]
    if missing:
        raise RuntimeError("Missing environment settings: " + ", ".join(missing))
    return {
        "host": os.environ[f"{prefix}_HOST"],
        "port": int(os.getenv(f"{prefix}_PORT", "3306")),
        "db": os.environ[f"{prefix}_NAME"],
        "user": os.environ[f"{prefix}_USER"],
        "password": os.environ[f"{prefix}_PASSWORD"],
        "server_id": os.getenv("ISLE_SERVER_ID", "sprytehaven"),
    }


async def database_pool(prefix: str = "ISLE_DB") -> aiomysql.Pool:
    conf = environment(prefix)
    return await aiomysql.create_pool(
        host=conf["host"], port=conf["port"], db=conf["db"],
        user=conf["user"], password=conf["password"],
        minsize=1, maxsize=4, autocommit=True,
        connect_timeout=8, pool_recycle=240,
        charset="utf8mb4", cursorclass=aiomysql.DictCursor,
    )


PLAYER_SQL = """
          SELECT p.steam_id, p.player_name, p.first_seen_at, p.last_seen_at,
                 p.is_connected, l.life_id, l.species, l.spawned_at,
                 c.growth,c.health,c.max_health,c.stamina,c.max_stamina,
                 c.hunger,c.max_hunger,c.thirst,c.max_thirst,
                 c.blood,c.max_blood,c.oxygen,c.max_oxygen,c.weight,
                 c.pos_x,c.pos_y,c.pos_z,c.speed,c.observed_at,c.is_online,
                 n.protein,n.lipid,n.carbohydrate,n.is_malnourished
          FROM spryte_v2_players p
          LEFT JOIN spryte_v2_dinosaur_lives l
            ON l.server_id=p.server_id AND l.steam_id=p.steam_id AND l.ended_at IS NULL
          LEFT JOIN spryte_v2_dinosaur_current c ON c.life_id=l.life_id
          LEFT JOIN spryte_v2_nutrition n ON n.life_id=l.life_id
"""


class IsleRepository:
    def __init__(self, *, pool: aiomysql.Pool, server_id: str) -> None:
        self.pool = pool
        self.server_id = server_id

    @classmethod
    async def connect(cls) -> "IsleRepository":
        conf = environment()
        pool = await database_pool()
        return cls(pool=pool, server_id=conf["server_id"])

    async def close(self) -> None:
        self.pool.close()
        await self.pool.wait_closed()

    async def _fetch(self, sql: str, parameters: tuple = ()) -> list[dict[str, Any]]:
        async with self.pool.acquire() as connection:
            async with connection.cursor() as cursor:
                await cursor.execute(sql, parameters)
                return list(await cursor.fetchall())

    async def players(self, limit: int = 25) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 100))
        return await self._fetch("""
          SELECT p.steam_id, p.player_name, l.life_id, l.species,
                 c.growth, c.health, c.max_health, c.stamina, c.max_stamina,
                 c.hunger, c.thirst, c.pos_x, c.pos_y, c.pos_z,
                 c.observed_at, p.is_connected, c.is_online
          FROM spryte_v2_dinosaur_current c
          JOIN spryte_v2_dinosaur_lives l ON c.life_id=l.life_id
          JOIN spryte_v2_players p ON p.server_id=l.server_id AND p.steam_id=l.steam_id
          WHERE c.server_id=%s AND c.is_online=1 AND p.is_connected=1
          ORDER BY c.observed_at DESC LIMIT %s
        """, (self.server_id, limit))

    async def player(self, steam_id: str) -> dict[str, Any] | None:
        rows = await self._fetch(PLAYER_SQL + """
          WHERE p.server_id=%s AND p.steam_id=%s
          ORDER BY l.spawned_at DESC LIMIT 1
        """, (self.server_id, steam_id))
        return rows[0] if rows else None

    async def own_player(self, discord_id: int) -> dict[str, Any] | None:
        rows = await self._fetch("""
          SELECT link.steam_id AS verified_steam_id, player.*
          FROM spryte_discord_links link
          LEFT JOIN (""" + PLAYER_SQL + """
            WHERE p.server_id=%s
          ) player ON player.steam_id=link.steam_id
          WHERE link.discord_id=%s
          ORDER BY player.spawned_at DESC LIMIT 1
        """, (self.server_id, discord_id))
        return rows[0] if rows else None

    async def recent_events(self, limit: int = 15) -> list[dict[str, Any]]:
        return await self._fetch("""
          SELECT event_id, steam_id, event_type, occurred_at, life_id
          FROM spryte_v2_events WHERE server_id=%s
          ORDER BY occurred_at DESC, event_id DESC LIMIT %s
        """, (self.server_id, max(1, min(limit, 100))))

    async def activity(self, hours: int = 24) -> dict[str, Any]:
        hours = max(1, min(hours, 168))
        rows = await self._fetch("""
          SELECT COUNT(*) AS sample_count,
                 COUNT(DISTINCT p.life_id) AS dinosaur_lives,
                 COUNT(DISTINCT CONCAT(l.server_id, ':', l.steam_id)) AS players
          FROM spryte_v2_positions p
          JOIN spryte_v2_dinosaur_lives l ON l.life_id=p.life_id
          WHERE l.server_id=%s
            AND p.observed_at>=UTC_TIMESTAMP() - INTERVAL %s HOUR
        """, (self.server_id, hours))
        return rows[0] if rows else {"sample_count": 0, "dinosaur_lives": 0, "players": 0}

    async def positions(self, hours: int = 1, limit: int = 2000) -> list[dict[str, Any]]:
        # No geographic map projection: these are Unreal world coordinates (cm).
        return await self._fetch("""
          SELECT p.life_id, l.species, p.observed_at, p.x, p.y, p.z
          FROM spryte_v2_positions p
          JOIN spryte_v2_dinosaur_lives l ON l.life_id=p.life_id
          WHERE l.server_id=%s AND p.observed_at >= UTC_TIMESTAMP() - INTERVAL %s HOUR
          ORDER BY p.observed_at DESC LIMIT %s
        """, (self.server_id, max(1, min(hours, 24)), max(1, min(limit, 5000))))

    async def overview(self) -> dict[str, Any]:
        rows = await self._fetch("""
          SELECT (SELECT COUNT(*) FROM spryte_v2_players WHERE server_id=%s AND is_connected=1) AS connected_players,
                 (SELECT COUNT(*) FROM spryte_v2_dinosaur_current WHERE server_id=%s AND is_online=1) AS online_dinosaurs,
                 (SELECT MAX(observed_at) FROM spryte_v2_dinosaur_current WHERE server_id=%s) AS last_dino_sample,
                 (SELECT MAX(observed_at) FROM spryte_v2_server_metrics WHERE server_id=%s) AS last_server_sample
        """, (self.server_id,) * 4)
        return rows[0] if rows else {}


def iso(value: Any) -> Any:
    if isinstance(value, datetime):
        # MariaDB stores these timestamps in UTC (writer uses FROM_UNIXTIME).
        # If MariaDB connection/session is UTC, they're UTC-naive.
        return value.replace(tzinfo=timezone.utc).isoformat()
    if isinstance(value, dict):
        return {k: iso(v) for k, v in value.items()}
    if isinstance(value, list):
        return [iso(v) for v in value]
    return value
