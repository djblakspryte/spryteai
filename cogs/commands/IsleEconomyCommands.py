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


class IsleStorePanel(discord.ui.View):
    """Paginated species selector for Growth Pass purchases."""
    def __init__(self, owner: int, cog: "IsleEconomyCommands", rows: list[dict]) -> None:
        super().__init__(timeout=300)
        self.owner = owner
        self.cog = cog
        self.rows = rows
        self.page = 0
        self.selected_species: str | None = None
        self._add_selector()
        self.previous_button = discord.ui.Button(label="Previous", style=discord.ButtonStyle.secondary, row=1, disabled=True)
        self.previous_button.callback = self.previous
        self.add_item(self.previous_button)
        self.next_button = discord.ui.Button(label="Next", style=discord.ButtonStyle.secondary, row=1, disabled=len(rows) <= 25)
        self.next_button.callback = self.next
        self.add_item(self.next_button)
        self.buy_button = discord.ui.Button(label="Purchase selected", style=discord.ButtonStyle.success, row=2, disabled=True)
        self.buy_button.callback = self.purchase
        self.add_item(self.buy_button)
        self.back_button = discord.ui.Button(label="Back to Dinosaur Vault", style=discord.ButtonStyle.secondary, row=2)
        self.back_button.callback = self.back_to_vault
        self.add_item(self.back_button)

    def _page_rows(self) -> list[dict]:
        return self.rows[self.page * 25:(self.page + 1) * 25]

    def _add_selector(self) -> None:
        options = [
            discord.SelectOption(
                label=str(row["species"])[:100],
                value=str(row["species"]),
                description=f"{row['tier']} · {int(row['price']):,} Isle Credits"[:100],
            )
            for row in self._page_rows()
        ]
        self.selector = discord.ui.Select(
            placeholder="Choose a dinosaur species",
            options=options,
            row=0,
        )
        self.selector.callback = self.select_species
        self.add_item(self.selector)

    def card(self) -> discord.Embed:
        lines = [
            f"**{discord.utils.escape_markdown(row['species'])}** · "
            f"{discord.utils.escape_markdown(row['tier'])} · {int(row['price']):,} Isle Credits"
            for row in self._page_rows()
        ]
        return discord.Embed(
            title="Buy a Growth Pass",
            description="Choose a species, then purchase its pass.\n\n" + "\n".join(lines),
            color=0xB49762,
        ).set_footer(text=f"Page {self.page + 1} of {max(1, (len(self.rows) + 24) // 25)}")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner:
            return True
        await interaction.response.send_message("Open the Isle panel to use your own store.", ephemeral=True)
        return False

    async def select_species(self, interaction: discord.Interaction) -> None:
        self.selected_species = self.selector.values[0]
        self.buy_button.disabled = False
        await interaction.response.edit_message(embed=self.card(), view=self)

    async def previous(self, interaction: discord.Interaction) -> None:
        self.page = max(0, self.page - 1)
        self.selected_species = None
        self.buy_button.disabled = True
        self.previous_button.disabled = self.page == 0
        self.next_button.disabled = False
        self.remove_item(self.selector)
        self._add_selector()
        await interaction.response.edit_message(embed=self.card(), view=self)

    async def next(self, interaction: discord.Interaction) -> None:
        self.page = min((len(self.rows) - 1) // 25, self.page + 1)
        self.selected_species = None
        self.buy_button.disabled = True
        self.previous_button.disabled = False
        self.next_button.disabled = (self.page + 1) * 25 >= len(self.rows)
        self.remove_item(self.selector)
        self._add_selector()
        await interaction.response.edit_message(embed=self.card(), view=self)

    async def back_to_vault(self, interaction: discord.Interaction) -> None:
        from spryte_isle.vault_panel import VaultMenu
        isle_cog = interaction.client.get_cog("isle")
        if isle_cog is None:
            await interaction.response.send_message("Dinosaur Vault is temporarily unavailable.", ephemeral=True)
            return
        view = VaultMenu(self.owner, isle_cog)
        await interaction.response.edit_message(embed=view.card(), view=view, attachments=[])

    async def purchase(self, interaction: discord.Interaction) -> None:
        if self.selected_species is None:
            await interaction.response.send_message("Choose a dinosaur species first.", ephemeral=True)
            return
        await interaction.response.defer()
        try:
            result = await (await self.cog._economy()).buy_growth_pass(
                interaction.user.id, self.selected_species, interaction.id
            )
            if result["status"] == "unlinked":
                message = "Link your Steam account first with /isle link."
            elif result["status"] == "unavailable":
                message = "That species is no longer available in the Isle store."
            elif result["status"] == "insufficient":
                message = f"You need {result['price']:,} Isle Credits but have {result['balance']:,}."
            else:
                message = (
                    f"Purchased a **{result['tier']} Growth Pass** for "
                    f"**{discord.utils.escape_markdown(result['species'])}** for "
                    f"{result['price']:,} Isle Credits. Remaining balance: {result['balance']:,}."
                )
                from spryte_isle.vault_panel import VaultMenu
                isle_cog = interaction.client.get_cog("isle")
                if isle_cog is not None:
                    menu = VaultMenu(self.owner, isle_cog)
                    await interaction.edit_original_response(content=message, embed=menu.card(), view=menu)
                else:
                    from spryte_isle.vault_panel import VaultMenu
                isle_cog = interaction.client.get_cog("isle")
                if isle_cog is not None:
                    menu = VaultMenu(self.owner, isle_cog)
                    await interaction.edit_original_response(content=message, embed=menu.card(), view=menu)
                else:
                    await interaction.edit_original_response(content=message, embed=None, view=None)
                return
            await interaction.followup.send(message, ephemeral=True)
        except Exception:
            await self.cog._error(interaction)


class IsleRedemptionPanel(discord.ui.View):
    """Select an owned Growth Pass and queue its redemption."""
    def __init__(self, owner: int, cog: "IsleEconomyCommands", rows: list[dict]) -> None:
        super().__init__(timeout=300)
        self.owner = owner
        self.cog = cog
        self.rows = rows
        self.purchase_id: int | None = None
        options = [
            discord.SelectOption(
                label=f"{row['species']} · #{row['purchase_id']}"[:100],
                value=str(row["purchase_id"]),
                description=f"{row['tier']} · {int(row['price']):,} Isle Credits"[:100],
            )
            for row in rows
        ]
        self.selector = discord.ui.Select(placeholder="Choose a purchased Growth Pass", options=options)
        self.selector.callback = self.select_pass
        self.add_item(self.selector)
        self.redeem_button = discord.ui.Button(
            label="Redeem selected pass", style=discord.ButtonStyle.success, row=1, disabled=True
        )
        self.redeem_button.callback = self.redeem
        self.add_item(self.redeem_button)
        self.back_button = discord.ui.Button(label="Back to Dinosaur Vault", style=discord.ButtonStyle.secondary, row=1)
        self.back_button.callback = self.back_to_vault
        self.add_item(self.back_button)

    def card(self) -> discord.Embed:
        lines = [
            f"**#{row['purchase_id']} {discord.utils.escape_markdown(row['species'])}** · "
            f"{discord.utils.escape_markdown(row['tier'])} · {int(row['price']):,} Isle Credits"
            for row in self.rows
        ]
        return discord.Embed(
            title="Redeem a Growth Pass",
            description="Choose a pass to queue it for server-side fulfillment.\\n\\n" + "\\n".join(lines),
            color=0xB49762,
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner:
            return True
        await interaction.response.send_message("Open Dinosaur Vault to use your own passes.", ephemeral=True)
        return False

    async def select_pass(self, interaction: discord.Interaction) -> None:
        self.purchase_id = int(self.selector.values[0])
        self.redeem_button.disabled = False
        await interaction.response.edit_message(embed=self.card(), view=self)

    async def back_to_vault(self, interaction: discord.Interaction) -> None:
        from spryte_isle.vault_panel import VaultMenu
        isle_cog = interaction.client.get_cog("isle")
        if isle_cog is None:
            await interaction.response.send_message("Dinosaur Vault is temporarily unavailable.", ephemeral=True)
            return
        view = VaultMenu(self.owner, isle_cog)
        await interaction.response.edit_message(embed=view.card(), view=view, attachments=[])

    async def redeem(self, interaction: discord.Interaction) -> None:
        if self.purchase_id is None:
            await interaction.response.send_message("Choose a Growth Pass first.", ephemeral=True)
            return
        await interaction.response.defer()
        try:
            result = await (await self.cog._economy()).request_redemption(
                interaction.user.id, self.purchase_id
            )
            if result["status"] == "unlinked":
                message = "Link your Steam account first with /isle link."
            elif result["status"] == "unavailable":
                message = "That pass is no longer available to redeem."
            else:
                message = (
                    f"Redemption request queued for **{discord.utils.escape_markdown(result['species'])}** "
                    f"(pass #{result['purchase_id']}). It is stored in the server database for fulfillment."
                )
                await interaction.edit_original_response(content=message, embed=None, view=None)
                return
            await interaction.followup.send(message, ephemeral=True)
        except Exception:
            await self.cog._error(interaction)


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

    async def open_redemptions(self, interaction: discord.Interaction, owner: int) -> None:
        await interaction.response.defer()
        try:
            rows = await (await self._economy()).available_passes(owner)
            if not rows:
                await interaction.followup.send("You have no unredeemed Growth Passes.", ephemeral=True)
                return
            view = IsleRedemptionPanel(owner, self, rows)
            await interaction.edit_original_response(embed=view.card(), view=view, attachments=[])
        except Exception:
            await self._error(interaction)

    async def open_store(self, interaction: discord.Interaction, owner: int) -> None:
        await interaction.response.defer()
        try:
            rows = await (await self._economy()).catalog(limit=500)
            if not rows:
                await interaction.followup.send(
                    "The Isle store has no active dinosaur offers yet. Staff must add the approved tier prices to the server SQL catalog.",
                    ephemeral=True,
                )
                return
            view = IsleStorePanel(owner, self, rows)
            await interaction.edit_original_response(embed=view.card(), view=view, attachments=[])
        except Exception:
            await self._error(interaction)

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
