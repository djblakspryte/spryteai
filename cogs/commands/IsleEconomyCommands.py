"""Discord commands for the server-SQL-backed Isle economy."""
from __future__ import annotations

import logging
import random
from datetime import timezone

import discord
from discord import app_commands
from discord.ext import commands

from spryte_isle.db import IsleRepository
from spryte_isle.economy import (
    DAILY_MAX_CREDITS,
    DAILY_MIN_CREDITS,
    DAILY_SOFT_CAP,
    IsleEconomy,
)

log = logging.getLogger(__name__)


class IsleEconomyCommands(commands.GroupCog, group_name="isle-economy",
                          group_description="Earn and spend The Isle server credits"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._repo: IsleRepository | None = None

    async def cog_unload(self) -> None:
        if self._repo is not None:
            await self._repo.close()
            self._repo = None

    async def _economy(self) -> IsleEconomy:
        if self._repo is None:
            self._repo = await IsleRepository.connect()
        return IsleEconomy(self._repo)

    async def _error(self, interaction: discord.Interaction) -> None:
        log.exception("Isle economy request failed")
        message = "The Isle economy is temporarily unavailable. Try again shortly."
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)

    @app_commands.command(name="balance", description="Check your Isle server-credit balance")
    @app_commands.guild_only()
    async def balance(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            wallet = await (await self._economy()).balance(interaction.user.id)
            if wallet is None:
                message = "Link your Steam account first with /isle link."
            else:
                message = (
                    f"**Isle Credits:** {wallet['credits']:,}\n"
                    f"Lifetime earned: {wallet['lifetime_earned']:,} · "
                    f"spent: {wallet['lifetime_spent']:,}"
                )
            await interaction.followup.send(message, ephemeral=True)
        except Exception:
            await self._error(interaction)

    @app_commands.command(name="daily", description="Claim your daily Isle credits")
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            reward = random.randint(DAILY_MIN_CREDITS, DAILY_MAX_CREDITS)
            result = await (await self._economy()).claim_daily(interaction.user.id, reward)
            if result["status"] == "unlinked":
                message = "Link your Steam account first with /isle link."
            elif result["status"] == "cooldown":
                ready = result["ready_at"].replace(tzinfo=timezone.utc)
                message = f"You already claimed your daily Isle credits. Try again {discord.utils.format_dt(ready, style='R')}."
            elif result["status"] == "cap":
                message = f"Daily claim unavailable: your balance must stay at or below {DAILY_SOFT_CAP:,} credits."
            else:
                message = f"You claimed **{result['reward']:,} Isle Credits**. Balance: **{result['balance']:,}**."
            await interaction.followup.send(message, ephemeral=True)
        except Exception:
            await self._error(interaction)

    @app_commands.command(name="shop", description="Browse dinosaur Growth Pass prices")
    @app_commands.guild_only()
    async def shop(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            rows = await (await self._economy()).catalog()
            if not rows:
                message = "The Isle store has no active offers yet. Staff must load the approved species tiers and prices into the server SQL catalog."
            else:
                lines = [
                    f"**{discord.utils.escape_markdown(row['species'])}** · "
                    f"{discord.utils.escape_markdown(row['tier'])} · {int(row['price']):,} Isle Credits"
                    for row in rows
                ]
                message = "**Growth Pass Store**\n" + "\n".join(lines)
            await interaction.followup.send(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            await self._error(interaction)

    async def _species_choices(self, interaction: discord.Interaction, current: str):
        try:
            rows = await (await self._economy()).catalog(current)
            return [
                app_commands.Choice(
                    name=f"{row['species']} · {int(row['price']):,} credits"[:100],
                    value=row["species"],
                )
                for row in rows
            ]
        except Exception:
            log.exception("Unable to load Isle store autocomplete choices")
            return []

    @app_commands.command(name="buy", description="Buy a Growth Pass for a dinosaur species")
    @app_commands.guild_only()
    @app_commands.describe(species="Choose a species from the Isle store")
    @app_commands.autocomplete(species=_species_choices)
    async def buy(self, interaction: discord.Interaction, species: str) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            result = await (await self._economy()).buy_growth_pass(
                interaction.user.id, species, interaction.id
            )
            if result["status"] == "unlinked":
                message = "Link your Steam account first with /isle link."
            elif result["status"] == "unavailable":
                message = "That species is not currently available in the Isle store."
            elif result["status"] == "insufficient":
                message = (
                    f"You need {result['price']:,} Isle Credits but have "
                    f"{result['balance']:,}."
                )
            else:
                message = (
                    f"Purchased a **{result['tier']} Growth Pass** for "
                    f"**{discord.utils.escape_markdown(result['species'])}** for "
                    f"{result['price']:,} Isle Credits. Remaining balance: "
                    f"{result['balance']:,}. The purchase is recorded in the game server database."
                )
            await interaction.followup.send(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            await self._error(interaction)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(IsleEconomyCommands(bot))
    log.info("Cog loaded: IsleEconomyCommands")
