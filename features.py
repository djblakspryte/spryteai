"""Deployment feature configuration and extension loading."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from discord.ext import commands

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Feature:
    extensions: tuple[str, ...]
    requires: tuple[str, ...] = ()


FEATURES = {
    "core": Feature((
        "cogs.commands.AdminCommands",
        "cogs.commands.BlaklistCommands",
        "cogs.commands.CommunityCommands",
        "cogs.commands.ConfigCommands",
        "cogs.commands.GeneralCommands",
        "cogs.commands.InviteCommands",
        "cogs.commands.OperationsCommands",
        "cogs.listeners.AdminListeners",
    )),
    "experience": Feature(("cogs.commands.ExperienceCommands", "cogs.listeners.ExperienceListeners")),
    "pokemon": Feature((
        "cogs.commands.PokeCordCommands",
        "cogs.commands.PokeNavCommands",
        "cogs.commands.CreditsCommands",
        "cogs.commands.WorldCommands",
    )),
    "raids": Feature(("cogs.commands.RaidCommands",), requires=("pokemon",)),
    "streaming": Feature(("cogs.commands.StreamCommands",)),
    "twitch": Feature(("cogs.commands.TwitchCommands",)),
    "isle": Feature((
        "cogs.commands.IsleCommands",
        "cogs.commands.IsleEconomyCommands",
    )),
}


def enabled_features(settings: object) -> tuple[str, ...]:
    if not isinstance(settings, Mapping):
        raise ValueError("bot.features must be an object mapping feature names to booleans")

    for name, value in settings.items():
        if name not in FEATURES or name == "core":
            raise ValueError(f"Unknown optional bot feature: {name}")
        if type(value) is not bool:
            raise ValueError(f"bot.features.{name} must be true or false")

    selected = {name for name in FEATURES if settings.get(name, True)}
    ordered = []

    def add(name: str) -> bool:
        if name not in selected:
            return False
        if name in ordered:
            return True
        for dependency in FEATURES[name].requires:
            if not add(dependency):
                log.warning("Skipping %s because %s is disabled", name, dependency)
                return False
        ordered.append(name)
        return True

    for name in FEATURES:
        add(name)
    return tuple(ordered)


async def load_feature_extensions(bot: commands.Bot, features: tuple[str, ...]) -> None:
    for name in features:
        for extension in FEATURES[name].extensions:
            try:
                await bot.load_extension(extension)
            except commands.ExtensionAlreadyLoaded:
                log.debug("Extension already loaded: %s", extension)
            except commands.ExtensionError:
                log.exception("Failed to load extension %s for feature %s", extension, name)
