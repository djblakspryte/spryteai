from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from operations import EXTENSIONS

log = logging.getLogger(__name__)
SERVICES = {
    "isle": "Steam / HUD API",
    "twitch": "Twitch integration",
    "overlay": "Pokémon stream overlay",
}


class ConfirmBotAction(discord.ui.View):
    def __init__(self, bot, *, restart: bool):
        super().__init__(timeout=60)
        self.bot = bot
        self.restart = restart

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if await self.bot.is_owner(interaction.user):
            return True
        await interaction.response.send_message("Only the bot owner can do this.", ephemeral=True)
        return False

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.is_finished():
            return
        self.stop()
        await interaction.response.edit_message(
            content="Restarting SpryteAI." if self.restart else "Stopping SpryteAI.", view=None,
        )
        async with self.bot.operations.lock:
            self.bot.restart_requested = self.restart
            await self.bot.close()


class OperationsView(discord.ui.View):
    def __init__(self, bot):
        super().__init__(timeout=600)
        self.bot = bot
        self.operations = bot.operations
        self.target = None
        self.target_menu.options = [
            discord.SelectOption(label=extension.rsplit(".", 1)[-1], value=extension)
            for extension in EXTENSIONS
        ] + [
            discord.SelectOption(label=label, value=f"service:{key}")
            for key, label in SERVICES.items()
        ]

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if await self.bot.is_owner(interaction.user):
            return True
        await interaction.response.send_message("Only the bot owner can operate this panel.", ephemeral=True)
        return False

    def status(self) -> str:
        if self.target is None:
            return "**SpryteAI operations**\nSelect an extension or service."
        if self.target.startswith("service:"):
            key = self.target.split(":", 1)[1]
            return f"**{SERVICES[key]}**\n{self.operations.service_status(key)}"
        state = "Loaded" if self.target in self.bot.extensions else "Unloaded"
        return f"**{self.target.rsplit('.', 1)[-1]}**\n{state}"

    @discord.ui.select(placeholder="Choose an extension or service", row=0)
    async def target_menu(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.target = select.values[0]
        await interaction.response.edit_message(content=self.status(), view=self)

    async def change(self, interaction: discord.Interaction, index: int) -> None:
        target = self.target
        if target is None:
            await interaction.response.send_message("Select an extension or service first.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with self.operations.lock:
                if target.startswith("service:"):
                    action = ("start", "stop", "restart")[index]
                    result = await self.operations.change_service(target.split(":", 1)[1], action)
                else:
                    action = ("load", "unload", "reload")[index]
                    changed = await self.operations.change_extension(target, action)
                    result = f"{action.title()} complete. " + (", ".join(changed) or "Already loaded.")
        except ValueError as exc:
            result = str(exc)
        except Exception:
            log.exception("Operations action failed for %s", target)
            result = "Action failed. Check the bot log. Earlier changes in this operation may have completed."
        else:
            log.info("Operations action %s on %s by %s", action, target, interaction.user.id)
        await interaction.edit_original_response(content=result)

    @discord.ui.button(label="Load / Start", style=discord.ButtonStyle.success, row=1)
    async def load(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.change(interaction, 0)

    @discord.ui.button(label="Unload / Stop", style=discord.ButtonStyle.danger, row=1)
    async def unload(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.change(interaction, 1)

    @discord.ui.button(label="Reload / Restart", style=discord.ButtonStyle.primary, row=1)
    async def reload(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.change(interaction, 2)

    @discord.ui.button(label="Sync Discord commands", row=2)
    async def sync(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with self.operations.lock:
                global_commands = await self.bot.tree.sync()
                guild_commands = await self.bot.sync_isle_guild_commands()
        except (ValueError, discord.HTTPException):
            log.exception("Operations command sync failed")
            await interaction.edit_original_response(content="Command sync failed. Check the bot log.")
            return
        await interaction.edit_original_response(
            content=f"Synced {len(global_commands)} global and {len(guild_commands or ())} Isle guild commands.",
        )


    @discord.ui.button(label="Restart bot", style=discord.ButtonStyle.danger, row=2)
    async def restart_bot(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Restart the SpryteAI process? This disconnects the bot briefly.",
            view=ConfirmBotAction(self.bot, restart=True), ephemeral=True,
        )

    @discord.ui.button(label="Stop bot", style=discord.ButtonStyle.danger, row=2)
    async def stop_bot(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            "Stop SpryteAI? Starting it again requires your host or process supervisor.",
            view=ConfirmBotAction(self.bot, restart=False), ephemeral=True,
        )


class OperationsCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="operations", description="Open the bot owner's runtime control panel")
    async def operations_panel(self, interaction: discord.Interaction):
        view = OperationsView(self.bot)
        if await view.interaction_check(interaction):
            await interaction.response.send_message(view.status(), view=view, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(OperationsCommands(bot))
