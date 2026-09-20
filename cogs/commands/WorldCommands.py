from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from config import BRAND_NAME
from services import db

log = logging.getLogger(__name__)

WEATHER_CHOICES = [
    app_commands.Choice(name="Clear", value="clear"),
    app_commands.Choice(name="Rain", value="rain"),
    app_commands.Choice(name="Thunderstorm", value="thunderstorm"),
    app_commands.Choice(name="Snow", value="snow"),
    app_commands.Choice(name="Fog", value="fog"),
    app_commands.Choice(name="Harsh Sun", value="harsh-sun"),
    app_commands.Choice(name="Sandstorm", value="sandstorm"),
]

PHASE_CHOICES = [
    app_commands.Choice(name="Dawn", value="dawn"),
    app_commands.Choice(name="Day", value="day"),
    app_commands.Choice(name="Dusk", value="dusk"),
    app_commands.Choice(name="Night", value="night"),
]

FACILITY_CHOICES = [
    app_commands.Choice(name="Pokémon Center", value="pokemon-center"),
    app_commands.Choice(name="Poké Mart", value="poke-mart"),
    app_commands.Choice(name="Research Lab", value="research-lab"),
    app_commands.Choice(name="Day Care", value="day-care"),
    app_commands.Choice(name="Safari Zone", value="safari-zone"),
    app_commands.Choice(name="Battle Tower", value="battle-tower"),
    app_commands.Choice(name="Community Gym", value="community-gym"),
]

FACILITY_NAMES = {
    "pokemon-center": "🏥 Pokémon Center",
    "poke-mart": "🛒 Poké Mart",
    "research-lab": "🔬 Research Lab",
    "day-care": "🥚 Day Care",
    "safari-zone": "🌿 Safari Zone",
    "battle-tower": "⚔️ Battle Tower",
    "community-gym": "🏅 Community Gym",
}


def facility_benefit(key: str, level: int) -> str:
    level = max(1, min(10, int(level)))
    bonus_steps = max(0, level - 1)
    if key == "pokemon-center":
        return f"Full-collection heal every {max(6, 24 - bonus_steps * 2)}h"
    if key == "poke-mart":
        return f"{min(25.0, bonus_steps * 2.5):g}% Poké Mart discount"
    if key == "research-lab":
        return f"+{bonus_steps * 5}% Research XP"
    if key == "day-care":
        return f"+{bonus_steps * 5}% Pokémon bond XP"
    if key == "safari-zone":
        chance = min(80, 30 + bonus_steps * 5)
        threshold = max(30, 80 - level * 5)
        return f"Outbreak species up to {chance}% of spawns · auto outbreak every {threshold} catches"
    if key == "battle-tower":
        return f"+{bonus_steps * 3}% battle mastery XP"
    if key == "community-gym":
        return f"+{bonus_steps * 3}% Gym credit rewards"
    return "Community upgrade"


