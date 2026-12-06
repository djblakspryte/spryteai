"""Allowlisted runtime operations for the bot owner."""
from __future__ import annotations

import asyncio

from features import FEATURES

EXTENSIONS = tuple(extension for feature in FEATURES.values() for extension in feature.extensions)
PANEL_EXTENSION = "cogs.commands.OperationsCommands"
POKEMON = "cogs.commands.PokeCordCommands"

# Hard dependencies only. Twitch bridges to Pokémon and raids when available.
REQUIRES = {
    f"cogs.commands.{name}": (POKEMON,)
    for name in ("PokeNavCommands", "RaidCommands", "WorldCommands")
}


class Operations:
    def __init__(self, bot):
        self.bot = bot
        self.lock = asyncio.Lock()

    def extension_plan(self, target: str, action: str) -> list[str]:
        if target not in EXTENSIONS:
            raise ValueError("Unknown extension.")
        if action not in {"load", "unload", "reload"}:
            raise ValueError("Unknown extension action.")
        loaded = set(self.bot.extensions)
        if target not in loaded and action in {"unload", "reload"}:
            raise ValueError("Load this extension first.")
        selected = {target}

        if action != "load":
            # Collect loaded dependents without touching unrelated features.
            while True:
                dependents = {
                    extension for extension in loaded - selected
                    if selected.intersection(REQUIRES.get(extension, ()))
                }
                neighbors = dependents
                if action == "reload":
                    neighbors |= {dependency for extension in selected for dependency in REQUIRES.get(extension, ())}
                if neighbors <= selected:
                    break
                selected.update(neighbors)

        ordered: list[str] = []

        def visit(extension: str) -> None:
            if extension in ordered:
                return
            if action != "unload":
                for dependency in REQUIRES.get(extension, ()):
                    visit(dependency)
            ordered.append(extension)

        for extension in EXTENSIONS:
            if extension in selected:
                visit(extension)
        return list(reversed(ordered)) if action == "unload" else ordered

    async def change_extension(self, target: str, action: str) -> list[str]:
        if target == PANEL_EXTENSION and action == "unload":
            raise ValueError("Keep Operations loaded so you can recover other extensions.")
        plan = self.extension_plan(target, action)
        changed = []
        for extension in plan:
            if action == "unload":
                await self.bot.unload_extension(extension)
            elif extension not in self.bot.extensions:
                await self.bot.load_extension(extension)
            elif action == "reload":
                await self.bot.reload_extension(extension)
            else:
                continue
            changed.append(extension.rsplit(".", 1)[-1])
        return changed

    def service_status(self, service: str) -> str:
        if service == "isle":
            web = self.bot.isle_web
            if not web or not web.task or web.task.done():
                return "Stopped"
            return "Running" if web.server.started else "Starting"
        twitch = self.bot.get_cog("TwitchCommands")
        if twitch is None:
            return "Unavailable (load TwitchCommands)"
        if service == "overlay":
            return "Running" if twitch.overlay.started else "Stopped"
        if twitch.manager.session is not None:
            return "Running" if twitch.manager.api is not None else "Not configured"
        if twitch._startup_task and not twitch._startup_task.done():
            return "Starting"
        return "Stopped"

    async def change_service(self, service: str, action: str) -> str:
        if service not in {"isle", "twitch", "overlay"} or action not in {"start", "stop", "restart"}:
            raise ValueError("Unknown service or action.")
        if service == "isle":
            if action in {"stop", "restart"}:
                await self.bot.stop_isle_web()
            if action in {"start", "restart"}:
                await self.bot.start_isle_web()
            return self.service_status(service)

        twitch = self.bot.get_cog("TwitchCommands")
        if twitch is None:
            raise ValueError("Load TwitchCommands first.")
        if service == "overlay":
            start, stop = twitch.overlay.start, twitch.overlay.close
        else:
            start, stop = twitch.start_integration, twitch.stop_integration
        if action in {"stop", "restart"}:
            await stop()
        if action in {"start", "restart"}:
            await start()
        return self.service_status(service)
