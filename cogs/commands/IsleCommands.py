"""Global Isle commands for verified player self-service."""
from __future__ import annotations

import asyncio
import logging
from typing import Literal
import os
import re
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from spryte_isle.db import IsleRepository
from spryte_isle.linking import LinkRepository, callback_url
from spryte_isle.parking_demo import queue, storage
from spryte_isle.vault_panel import VaultMenu
from spryte_isle.vault_map import GatewayMap
from spryte_isle.teleport_probe import run_probe
from cogs.commands.IsleEconomyCommands import IsleEconomyPanel

log = logging.getLogger(__name__)


def fmt(value, digits: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}" if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


class IsleCommands(commands.GroupCog, name="isle", group_name="isle", group_description="Link Steam and view your own dinosaur"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._persistent_panel = IslePanel()
        self._legacy_panel = LegacyIslePanel()
        self.gateway_map = GatewayMap()
        self.linking_enabled = bool(os.getenv("ISLE_LINK_CALLBACK"))
        if self.linking_enabled:
            callback_url()
        self._repo: IsleRepository | None = None
        self._pool_lock = asyncio.Lock()
        self._unloading = False
        self._active_probes: set[str] = set()

    async def _repository(self) -> IsleRepository:
        async with self._pool_lock:
            if self._unloading:
                raise RuntimeError("The Isle extension is unloading")
            if self._repo is None:
                async with asyncio.timeout(10):
                    self._repo = await IsleRepository.connect()
            return self._repo

    async def cog_load(self) -> None:
        self.bot.add_view(self._persistent_panel)
        self.bot.add_view(self._legacy_panel)

    async def cog_unload(self) -> None:
        self._persistent_panel.stop()
        self._legacy_panel.stop()
        self._unloading = True
        async with self._pool_lock:
            if self._repo is not None:
                await self._repo.close()
                self._repo = None

    async def _self_service(self, interaction: discord.Interaction) -> bool:
        if self.linking_enabled:
            return True
        await interaction.response.send_message("Steam linking is unavailable.", ephemeral=True)
        return False

    async def _fail(self, interaction: discord.Interaction) -> None:
        log.exception("The Isle database query failed")
        msg = "SpryteBridge data is temporarily unavailable. Try again shortly."
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)

    @app_commands.command(name="store", description="Park your active dinosaur")
    async def store(self, interaction: discord.Interaction, confirm: bool) -> None:
        await self._parking_request(interaction, confirm)

    @app_commands.command(name="restore", description="Apply a parked dinosaur to your active dinosaur of the same species")
    async def restore(self, interaction: discord.Interaction, stored_id: str, confirm: bool, location: Literal["current", "stored"] = "current") -> None:
        if not re.fullmatch(r"[1-9][0-9]{0,18}", stored_id):
            await interaction.response.send_message("Enter the ID from /isle stored.", ephemeral=True)
            return
        await self._parking_request(interaction, confirm, int(stored_id), location)

    async def _parking_request(self, interaction, confirm, stored_id=None, location="current"):
        if not await self._self_service(interaction):
            return
        if not confirm:
            await interaction.response.send_message(
                "Set confirm to True to proceed. Store slays your active dinosaur. "
                "Restore replaces stats on your active dinosaur of the same species.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            message = await queue(await self._repository(), interaction.user.id, stored_id, location)
        except Exception:
            await self._fail(interaction)
            return
        await interaction.followup.send(message, ephemeral=True)

    @app_commands.command(name="stored", description="List your parked dinosaurs and requests")
    async def stored(self, interaction: discord.Interaction) -> None:
        if not await self._self_service(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            rows = await storage(await self._repository(), interaction.user.id)
        except Exception:
            await self._fail(interaction)
            return
        entries = [
            f"#{r['id']} {discord.utils.escape_markdown(r['species'][:80])} "
            f"— {r['state']} (growth {r['growth'] or 'pending'})"
            for r in rows
        ]
        await interaction.followup.send(
            chr(10).join(entries) or "No parked dinosaurs or pending requests.",
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="panel", description="Post a shared Isle control panel")
    async def panel(self, interaction: discord.Interaction) -> None:
        embed = discord.Embed(title="SpryteHaven | The Isle", color=0xB49762,
                              description="Manage parked dinosaurs, check live stats, and connect Steam.")
        embed.add_field(name="Dinosaur Vault", value="Browse, park, and restore your dinos.", inline=False)
        embed.add_field(name="In-Game Tools", value="Check your active dino’s stats.", inline=False)
        embed.add_field(name="Steam Account", value="Link or manage your Steam account.", inline=False)
        embed.add_field(name="Isle Economy", value="Claim Isle Credits and buy dinosaur Growth Passes.", inline=False)
        await interaction.response.send_message(embed=embed, view=IslePanel())

    @app_commands.command(name="teleport-test", description="Teleport your dinosaur to the fixed test waypoint")
    async def teleport_test(self, interaction: discord.Interaction) -> None:
        await self._teleport_test(interaction)

    async def _teleport_test(self, interaction: discord.Interaction) -> None:
        directory = os.getenv("ISLE_TELEPORT_PROBE_DIR")
        if not directory:
            await interaction.response.send_message("Teleport testing is unavailable.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if not await self.bot.is_owner(interaction.user):
                await interaction.followup.send("This teleport test is restricted to the bot owner.", ephemeral=True)
                return
            repo = await self._repository()
            player = await repo.own_player(interaction.user.id)
            if player is None:
                message = "Use /isle link to verify your Steam account first."
            elif not player["is_connected"] or not player["is_online"]:
                message = "Spawn in on SpryteHaven before running the test."
            else:
                steam_id = str(player["verified_steam_id"])
                if steam_id in self._active_probes:
                    message = "Your teleport test is already running."
                else:
                    self._active_probes.add(steam_id)
                    try:
                        message = await run_probe(Path(directory), steam_id)
                    finally:
                        self._active_probes.discard(steam_id)
        except Exception:
            log.exception("Teleport test failed")
            message = "The teleport test could not run. Check the bot log and shared folder."
        await interaction.followup.send(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="link", description="Start private Steam account verification")
    async def link(self, interaction: discord.Interaction) -> None:
        await self._link(interaction)

    async def _link(self, interaction: discord.Interaction) -> None:
        if not await self._self_service(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            repo = await self._repository()
            state = await LinkRepository(repo.pool).start(interaction.user.id)
            view = discord.ui.View()
            view.add_item(discord.ui.Button(label="Sign in through Steam", url=callback_url().removesuffix("/callback") + "/start?state=" + state))
            await interaction.followup.send(
                "Sign in through Steam, then use Enter Code on the panel or /isle confirm. "
                "You have 10 minutes.", view=view, ephemeral=True,
            )
        except Exception:
            await self._fail(interaction)

    @app_commands.command(name="confirm", description="Confirm the private code from Steam sign-in")
    async def confirm(self, interaction: discord.Interaction, code: str) -> None:
        await self._confirm(interaction, code)

    async def _confirm(self, interaction: discord.Interaction, code: str) -> None:
        if not await self._self_service(interaction):
            return
        code = code.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{16}", code):
            await interaction.response.send_message("Enter the code from the Steam sign-in page.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            repo = await self._repository()
            message = await LinkRepository(repo.pool).confirm(interaction.user.id, code)
            await interaction.followup.send(message, ephemeral=True)
        except Exception:
            await self._fail(interaction)

    @app_commands.command(name="unlink", description="Remove your own Steam link")
    async def unlink(self, interaction: discord.Interaction) -> None:
        await self._unlink(interaction)

    async def _unlink(self, interaction: discord.Interaction) -> None:
        if not await self._self_service(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            repo = await self._repository()
            removed = await LinkRepository(repo.pool).unlink(interaction.user.id)
            await interaction.followup.send(
                "Steam link removed." if removed else "No Steam account was linked. Any pending request was cleared.",
                ephemeral=True,
            )
        except Exception:
            await self._fail(interaction)

    @app_commands.command(name="me", description="Show your own live dinosaur")
    async def me(self, interaction: discord.Interaction) -> None:
        await self._me(interaction)

    async def _me(self, interaction: discord.Interaction) -> None:
        if not await self._self_service(interaction):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            repo = await self._repository()
            row = await repo.own_player(interaction.user.id)
            if row is None:
                message = "Use /isle link to verify your Steam account first."
            elif not row["is_connected"] or not row["is_online"]:
                message = "You have no live dinosaur recorded on this server. Join the game and try again."
            else:
                species = discord.utils.escape_markdown(row["species"] or "Unknown")
                message = (
                    f"**{species}**\n"
                    f"Growth: {fmt(row['growth'], 3)} | Health: {fmt(row['health'])}/{fmt(row['max_health'])}\n"
                    f"Stamina: {fmt(row['stamina'])}/{fmt(row['max_stamina'])} | "
                    f"Hunger: {fmt(row['hunger'])} | Thirst: {fmt(row['thirst'])}\n"
                    f"World XYZ (cm): {fmt(row['pos_x'])}, {fmt(row['pos_y'])}, {fmt(row['pos_z'])}"
                )
            await interaction.followup.send(message, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            await self._fail(interaction)


class SteamCodeModal(discord.ui.Modal, title="Confirm Steam link"):
    code = discord.ui.Label(
        text="Private confirmation code",
        component=discord.ui.TextInput(min_length=16, max_length=16),
    )

    def __init__(self, cog: IsleCommands, user_id: int) -> None:
        super().__init__(timeout=600)
        self.cog = cog
        self.user_id = user_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog._confirm(interaction, self.code.component.value)


class LegacyIslePanel(discord.ui.View):
    def __init__(self) -> None:
        super().__init__(timeout=None)

    async def _active_cog(self, interaction: discord.Interaction) -> IsleCommands | None:
        cog = interaction.client.get_cog("isle")
        if cog is None:
            await interaction.response.send_message("Isle controls are temporarily unavailable.", ephemeral=True)
        return cog

    @discord.ui.button(label="Dinosaur Storage", style=discord.ButtonStyle.primary,
                       custom_id="spryteai:isle:vault", row=1)
    async def vault(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        cog = await self._active_cog(interaction)
        await show_vault(interaction, cog)

    @discord.ui.button(label="Link Steam", style=discord.ButtonStyle.primary, custom_id="spryteai:isle:link")
    async def link_steam(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if (cog := await self._active_cog(interaction)) is not None:
            await cog._link(interaction)

    @discord.ui.button(label="Enter Code", style=discord.ButtonStyle.secondary, custom_id="spryteai:isle:confirm")
    async def enter_code(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        cog = await self._active_cog(interaction)
        if cog is not None and await cog._self_service(interaction):
            await interaction.response.send_modal(SteamCodeModal(cog, interaction.user.id))

    @discord.ui.button(label="My Dinosaur", style=discord.ButtonStyle.success, custom_id="spryteai:isle:me")
    async def my_dinosaur(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if (cog := await self._active_cog(interaction)) is not None:
            await cog._me(interaction)

    @discord.ui.button(label="Teleport Test", style=discord.ButtonStyle.secondary, custom_id="spryteai:isle:teleport-test", row=1)
    async def teleport_test(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if (cog := await self._active_cog(interaction)) is not None:
            await cog._teleport_test(interaction)

    @discord.ui.button(label="Unlink Steam", style=discord.ButtonStyle.danger, custom_id="spryteai:isle:unlink")
    async def unlink_steam(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if (cog := await self._active_cog(interaction)) is not None:
            await cog._unlink(interaction)


async def show_vault(interaction, cog):
    if cog is None or not await cog._self_service(interaction):
        return
    view = VaultMenu(interaction.user.id, cog)
    await interaction.response.send_message(embed=view.card(), view=view, ephemeral=True)


class IslePanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Dinosaur Vault", style=discord.ButtonStyle.primary, custom_id="spryteai:isle:hub:vault")
    async def vault(self, interaction, button):
        cog = interaction.client.get_cog("isle")
        if cog is None:
            await interaction.response.send_message("Isle tools are temporarily unavailable.", ephemeral=True)
            return
        await show_vault(interaction, cog)

    @discord.ui.button(label="In-Game Tools", custom_id="spryteai:isle:hub:game")
    async def game(self, interaction, button):
        await interaction.response.send_message(
            embed=discord.Embed(title="In-Game Tools", description="View your live dinosaur’s vitals and position.",
                                color=0xB49762),
            view=IsleTools(interaction.user.id, steam=False), ephemeral=True)

    @discord.ui.button(label="Steam Account", custom_id="spryteai:isle:hub:steam")
    async def steam(self, interaction, button):
        await interaction.response.send_message(
            embed=discord.Embed(title="Steam Account", description="Link Steam to access your live dinosaur and storage.",
                                color=0xB49762),
            view=IsleTools(interaction.user.id, steam=True), ephemeral=True)


    @discord.ui.button(label="Isle Economy", style=discord.ButtonStyle.success,
                       custom_id="spryteai:isle:hub:economy")
    async def economy(self, interaction, button):
        cog = interaction.client.get_cog("IsleEconomyCommands")
        if cog is None:
            await interaction.response.send_message("The Isle economy is temporarily unavailable.", ephemeral=True)
            return
        embed = discord.Embed(
            title="Isle Economy",
            description="Isle Credits are stored on the game server and are separate from PokeCreds.",
            color=0xB49762,
        )
        await interaction.response.send_message(
            embed=embed,
            view=IsleEconomyPanel(interaction.user.id, cog),
            ephemeral=True,
        )


class IsleTools(LegacyIslePanel):
    def __init__(self, owner, steam):
        super().__init__()
        self.timeout = 300
        self.owner = owner
        self.remove_item(self.vault)
        self.remove_item(self.teleport_test)
        if steam:
            self.remove_item(self.my_dinosaur)
        else:
            for item in (self.link_steam, self.enter_code, self.unlink_steam):
                self.remove_item(item)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner:
            return True
        await interaction.response.send_message("Open the Isle panel to use your own controls.", ephemeral=True)
        return False


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(IsleCommands(bot))
    log.info("Cog loaded: IsleCommands")
