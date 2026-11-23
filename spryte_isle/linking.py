"""Discord account linking backed by single-use, expiring MariaDB requests."""
import hashlib
import os
import secrets
from urllib.parse import urlsplit

import aiomysql

from .db import database_pool


def callback_url() -> str:
    url = os.environ["ISLE_LINK_CALLBACK"]
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username
            or parts.query or parts.fragment or parts.path != "/steam/callback"):
        raise ValueError("ISLE_LINK_CALLBACK must be https://your-host/steam/callback")
    return url


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("ascii")).hexdigest()


class LinkRepository:
    def __init__(self, pool: aiomysql.Pool) -> None:
        self.pool = pool

    @classmethod
    async def connect_web(cls):
        return cls(await database_pool("ISLE_DB"))

    async def start(self, discord_id: int) -> str:
        state = secrets.token_urlsafe(32)
        async with self.pool.acquire() as conn, conn.cursor() as cursor:
            await cursor.execute("""
                INSERT INTO spryte_discord_link_requests (discord_id, state_hash, expires_at)
                VALUES (%s, UNHEX(%s), UTC_TIMESTAMP() + INTERVAL 10 MINUTE)
                ON DUPLICATE KEY UPDATE state_hash=VALUES(state_hash),
                    expires_at=VALUES(expires_at), steam_id=NULL, code_hash=NULL
            """, (discord_id, digest(state)))
        return state

    async def verify_steam(self, state: str, steam_id: str) -> str | None:
        code = secrets.token_hex(8)
        async with self.pool.acquire() as conn, conn.cursor() as cursor:
            await cursor.execute("""
                UPDATE spryte_discord_link_requests SET steam_id=%s, code_hash=UNHEX(%s)
                WHERE state_hash=UNHEX(%s) AND expires_at>UTC_TIMESTAMP() AND code_hash IS NULL
            """, (steam_id, digest(code), digest(state)))
            return code if cursor.rowcount == 1 else None

    async def confirm(self, discord_id: int, code: str) -> str:
        async with self.pool.acquire() as conn, conn.cursor() as cursor:
            await conn.begin()
            try:
                await cursor.execute("""
                    SELECT steam_id FROM spryte_discord_link_requests
                    WHERE discord_id=%s AND code_hash=UNHEX(%s) AND expires_at>UTC_TIMESTAMP()
                    FOR UPDATE
                """, (discord_id, digest(code)))
                row = await cursor.fetchone()
                if row is None:
                    return "That code is invalid or expired. Start again with /isle link."
                try:
                    await cursor.execute("""
                        INSERT INTO spryte_discord_links (discord_id, steam_id)
                        VALUES (%s, %s)
                    """, (discord_id, row["steam_id"]))
                except aiomysql.IntegrityError as exc:
                    if exc.args[0] != 1062:
                        raise
                    return "One of these accounts is already linked. Use /isle unlink to remove your own link."
                await cursor.execute(
                    "DELETE FROM spryte_discord_link_requests WHERE discord_id=%s", (discord_id,)
                )
                await conn.commit()
                return "Steam linked. Use /isle me to see your dinosaur."
            finally:
                if conn.get_transaction_status():
                    await conn.rollback()

    async def unlink(self, discord_id: int) -> bool:
        async with self.pool.acquire() as conn, conn.cursor() as cursor:
            await conn.begin()
            try:
                await cursor.execute(
                    "DELETE FROM spryte_discord_link_requests WHERE discord_id=%s", (discord_id,)
                )
                await cursor.execute(
                    "DELETE FROM spryte_discord_links WHERE discord_id=%s", (discord_id,)
                )
                removed = cursor.rowcount == 1
                await conn.commit()
                return removed
            finally:
                if conn.get_transaction_status():
                    await conn.rollback()
