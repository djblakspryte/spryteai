"""Deployment settings shared by startup, manual sync, and the Isle cog."""
import os


def discord_guild_id() -> int | None:
    value = os.getenv("ISLE_DISCORD_GUILD_ID", "").strip()
    if not value:
        return None
    if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**64:
        raise ValueError("ISLE_DISCORD_GUILD_ID must be a valid Discord guild ID")
    return int(value)
