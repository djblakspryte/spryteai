from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from services import db

log = logging.getLogger(__name__)

DAILY_MIN_PokeCreds = 200
DAILY_MAX_PokeCreds = 500
DAILY_COOLDOWN = timedelta(hours=24)
DAILY_SOFT_CAP = 50_000


class PokeCredsCommands(commands.GroupCog, group_name="pokecreds", group_description="View and manage PokéCord PokeCreds"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _community_player(self, interaction: discord.Interaction) -> tuple[int, int]:
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage("PokeCreds can only be used in a server.")
        return await db.resolve_discord_player(interaction.guild, interaction.user)

    async def _owner_only(self, interaction: discord.Interaction) -> bool:
        if await self.bot.is_owner(interaction.user):
            return True
        await interaction.response.send_message(
            "Only the bot owner can adjust player PokeCreds.", ephemeral=True
        )
        return False

    @app_commands.command(name="balance", description="View your PokeCreds balance or another member's")
    @app_commands.guild_only()
    async def balance(
        self,
        interaction: discord.Interaction,
        user: discord.Member | None = None,
    ) -> None:
        community_id, _ = await self._community_player(interaction)
        target = user or interaction.user
        _, player_id = await db.resolve_discord_player(interaction.guild, target)
        wallet = await db.get_player_wallet(community_id, player_id)
        embed = discord.Embed(
            title=f"{target.display_name}'s PokeCreds",
            description=f"**{int(wallet['PokeCreds']):,} PokeCreds**",
            color=discord.Color.gold(),
        )
        embed.add_field(name="Lifetime earned", value=f"{int(wallet['lifetime_earned']):,}", inline=True)
        embed.add_field(name="Lifetime spent", value=f"{int(wallet['lifetime_spent']):,}", inline=True)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="leaderboard", description="Show the top PokeCreds balances in this community")
    @app_commands.guild_only()
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        limit: app_commands.Range[int, 1, 25] = 10,
    ) -> None:
        community_id, _ = await self._community_player(interaction)
        rows = await db.fetch(
            """
            SELECT w.player_id, p.display_name, w.PokeCreds
            FROM player_wallets AS w
            JOIN community_players AS p
              ON p.community_id = w.community_id
             AND p.player_id = w.player_id
            WHERE w.community_id = $1
            ORDER BY w.PokeCreds DESC, LOWER(COALESCE(p.display_name, '')) ASC, w.player_id ASC
            LIMIT $2
            """,
            community_id,
            int(limit),
        )
        if not rows:
            await interaction.response.send_message("No PokeCreds balances have been recorded yet.")
            return

        lines = []
        for index, row in enumerate(rows, start=1):
            display_name = row["display_name"] or f"Player {int(row['player_id'])}"
            lines.append(f"**{index}.** {display_name} — {int(row['PokeCreds']):,} PokeCreds")
        embed = discord.Embed(
            title="Community PokeCreds leaderboard",
            description="\n".join(lines),
            color=discord.Color.gold(),
        )
        await interaction.response.send_message(embed=embed)

    @app_commands.command(name="daily", description="Claim a random PokeCreds reward once every 24 hours")
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction) -> None:
        community_id, player_id = await self._community_player(interaction)
        await interaction.response.defer()
        await db.get_player_wallet(community_id, player_id)

        status = "claimed"
        ready_at = None
        reward = random.randint(DAILY_MIN_PokeCreds, DAILY_MAX_PokeCreds)
        updated_balance = 0

        async with db.tenant_connection(community_id) as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO player_daily_claims (community_id, player_id)
                    VALUES ($1, $2)
                    ON CONFLICT (community_id, player_id) DO NOTHING
                    """,
                    community_id,
                    player_id,
                )
                claim = await connection.fetchrow(
                    """
                    SELECT claimed_at
                    FROM player_daily_claims
                    WHERE community_id=$1 AND player_id=$2
                    FOR UPDATE
                    """,
                    community_id,
                    player_id,
                )
                now = datetime.now(timezone.utc)
                claimed_at = claim["claimed_at"] if claim else None
                ready_at = claimed_at + DAILY_COOLDOWN if claimed_at else None
                if ready_at and ready_at > now:
                    status = "cooldown"
                else:
                    wallet = await connection.fetchrow(
                        """
                        SELECT PokeCreds
                        FROM player_wallets
                        WHERE community_id=$1 AND player_id=$2
                        FOR UPDATE
                        """,
                        community_id,
                        player_id,
                    )
                    balance = int(wallet["PokeCreds"] or 0) if wallet else 0
                    if balance + reward >= DAILY_SOFT_CAP:
                        status = "cap"
                    else:
                        updated = await connection.fetchrow(
                            """
                            UPDATE player_wallets
                            SET PokeCreds=PokeCreds+$3,
                                lifetime_earned=lifetime_earned+$3,
                                updated_at=NOW()
                            WHERE community_id=$1 AND player_id=$2
                            RETURNING PokeCreds
                            """,
                            community_id,
                            player_id,
                            reward,
                        )
                        await connection.execute(
                            """
                            UPDATE player_daily_claims
                            SET claimed_at=NOW()
                            WHERE community_id=$1 AND player_id=$2
                            """,
                            community_id,
                            player_id,
                        )
                        updated_balance = int(updated["PokeCreds"])

        if status == "cooldown" and ready_at is not None:
            await interaction.followup.send(
                f"You already claimed your daily PokeCreds. Try again {discord.utils.format_dt(ready_at, style='R')}."
            )
        elif status == "cap":
            await interaction.followup.send(
                f"Daily claim unavailable: your balance must stay below {DAILY_SOFT_CAP:,} PokeCreds."
            )
        else:
            await interaction.followup.send(
                f"You claimed **{reward:,} PokeCreds**. Your balance is now **{updated_balance:,}**."
            )

    @app_commands.command(name="add", description="Bot owner: grant PokeCreds to one member")
    @app_commands.guild_only()
    async def add(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        amount: app_commands.Range[int, 1, 1_000_000_000],
    ) -> None:
        if not await self._owner_only(interaction):
            return
        community_id, player_id = await db.resolve_discord_player(interaction.guild, user)
        wallet = await db.change_player_PokeCreds(community_id, player_id, int(amount))
        await interaction.response.send_message(
            f"Added **{int(amount):,} PokeCreds** to {user.mention}. "
            f"New balance: **{int(wallet['PokeCreds']):,}**.",
            ephemeral=True,
        )

    @app_commands.command(name="set", description="Bot owner: set one member's PokeCreds balance")
    @app_commands.guild_only()
    async def set_balance(
        self,
        interaction: discord.Interaction,
        user: discord.Member,
        amount: app_commands.Range[int, 0, 1_000_000_000],
    ) -> None:
        if not await self._owner_only(interaction):
            return
        community_id, player_id = await db.resolve_discord_player(interaction.guild, user)
        await db.get_player_wallet(community_id, player_id)
        wallet = await db.fetchrow(
            """
            UPDATE player_wallets
            SET PokeCreds=$3, updated_at=NOW()
            WHERE community_id=$1 AND player_id=$2
            RETURNING PokeCreds
            """,
            community_id,
            player_id,
            int(amount),
        )
        await interaction.response.send_message(
            f"Set {user.mention}'s balance to **{int(wallet['PokeCreds']):,} PokeCreds**.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS player_daily_claims (
            community_id BIGINT NOT NULL,
            player_id BIGINT NOT NULL,
            claimed_at TIMESTAMPTZ,
            PRIMARY KEY (community_id, player_id),
            FOREIGN KEY (community_id, player_id)
                REFERENCES community_players (community_id, player_id) ON DELETE CASCADE
        )
        """
    )
    await bot.add_cog(PokeCredsCommands(bot))
    log.info("Cog loaded: PokeCredsCommands")
