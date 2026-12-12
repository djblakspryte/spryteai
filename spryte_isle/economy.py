"""MariaDB-backed Isle economy, separate from SpryteAI's PokeCreds."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import aiomysql


DAILY_MIN_CREDITS = 200
DAILY_MAX_CREDITS = 500
DAILY_COOLDOWN = timedelta(hours=24)
DAILY_SOFT_CAP = 50_000


class IsleEconomy:
    """Economy operations against the game server's SpryteBridge database."""

    def __init__(self, repo) -> None:
        self.repo = repo

    async def balance(self, discord_id: int) -> dict[str, Any] | None:
        rows = await self.repo._fetch("""
            SELECT w.credits, w.lifetime_earned, w.lifetime_spent, link.steam_id
            FROM spryte_discord_links AS link
            LEFT JOIN spryte_isle_wallets AS w
              ON w.server_id=%s AND w.steam_id=link.steam_id
            WHERE link.discord_id=%s
            LIMIT 1
        """, (self.repo.server_id, discord_id))
        if not rows:
            return None
        row = rows[0]
        row["credits"] = int(row["credits"] or 0)
        row["lifetime_earned"] = int(row["lifetime_earned"] or 0)
        row["lifetime_spent"] = int(row["lifetime_spent"] or 0)
        return row

    async def claim_daily(self, discord_id: int, reward: int) -> dict[str, Any]:
        """Claim a daily reward with link-row serialization and a 24h cooldown."""
        async with self.repo.pool.acquire() as conn:
            await conn.begin()
            try:
                async with conn.cursor() as cur:
                    await cur.execute("""
                        SELECT steam_id FROM spryte_discord_links
                        WHERE discord_id=%s FOR UPDATE
                    """, (discord_id,))
                    link = await cur.fetchone()
                    if not link:
                        await conn.rollback()
                        return {"status": "unlinked"}

                    steam_id = link["steam_id"]
                    await cur.execute("""
                        INSERT IGNORE INTO spryte_isle_wallets (server_id, steam_id)
                        VALUES (%s, %s)
                    """, (self.repo.server_id, steam_id))
                    await cur.execute("""
                        INSERT IGNORE INTO spryte_isle_daily_claims (server_id, steam_id)
                        VALUES (%s, %s)
                    """, (self.repo.server_id, steam_id))
                    await cur.execute("""
                        SELECT claimed_at FROM spryte_isle_daily_claims
                        WHERE server_id=%s AND steam_id=%s FOR UPDATE
                    """, (self.repo.server_id, steam_id))
                    claim = await cur.fetchone()
                    await cur.execute("""
                        SELECT credits FROM spryte_isle_wallets
                        WHERE server_id=%s AND steam_id=%s FOR UPDATE
                    """, (self.repo.server_id, steam_id))
                    wallet = await cur.fetchone()
                    balance = int(wallet["credits"])
                    now = datetime.utcnow()
                    claimed_at = claim["claimed_at"]
                    if claimed_at is not None and claimed_at + DAILY_COOLDOWN > now:
                        ready_at = claimed_at + DAILY_COOLDOWN
                        await conn.rollback()
                        return {"status": "cooldown", "ready_at": ready_at}

                    if balance + reward > DAILY_SOFT_CAP:
                        await conn.rollback()
                        return {"status": "cap", "balance": balance}

                    new_balance = balance + reward
                    await cur.execute("""
                        UPDATE spryte_isle_wallets
                        SET credits=%s, lifetime_earned=lifetime_earned+%s
                        WHERE server_id=%s AND steam_id=%s
                    """, (new_balance, reward, self.repo.server_id, steam_id))
                    await cur.execute("""
                        UPDATE spryte_isle_daily_claims
                        SET claimed_at=UTC_TIMESTAMP(3)
                        WHERE server_id=%s AND steam_id=%s
                    """, (self.repo.server_id, steam_id))
                    await cur.execute("""
                        INSERT INTO spryte_isle_ledger
                            (server_id, steam_id, amount, balance_after, entry_type, reference_id)
                        VALUES (%s, %s, %s, %s, 'daily', 'daily-claim')
                    """, (self.repo.server_id, steam_id, reward, new_balance))
                await conn.commit()
                return {"status": "claimed", "reward": reward, "balance": new_balance}
            except Exception:
                await conn.rollback()
                raise

    async def catalog(self, query: str = "", limit: int = 25) -> list[dict[str, Any]]:
        query = query.strip()[:64]
        return await self.repo._fetch("""
            SELECT species, tier, price
            FROM spryte_isle_grow_catalog
            WHERE server_id=%s AND enabled=1 AND species LIKE %s
            ORDER BY price, species LIMIT %s
        """, (self.repo.server_id, f"%{query}%", max(1, min(limit, 500))))

    async def available_passes(self, discord_id: int) -> list[dict[str, Any]]:
        return await self.repo._fetch("""
            SELECT p.purchase_id, p.species, p.tier, p.price
            FROM spryte_isle_grow_purchases AS p
            JOIN spryte_discord_links AS link ON link.steam_id=p.steam_id
            WHERE p.server_id=%s AND link.discord_id=%s AND p.status='available'
            ORDER BY p.purchase_id DESC LIMIT 25
        """, (self.repo.server_id, discord_id))

    async def request_redemption(self, discord_id: int, purchase_id: int) -> dict[str, Any]:
        """Atomically reserve a pass and add a server-side redemption request."""
        async with self.repo.pool.acquire() as conn:
            await conn.begin()
            try:
                async with conn.cursor() as cur:
                    await cur.execute("""
                        SELECT steam_id FROM spryte_discord_links
                        WHERE discord_id=%s FOR UPDATE
                    """, (discord_id,))
                    link = await cur.fetchone()
                    if not link:
                        await conn.rollback()
                        return {"status": "unlinked"}
                    steam_id = link["steam_id"]
                    await cur.execute("""
                        SELECT species FROM spryte_isle_grow_purchases
                        WHERE purchase_id=%s AND server_id=%s AND steam_id=%s AND status='available'
                        FOR UPDATE
                    """, (purchase_id, self.repo.server_id, steam_id))
                    purchase = await cur.fetchone()
                    if not purchase:
                        await conn.rollback()
                        return {"status": "unavailable"}
                    await cur.execute("""
                        INSERT INTO spryte_isle_grow_redemptions
                            (purchase_id, server_id, steam_id, status)
                        VALUES (%s, %s, %s, 'pending')
                    """, (purchase_id, self.repo.server_id, steam_id))
                    await cur.execute("""
                        UPDATE spryte_isle_grow_purchases
                        SET status='redeem_pending'
                        WHERE purchase_id=%s AND status='available'
                    """, (purchase_id,))
                await conn.commit()
                return {"status": "queued", "purchase_id": purchase_id, "species": purchase["species"]}
            except Exception:
                await conn.rollback()
                raise

    async def buy_growth_pass(
        self, discord_id: int, species: str, interaction_id: int
    ) -> dict[str, Any]:
        """Debit once and create a pending game-server fulfillment record."""
        async with self.repo.pool.acquire() as conn:
            await conn.begin()
            try:
                async with conn.cursor() as cur:
                    await cur.execute("""
                        SELECT steam_id FROM spryte_discord_links
                        WHERE discord_id=%s FOR UPDATE
                    """, (discord_id,))
                    link = await cur.fetchone()
                    if not link:
                        await conn.rollback()
                        return {"status": "unlinked"}
                    steam_id = link["steam_id"]

                    await cur.execute("""
                        SELECT tier, price FROM spryte_isle_grow_catalog
                        WHERE server_id=%s AND species=%s AND enabled=1 FOR UPDATE
                    """, (self.repo.server_id, species))
                    item = await cur.fetchone()
                    if not item:
                        await conn.rollback()
                        return {"status": "unavailable"}

                    await cur.execute("""
                        INSERT IGNORE INTO spryte_isle_wallets (server_id, steam_id)
                        VALUES (%s, %s)
                    """, (self.repo.server_id, steam_id))
                    await cur.execute("""
                        SELECT credits FROM spryte_isle_wallets
                        WHERE server_id=%s AND steam_id=%s FOR UPDATE
                    """, (self.repo.server_id, steam_id))
                    wallet = await cur.fetchone()
                    balance = int(wallet["credits"])
                    price = int(item["price"])
                    if balance < price:
                        await conn.rollback()
                        return {"status": "insufficient", "balance": balance, "price": price}

                    new_balance = balance - price
                    await cur.execute("""
                        UPDATE spryte_isle_wallets
                        SET credits=%s, lifetime_spent=lifetime_spent+%s
                        WHERE server_id=%s AND steam_id=%s
                    """, (new_balance, price, self.repo.server_id, steam_id))
                    await cur.execute("""
                        INSERT INTO spryte_isle_grow_purchases
                            (server_id, steam_id, discord_id, species, tier, price, interaction_id)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """, (self.repo.server_id, steam_id, discord_id, species,
                          item["tier"], price, interaction_id))
                    await cur.execute("""
                        INSERT INTO spryte_isle_ledger
                            (server_id, steam_id, amount, balance_after, entry_type,
                             reference_id, interaction_id)
                        VALUES (%s, %s, %s, %s, 'grow-pass', %s, %s)
                    """, (self.repo.server_id, steam_id, -price, new_balance,
                          species, interaction_id))
                await conn.commit()
                return {
                    "status": "purchased", "species": species, "tier": item["tier"],
                    "price": price, "balance": new_balance,
                }
            except Exception:
                await conn.rollback()
                raise
