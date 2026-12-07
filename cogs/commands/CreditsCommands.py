from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from services import db

log = logging.getLogger(__name__)

DAILY_MIN_CREDITS = 200
DAILY_MAX_CREDITS = 500
DAILY_COOLDOWN = timedelta(hours=24)
DAILY_SOFT_CAP = 50_000




class CreditsPanel(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    async def _cog(self, interaction: discord.Interaction) -> "CreditsCommands | None":
        cog = interaction.client.get_cog("CreditsCommands")
        if cog is None:
            await interaction.response.send_message(
                "The credits panel is temporarily unavailable.", ephemeral=True
            )
            return None
        return cog

    @discord.ui.button(
        label="Balance",
        style=discord.ButtonStyle.secondary,
        custom_id="spryteai:credits:balance",
    )
    async def balance_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        cog = await self._cog(interaction)
        if cog is not None:
            await cog._send_balance(interaction, interaction.user, ephemeral=True)

    @discord.ui.button(
        label="Claim daily",
        style=discord.ButtonStyle.success,
        custom_id="spryteai:credits:daily",
    )
    async def daily_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        cog = await self._cog(interaction)
        if cog is not None:
            await cog._claim_daily(interaction)

    @discord.ui.button(
        label="Leaderboard",
        style=discord.ButtonStyle.primary,
        custom_id="spryteai:credits:leaderboard",
    )
    async def leaderboard_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        cog = await self._cog(interaction)
        if cog is not None:
            await cog._send_leaderboard(interaction, limit=10, ephemeral=True)




class CreditsCommands(commands.GroupCog, group_name="pokecreds", group_description="View and manage Pokémon PokeCreds"):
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

    async def _send_balance(
        self,
        interaction: discord.Interaction,
        target: discord.Member | discord.User,
        *,
        ephemeral: bool,
    ) -> None:
        community_id, _ = await self._community_player(interaction)
        _, player_id = await db.resolve_discord_player(interaction.guild, target)
        wallet = await db.get_player_wallet(community_id, player_id)
        embed = discord.Embed(
            title=f"{target.display_name if isinstance(target, discord.Member) else target.name}'s PokeCreds",
            description=f"**{int(wallet['credits']):,} PokeCreds**",
            color=discord.Color.gold(),
        )
        embed.add_field(name="Lifetime earned", value=f"{int(wallet['lifetime_earned']):,}", inline=True)
        embed.add_field(name="Lifetime spent", value=f"{int(wallet['lifetime_spent']):,}", inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=ephemeral)


    async def _send_leaderboard(
        self,
        interaction: discord.Interaction,
        *,
        limit: int,
        ephemeral: bool,
    ) -> None:
        community_id, _ = await self._community_player(interaction)
        rows = await db.fetch(
            """
            SELECT w.player_id, p.display_name, w.credits
            FROM player_wallets AS w
            JOIN community_players AS p
              ON p.community_id = w.community_id
             AND p.player_id = w.player_id
            WHERE w.community_id = $1
            ORDER BY w.credits DESC, LOWER(COALESCE(p.display_name, '')) ASC, w.player_id ASC
            LIMIT $2
            """,
            community_id,
            int(limit),
        )
        if not rows:
            await interaction.response.send_message(
                "No PokeCreds balances have been recorded yet.", ephemeral=ephemeral
            )
            return
        lines = []
        for index, row in enumerate(rows, start=1):
            display_name = row["display_name"] or f"Player {int(row['player_id'])}"
            lines.append(f"**{index}.** {display_name} — {int(row['credits']):,} PokeCreds")
        embed = discord.Embed(
            title="Community PokeCreds leaderboard",
            description="\\n".join(lines),
            color=discord.Color.gold(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=ephemeral)


    @app_commands.command(name="balance", description="View your credit balance or another member's")
    @app_commands.guild_only()
    async def balance(
        self,
        interaction: discord.Interaction,
        user: discord.Member | None = None,
    ) -> None:
        await self._send_balance(interaction, user or interaction.user, ephemeral=False)


    @app_commands.command(name="leaderboard", description="Show the top credit balances in this community")
    @app_commands.guild_only()
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        limit: app_commands.Range[int, 1, 25] = 10,
    ) -> None:
        await self._send_leaderboard(interaction, limit=int(limit), ephemeral=False)

    @app_commands.command(name="panel", description="Post the interactive credits panel")
    @app_commands.guild_only()
    async def panel(self, interaction: discord.Interaction) -> None:
        embed = discord.Embed(
            title="SpryteAI PokeCreds",
            description=(
                "Check your wallet, claim your daily reward, and see the community leaderboard."
                ""
            ),
            color=discord.Color.gold(),
        )
        embed.set_footer(text="Daily rewards are available once every 24 hours.")
        await interaction.response.send_message(embed=embed, view=CreditsPanel())

    @app_commands.command(name="daily", description="Claim a random PokeCreds reward once every 24 hours")
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction) -> None:
        await self._claim_daily(interaction)

    async def _claim_daily(self, interaction: discord.Interaction) -> None:
        community_id, player_id = await self._community_player(interaction)
        await interaction.response.defer()
        await db.get_player_wallet(community_id, player_id)

        status = "claimed"
        ready_at = None
        reward = random.randint(DAILY_MIN_CREDITS, DAILY_MAX_CREDITS)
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
                        SELECT credits
                        FROM player_wallets
                        WHERE community_id=$1 AND player_id=$2
                        FOR UPDATE
                        """,
                        community_id,
                        player_id,
                    )
                    balance = int(wallet["credits"] or 0) if wallet else 0
                    if balance + reward >= DAILY_SOFT_CAP:
                        status = "cap"
                    else:
                        updated = await connection.fetchrow(
                            """
                            UPDATE player_wallets
                            SET credits=credits+$3,
                                lifetime_earned=lifetime_earned+$3,
                                updated_at=NOW()
                            WHERE community_id=$1 AND player_id=$2
                            RETURNING credits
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
                        updated_balance = int(updated["credits"])

        if status == "cooldown" and ready_at is not None:
            await interaction.followup.send(
                f"You already claimed your daily PokeCreds. Try again {discord.utils.format_dt(ready_at, style='R')}."
            )
        elif status == "cap":
            await interaction.followup.send(
                f"Daily claim unavailable: your balance must stay below {DAILY_SOFT_CAP :,} PokeCreds."
            )
        else:
            await interaction.followup.send(
                f"You claimed **{reward:,} PokeCreds**. Your balance is now **{updated_balance:,}**."
            )

    @app_commands.command(name="add", description="Bot owner: grant credits to one member")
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
        wallet = await db.change_player_credits(community_id, player_id, int(amount))
        await interaction.response.send_message(
            f"Added **{int(amount):,} PokeCreds** to {user.mention}. "
            f"New balance: **{int(wallet['credits']):,}**.",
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
            SET credits=$3, updated_at=NOW()
            WHERE community_id=$1 AND player_id=$2
            RETURNING credits
            """,
            community_id,
            player_id,
            int(amount),
        )
        await interaction.response.send_message(
            f"Set {user.mention}'s balance to **{int(wallet['credits']):,} PokeCreds**.",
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
    await bot.add_cog(CreditsCommands(bot))
    bot.add_view(CreditsPanel())
    log.info("Cog loaded: CreditsCommands")