class WorldCommands(commands.GroupCog, group_name="world-admin", group_description="Admin controls for the SpryteAI living world"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _community(self, interaction: discord.Interaction) -> int:
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage("World commands can only be used in a server.")
        community_id, _ = await db.resolve_discord_player(interaction.guild, interaction.user)
        return int(community_id)

    async def _admin(self, interaction: discord.Interaction) -> bool:
        if await self.bot.is_owner(interaction.user):
            return True
        member = interaction.user
        if isinstance(member, discord.Member):
            perms = member.guild_permissions
            if perms.administrator or perms.manage_guild:
                return True
        if interaction.response.is_done():
            await interaction.followup.send("You need **Manage Server** to change the world.", ephemeral=True)
        else:
            await interaction.response.send_message("You need **Manage Server** to change the world.", ephemeral=True)
        return False



    @app_commands.command(name="configure", description="Move or change conditions in this community's world")
    @app_commands.choices(weather=WEATHER_CHOICES, day_phase=PHASE_CHOICES)
    async def configure(
        self,
        interaction: discord.Interaction,
        region: str | None = None,
        location: str | None = None,
        weather: str | None = None,
        day_phase: str | None = None,
        season: str | None = None,
    ) -> None:
        if not await self._admin(interaction):
            return
        community_id = await self._community(interaction)
        changes = {}
        if region:
            changes["region"] = region.strip().lower().replace(" ", "-")
        if location:
            changes["location"] = location.strip().lower().replace(" ", "-")
        if weather:
            changes["weather"] = weather
        if day_phase:
            changes["day_phase"] = day_phase
        if season:
            changes["season"] = season.strip().lower().replace(" ", "-")
        if not changes:
            await interaction.response.send_message("Give me at least one world setting to change.", ephemeral=True)
            return
        world = await db.update_world_state(community_id, **changes)
        await db.add_world_event(
            community_id,
            "world-shift",
            "The world changed",
            description=(
                f"The community is now exploring {str(world['location']).replace('-', ' ').title()} "
                f"in {str(world['region']).replace('-', ' ').title()} under "
                f"{str(world['weather']).replace('-', ' ')} conditions."
            ),
            metadata=changes,
        )
        await interaction.response.send_message("✅ Community world updated.", ephemeral=True)

    @app_commands.command(name="boost", description="Adjust this world's encounter and shiny modifiers")
    async def boost(
        self,
        interaction: discord.Interaction,
        rare: app_commands.Range[float, 0.1, 5.0] = 1.0,
        epic: app_commands.Range[float, 0.1, 5.0] = 1.0,
        legendary: app_commands.Range[float, 0.1, 5.0] = 1.0,
        mythical: app_commands.Range[float, 0.1, 5.0] = 1.0,
        shiny: app_commands.Range[float, 0.1, 20.0] = 1.0,
    ) -> None:
        if not await self._admin(interaction):
            return
        community_id = await self._community(interaction)
        world = await db.get_world_state(community_id)
        modifiers = db.json_object(world["modifiers"], field="community_world_state.modifiers")
        modifiers["rarity_multipliers"] = {
            "rare": float(rare),
            "epic": float(epic),
            "legendary": float(legendary),
            "mythical": float(mythical),
        }
        modifiers["shiny_multiplier"] = float(shiny)
        await db.update_world_state(community_id, modifiers=modifiers)
        await db.add_world_event(
            community_id, "encounter-shift", "Encounter conditions shifted",
            description=(
                f"Rare ×{rare:g} · Epic ×{epic:g} · Legendary ×{legendary:g} · "
                f"Mythical ×{mythical:g} · Shiny ×{shiny:g}"
            ),
            metadata=modifiers,
        )
        await interaction.response.send_message(
            "✨ World encounter modifiers updated. Use all `1.0` values to reset to normal.",
            ephemeral=True,
        )







    @app_commands.command(name="outbreak", description="Admin: start a timed mass outbreak for one species")
    async def outbreak(
        self,
        interaction: discord.Interaction,
        dex_id: app_commands.Range[int, 1, 1025],
        duration_minutes: app_commands.Range[int, 5, 1440] = 45,
        encounter_chance: app_commands.Range[float, 0.05, 0.95] = 0.50,
        shiny_multiplier: app_commands.Range[float, 0.1, 10.0] = 1.50,
    ) -> None:
        if not await self._admin(interaction):
            return
        community_id = await self._community(interaction)
        species_name = f"dex-{int(dex_id)}"
        poke = self.bot.get_cog("PokeCord")
        if poke is not None and getattr(poke, "api", None) is not None:
            try:
                pokemon = await poke.api.pokemon(int(dex_id))
                species = await poke.api.get_json(pokemon["species"]["url"])
                species_name = str(species.get("name") or pokemon.get("name") or species_name)
            except Exception:
                log.exception("Unable to resolve outbreak species Dex #%s", dex_id)
        outbreak = await db.start_outbreak(
            community_id,
            int(dex_id),
            species_name,
            duration_seconds=int(duration_minutes) * 60,
            encounter_chance=float(encounter_chance),
            shiny_multiplier=float(shiny_multiplier),
            trigger_type="admin",
            metadata={"created_by": interaction.user.id},
        )
        await interaction.response.send_message(
            f"🌿 **{str(outbreak['species_name']).replace('-', ' ').title()} Mass Outbreak started!** "
            f"{float(outbreak['encounter_chance']) * 100:.0f}% encounter chance · "
            f"Shiny ×{float(outbreak['shiny_multiplier']):g} · "
            f"ends {discord.utils.format_dt(outbreak['ends_at'], style='R')}."
        )

    @app_commands.command(name="outbreak-end", description="Admin: end the active mass outbreak")
    async def outbreak_end(self, interaction: discord.Interaction) -> None:
        if not await self._admin(interaction):
            return
        community_id = await self._community(interaction)
        outbreak = await db.end_outbreak(community_id)
        if outbreak is None:
            await interaction.response.send_message("There is no active outbreak to end.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"🌿 The **{str(outbreak['species_name']).replace('-', ' ').title()}** outbreak has ended."
        )

    @app_commands.command(name="event", description="Create a timed community-world event with optional gameplay effects")
    async def event(
        self,
        interaction: discord.Interaction,
        title: str,
        description: str,
        duration_minutes: app_commands.Range[int, 5, 10080] = 60,
        event_type: str = "community-event",
        shiny_multiplier: app_commands.Range[float, 0.1, 10.0] = 1.0,
        rare_multiplier: app_commands.Range[float, 0.1, 10.0] = 1.0,
        research_multiplier: app_commands.Range[float, 0.1, 10.0] = 1.0,
        materials_multiplier: app_commands.Range[float, 0.1, 10.0] = 1.0,
    ) -> None:
        if not await self._admin(interaction):
            return
        community_id = await self._community(interaction)
        effects = {
            "shiny_multiplier": float(shiny_multiplier),
            "research_multiplier": float(research_multiplier),
            "materials_multiplier": float(materials_multiplier),
            "rarity_multipliers": {"rare": float(rare_multiplier)},
        }
        event = await db.add_world_event(
            community_id,
            event_type.strip().lower().replace(" ", "-"),
            title,
            description=description,
            duration_seconds=int(duration_minutes) * 60,
            metadata={"created_by": interaction.user.id, "effects": effects},
        )
        effect_bits = []
        if float(shiny_multiplier) != 1.0:
            effect_bits.append(f"Shiny ×{float(shiny_multiplier):g}")
        if float(rare_multiplier) != 1.0:
            effect_bits.append(f"Rare ×{float(rare_multiplier):g}")
        if float(research_multiplier) != 1.0:
            effect_bits.append(f"Research ×{float(research_multiplier):g}")
        if float(materials_multiplier) != 1.0:
            effect_bits.append(f"Materials ×{float(materials_multiplier):g}")
        suffix = f" Effects: {' · '.join(effect_bits)}." if effect_bits else ""
        await interaction.response.send_message(
            f"🌎 **{event['title']}** is now active for {duration_minutes} minutes.{suffix}"
        )



async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(WorldCommands(bot))
    log.info("Cog loaded: WorldCommands")
