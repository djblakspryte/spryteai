from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from config import BRAND_NAME
from services import db

log = logging.getLogger(__name__)

POKENAV_SECTION = "pokenav"


async def _community_context(guild: discord.Guild, user: discord.abc.User) -> tuple[int, int, dict[str, Any]]:
    community_id, player_id = await db.resolve_discord_player(guild, user)
    config = await db.get_community_config_by_id(int(community_id))
    return int(community_id), int(player_id), config


def _pokenav_config(config: dict[str, Any]) -> dict[str, Any]:
    value = config.get(POKENAV_SECTION, {})
    return value if isinstance(value, dict) else {}


def _channel_from_id(guild: discord.Guild, channel_id: int | str | None) -> discord.abc.GuildChannel | None:
    try:
        resolved = int(channel_id or 0)
    except (TypeError, ValueError):
        resolved = 0
    return guild.get_channel(resolved) if resolved else None


def _pretty(text: object) -> str:
    return str(text or "Unknown").replace("-", " ").replace("_", " ").title()


class OwnedView(discord.ui.View):
    def __init__(self, owner_id: int, *, timeout: float | None = 300):
        super().__init__(timeout=timeout)
        self.owner_id = int(owner_id)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "This PokéNav session belongs to another trainer. Open PokéNav yourself to use it.",
                ephemeral=True,
            )
            return False
        return True


async def build_hub_embed(guild: discord.Guild, user: discord.abc.User, *, include_trainer: bool = False) -> discord.Embed:
    community_id, player_id, cfg = await _community_context(guild, user)
    world = await db.get_world_state(community_id)
    outbreak = await db.get_active_outbreak(community_id)
    facilities = await db.get_facilities(community_id)
    resources = await db.get_player_world_resources(community_id, player_id)
    wallet = await db.get_player_wallet(community_id, player_id)
    credits = int(wallet["credits"] or 0)

    async with db.tenant_connection(community_id) as conn:
        selected = await conn.fetchrow(
            '''SELECT "uid","name","lvl","battle_hp","hp","shiny"
               FROM pokecord_poke_data_scoped
               WHERE "ownerid"=$1 AND "selected"=TRUE
               LIMIT 1''',
            player_id,
        )

    facility_map = {str(row["facility_key"]): int(row["level"]) for row in facilities}
    mart_level = facility_map.get("poke-mart", 1)
    research_level = int(world["research_level"])

    embed = discord.Embed(
        title="🛰️ SpryteAI PokéNav",
        description=(
            "Your central trainer terminal. World systems, shopping, battles, Gym challenges, "
            "and trainer progression all start here."
        ),
        color=discord.Color.blurple(),
    )
    embed.add_field(
        name="🌍 Current World",
        value=(
            f"**{_pretty(world['region'])} · {_pretty(world['location'])}**\n"
            f"{_pretty(world['weather'])} · {_pretty(world['day_phase'])} · {_pretty(world['season'])}"
        ),
        inline=False,
    )
    if outbreak is not None:
        embed.add_field(
            name="🌿 Active Outbreak",
            value=(
                f"**{_pretty(outbreak['species_name'])}** · "
                f"{float(outbreak['encounter_chance']) * 100:.0f}% encounter rate · "
                f"Shiny ×{float(outbreak['shiny_multiplier']):g}\n"
                f"Ends {discord.utils.format_dt(outbreak['ends_at'], style='R')}"
            ),
            inline=False,
        )
    trainer_bits = [
        f"💳 **{credits:,} Credits**",
        f"🧱 **{int(resources['materials'] or 0):,} World Materials**",
        f"🔬 Research Lv. **{research_level}**",
        f"🛒 Mart Lv. **{mart_level}**",
    ]
    if selected is not None:
        hp = int(selected["battle_hp"] if selected["battle_hp"] is not None else selected["hp"])
        shiny = " ✨" if selected["shiny"] else ""
        trainer_bits.append(
            f"🐾 **{_pretty(selected['name'])}{shiny}** · Lv.{int(selected['lvl'])} · "
            f"HP {hp}/{int(selected['hp'])}"
        )
    if include_trainer:
        embed.add_field(name="👤 Trainer Snapshot", value="\n".join(trainer_bits), inline=False)
    embed.add_field(
        name="Sections",
        value=(
            "🌍 **World** — Events, outbreaks, facilities and research\n"
            "🛒 **Poké Mart** — Browse and purchase items\n"
            "⚔️ **Battle Center** — Challenge another trainer\n"
            "🏆 **Pokémon League** — Gym Leaders, rosters and badges\n"
            "🎒 **Trainer** — Pokémon, bag, Pokédex, mastery and memories"
        ),
        inline=False,
    )
    embed.set_footer(text=f"Community {community_id} · {BRAND_NAME}")
    return embed


async def build_world_embed(guild: discord.Guild, user: discord.abc.User) -> discord.Embed:
    community_id, player_id, _ = await _community_context(guild, user)
    world = await db.get_world_state(community_id)
    outbreak = await db.get_active_outbreak(community_id)
    events = await db.get_world_events(community_id, limit=4, active_only=True)
    facilities = await db.get_facilities(community_id)
    resources = await db.get_player_world_resources(community_id, player_id)

    embed = discord.Embed(
        title="🌍 PokéNav · World",
        description=f"**{_pretty(world['region'])} · {_pretty(world['location'])}**",
        color=discord.Color.green(),
    )
    embed.add_field(
        name="Conditions",
        value=(
            f"🌤️ {_pretty(world['weather'])}\n"
            f"🕒 {_pretty(world['day_phase'])}\n"
            f"🍂 {_pretty(world['season'])}"
        ),
        inline=True,
    )
    embed.add_field(
        name="Research",
        value=(
            f"🔬 Lv. **{int(world['research_level'])}**\n"
            f"XP **{int(world['research_xp']):,}**\n"
            f"🧱 You: **{int(resources['materials'] or 0):,}** materials"
        ),
        inline=True,
    )
    if outbreak is not None:
        embed.add_field(
            name="🌿 Mass Outbreak",
            value=(
                f"**{_pretty(outbreak['species_name'])}**\n"
                f"Encounter {float(outbreak['encounter_chance']) * 100:.0f}% · "
                f"Shiny ×{float(outbreak['shiny_multiplier']):g}\n"
                f"Caught: **{int(outbreak['catch_count']):,}** · "
                f"{discord.utils.format_dt(outbreak['ends_at'], style='R')}"
            ),
            inline=False,
        )
    if facilities:
        embed.add_field(
            name="🏗️ Facilities",
            value=" · ".join(
                f"{_pretty(row['facility_key'])} Lv.{int(row['level'])}" for row in facilities
            )[:1024],
            inline=False,
        )
    if events:
        embed.add_field(
            name="✨ Active Events",
            value="\n".join(f"• **{row['title']}**" for row in events),
            inline=False,
        )
    return embed


async def build_trainer_embed(guild: discord.Guild, user: discord.abc.User) -> discord.Embed:
    community_id, player_id, _ = await _community_context(guild, user)
    wallet = await db.get_player_wallet(community_id, player_id)
    resources = await db.get_player_world_resources(community_id, player_id)
    dex = await db.get_pokedex_entries(guild.id, player_id)
    inventory = await db.get_inventory(guild.id, player_id)
    badges = await db.fetch(
        'SELECT COUNT(*) AS total FROM pokecord_gym_badges WHERE community_id=$1 AND player_id=$2',
        community_id,
        player_id,
    )
    async with db.tenant_connection(community_id) as conn:
        total = int(await conn.fetchval(
            'SELECT COUNT(*) FROM pokecord_poke_data_scoped WHERE "ownerid"=$1', player_id
        ) or 0)
        selected = await conn.fetchrow(
            '''SELECT "uid","name","lvl","ivpercentage","battle_hp","hp","shiny"
               FROM pokecord_poke_data_scoped
               WHERE "ownerid"=$1 AND "selected"=TRUE LIMIT 1''',
            player_id,
        )
    badge_count = int(badges[0]["total"] or 0) if badges else 0
    embed = discord.Embed(title="🎒 PokéNav · Trainer", color=discord.Color.gold())
    embed.add_field(
        name=user.display_name,
        value=(
            f"🐾 Pokémon: **{total:,}**\n"
            f"📘 Pokédex: **{len(dex):,}**\n"
            f"🎒 Bag stacks: **{len(inventory):,}**\n"
            f"📛 Gym victories: **{badge_count:,}**"
        ),
        inline=True,
    )
    embed.add_field(
        name="Wallet",
        value=(
            f"💳 **{int(wallet['credits'] or 0):,} Credits**\n"
            f"🧱 **{int(resources['materials'] or 0):,} World Materials**"
        ),
        inline=True,
    )
    if selected is not None:
        hp = int(selected["battle_hp"] if selected["battle_hp"] is not None else selected["hp"])
        embed.add_field(
            name="Selected Pokémon",
            value=(
                f"{'✨ ' if selected['shiny'] else ''}**{_pretty(selected['name'])}** · UID `{selected['uid']}`\n"
                f"Lv. **{selected['lvl']}** · IV **{float(selected['ivpercentage'] or 0):.1f}%** · "
                f"HP **{hp}/{selected['hp']}**"
            ),
            inline=False,
        )
    return embed


async def healthy_pokemon(guild: discord.Guild, user: discord.abc.User) -> tuple[int, int, list[discord.SelectOption]]:
    community_id, player_id, _ = await _community_context(guild, user)
    async with db.tenant_connection(community_id) as conn:
        rows = await conn.fetch(
            '''SELECT "uid","name","lvl","battle_hp","hp","shiny","selected"
               FROM pokecord_poke_data_scoped
               WHERE "ownerid"=$1 AND COALESCE("battle_hp","hp") > 0
               ORDER BY "selected" DESC,"starred" DESC,"uid" DESC LIMIT 25''',
            player_id,
        )
    options = []
    for row in rows:
        hp = int(row["battle_hp"] if row["battle_hp"] is not None else row["hp"])
        label = f"#{row['uid']} {_pretty(row['name'])}{' ✨' if row['shiny'] else ''}"[:100]
        options.append(
            discord.SelectOption(
                label=label,
                value=str(int(row["uid"])),
                description=f"Lv.{int(row['lvl'])} · HP {hp}/{int(row['hp'])}"[:100],
                default=bool(row["selected"]),
            )
        )
    return community_id, player_id, options


class PokeNavHubView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="World", emoji="🌍", style=discord.ButtonStyle.success, custom_id="spryteai:pokenav:world", row=0)
    async def world(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None:
            return await interaction.response.send_message("PokéNav only works inside a server.", ephemeral=True)
        await interaction.response.send_message(
            embed=await build_world_embed(interaction.guild, interaction.user),
            view=WorldNavView(interaction.user.id),
            ephemeral=True,
        )

    @discord.ui.button(label="Poké Mart", emoji="🛒", style=discord.ButtonStyle.primary, custom_id="spryteai:pokenav:mart", row=0)
    async def mart(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None:
            return await interaction.response.send_message("PokéNav only works inside a server.", ephemeral=True)
        await open_mart(interaction)

    @discord.ui.button(label="Battle Center", emoji="⚔️", style=discord.ButtonStyle.danger, custom_id="spryteai:pokenav:battle", row=0)
    async def battle(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(
            embed=discord.Embed(
                title="⚔️ PokéNav · Battle Center",
                description="Challenge another trainer. PokéNav handles the setup; the fight is posted to the configured Battle Log channel.",
                color=discord.Color.red(),
            ),
            view=BattleCenterView(interaction.user.id),
            ephemeral=True,
        )

    @discord.ui.button(label="Pokémon League", emoji="🏆", style=discord.ButtonStyle.secondary, custom_id="spryteai:pokenav:league", row=1)
    async def league(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None:
            return await interaction.response.send_message("PokéNav only works inside a server.", ephemeral=True)
        poke = interaction.client.get_cog("PokeCord")
        if poke is None:
            return await interaction.response.send_message("Pokémon League backend is not loaded.", ephemeral=True)
        regions = []
        meta = getattr(poke, "GYM_REGION_META", None)
        leaders = getattr(__import__(poke.__module__, fromlist=["GYM_REGION_META"]), "GYM_REGION_META", {})
        for key, value in leaders.items():
            regions.append(discord.SelectOption(label=str(value.get("name") or _pretty(key))[:100], value=str(key)))
        if not regions:
            return await interaction.response.send_message("No Gym regions are available right now.", ephemeral=True)
        await interaction.response.send_message(
            embed=discord.Embed(
                title="🏆 PokéNav · Pokémon League",
                description="Choose a region, then a Gym Leader and starting Pokémon. Your full roster builder opens before the challenge begins.",
                color=discord.Color.gold(),
            ),
            view=GymRegionView(interaction.user.id, regions[:25]),
            ephemeral=True,
        )

    @discord.ui.button(label="Trainer", emoji="🎒", style=discord.ButtonStyle.primary, custom_id="spryteai:pokenav:trainer", row=1)
    async def trainer(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None:
            return await interaction.response.send_message("PokéNav only works inside a server.", ephemeral=True)
        await interaction.response.send_message(
            embed=await build_trainer_embed(interaction.guild, interaction.user),
            view=TrainerNavView(interaction.user.id),
            ephemeral=True,
        )

    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, custom_id="spryteai:pokenav:refresh", row=1)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.guild is None:
            return await interaction.response.send_message("PokéNav only works inside a server.", ephemeral=True)
        await interaction.response.edit_message(embed=await build_hub_embed(interaction.guild, interaction.user), view=self)


class FacilitySelect(discord.ui.Select):
    def __init__(self, nav: "FacilityContributionView", facilities):
        self.nav = nav
        options = [
            discord.SelectOption(
                label=f"{_pretty(row['facility_key'])} · Lv.{int(row['level'])}"[:100],
                value=str(row['facility_key']),
                description=(
                    "MAX LEVEL" if int(row['level']) >= 10
                    else f"{int(row['facility_xp']):,}/{db.facility_upgrade_cost(int(row['level'])):,} materials"
                )[:100],
            )
            for row in facilities
        ]
        super().__init__(placeholder="Choose a facility…", options=options[:25])

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(FacilityContributionModal(self.nav.owner_id, self.values[0]))


class FacilityContributionModal(discord.ui.Modal, title="Contribute World Materials"):
    amount = discord.ui.TextInput(label="Materials to contribute", placeholder="100", min_length=1, max_length=9)

    def __init__(self, owner_id: int, facility_key: str):
        super().__init__()
        self.owner_id = int(owner_id)
        self.facility_key = str(facility_key)

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("This PokéNav session belongs to another trainer.", ephemeral=True)
        try:
            amount = max(1, int(str(self.amount.value).replace(",", "")))
        except ValueError:
            return await interaction.response.send_message("Enter a valid material amount.", ephemeral=True)
        community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
        try:
            result = await db.contribute_to_facility(community_id, player_id, self.facility_key, amount)
        except ValueError as exc:
            return await interaction.response.send_message(str(exc), ephemeral=True)
        facility = result.get("facility") or {}
        spent = int(result.get("contributed") or 0)
        levels = int(result.get("levels_gained") or 0)
        await interaction.response.send_message(
            f"🏗️ Contributed **{spent:,} materials** to **{_pretty(self.facility_key)}**. "
            f"Current level: **{int(facility['level'])}**"
            + (f" · ⬆️ **+{levels} level{'s' if levels != 1 else ''}**" if levels else ""),
            ephemeral=True,
        )


class FacilityContributionView(OwnedView):
    def __init__(self, owner_id: int, facilities):
        super().__init__(owner_id)
        self.add_item(FacilitySelect(self, facilities))

    @discord.ui.button(label="Back", emoji="⬅️", style=discord.ButtonStyle.secondary, row=1)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_world_embed(interaction.guild, interaction.user), view=WorldNavView(self.owner_id))


class WorldNavView(OwnedView):
    @discord.ui.button(label="Facilities", emoji="🏗️", style=discord.ButtonStyle.primary)
    async def facilities(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
        rows = await db.get_facilities(community_id)
        resources = await db.get_player_world_resources(community_id, player_id)
        embed = discord.Embed(title="🏗️ Community Facilities", color=discord.Color.blurple())
        embed.description = f"You have **{int(resources['materials'] or 0):,} World Materials**."
        for row in rows:
            key = str(row["facility_key"])
            level = int(row["level"])
            cost = db.facility_upgrade_cost(level) if level < 10 else 0
            progress = "MAX LEVEL" if level >= 10 else f"{int(row['facility_xp']):,}/{cost:,} materials"
            embed.add_field(name=f"{_pretty(key)} · Lv.{level}", value=progress, inline=False)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Outbreak", emoji="🌿", style=discord.ButtonStyle.success)
    async def outbreak(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, _, _ = await _community_context(interaction.guild, interaction.user)
        row = await db.get_active_outbreak(community_id)
        embed = discord.Embed(title="🌿 Mass Outbreak", color=discord.Color.green())
        if row is None:
            embed.description = "There is no active mass outbreak right now."
        else:
            embed.description = (
                f"**{_pretty(row['species_name'])}** is surging through the world.\n"
                f"Encounter chance: **{float(row['encounter_chance']) * 100:.0f}%**\n"
                f"Shiny multiplier: **×{float(row['shiny_multiplier']):g}**\n"
                f"Outbreak catches: **{int(row['catch_count']):,}**\n"
                f"Ends {discord.utils.format_dt(row['ends_at'], style='R')}"
            )
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Events", emoji="✨", style=discord.ButtonStyle.secondary)
    async def events(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, _, _ = await _community_context(interaction.guild, interaction.user)
        rows = await db.get_world_events(community_id, limit=8, active_only=True)
        embed = discord.Embed(title="✨ Active World Events", color=discord.Color.purple())
        embed.description = "\n".join(
            f"• **{row['title']}** — {str(row['description'] or 'Active')[:180]}" for row in rows
        ) if rows else "No timed world events are active."
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Research", emoji="🔬", style=discord.ButtonStyle.primary)
    async def research(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, _, _ = await _community_context(interaction.guild, interaction.user)
        world = await db.get_world_state(community_id)
        level = int(world["research_level"])
        xp = int(world["research_xp"])
        floor = max(0, (level - 1) * 250)
        needed = 250
        progress = max(0, xp - floor)
        embed = discord.Embed(title="🔬 Research Lab", color=discord.Color.teal())
        embed.description = (
            f"Research Level **{level}**\n"
            f"Progress **{progress:,}/{needed:,} XP**\n"
            f"World catches **{int(world['catch_count']):,}** · Battles **{int(world['battle_count']):,}** · Raids **{int(world['raid_count']):,}**"
        )
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Contribute", emoji="🧱", style=discord.ButtonStyle.success)
    async def contribute(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, _, _ = await _community_context(interaction.guild, interaction.user)
        rows = await db.get_facilities(community_id)
        await interaction.response.edit_message(
            embed=discord.Embed(
                title="🧱 Contribute to a Facility",
                description="Choose a community facility, then enter how many World Materials you want to contribute.",
                color=discord.Color.green(),
            ),
            view=FacilityContributionView(self.owner_id, rows),
        )

    @discord.ui.button(label="PokéNav", emoji="⬅️", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_hub_embed(interaction.guild, interaction.user, include_trainer=True), view=SessionHubView(interaction.user.id))


class SessionHubView(OwnedView):
    @discord.ui.button(label="World", emoji="🌍", style=discord.ButtonStyle.success, row=0)
    async def world(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_world_embed(interaction.guild, interaction.user), view=WorldNavView(self.owner_id))

    @discord.ui.button(label="Poké Mart", emoji="🛒", style=discord.ButtonStyle.primary, row=0)
    async def mart(self, interaction: discord.Interaction, button: discord.ui.Button):
        await open_mart(interaction, edit=True)

    @discord.ui.button(label="Battle Center", emoji="⚔️", style=discord.ButtonStyle.danger, row=0)
    async def battle(self, interaction: discord.Interaction, button: discord.ui.Button):
        embed = discord.Embed(title="⚔️ PokéNav · Battle Center", description="Choose **Challenge Trainer** to start a PvP challenge.", color=discord.Color.red())
        await interaction.response.edit_message(embed=embed, view=BattleCenterView(self.owner_id))

    @discord.ui.button(label="Pokémon League", emoji="🏆", style=discord.ButtonStyle.secondary, row=1)
    async def league(self, interaction: discord.Interaction, button: discord.ui.Button):
        poke = interaction.client.get_cog("PokeCord")
        if poke is None:
            return await interaction.response.send_message("Pokémon League backend is not loaded.", ephemeral=True)
        module = __import__(poke.__module__, fromlist=["GYM_REGION_META"])
        meta = getattr(module, "GYM_REGION_META", {})
        options = [discord.SelectOption(label=str(v.get("name") or _pretty(k))[:100], value=str(k)) for k, v in meta.items()][:25]
        embed = discord.Embed(title="🏆 PokéNav · Pokémon League", description="Choose a region to begin.", color=discord.Color.gold())
        await interaction.response.edit_message(embed=embed, view=GymRegionView(self.owner_id, options))

    @discord.ui.button(label="Trainer", emoji="🎒", style=discord.ButtonStyle.primary, row=1)
    async def trainer(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_trainer_embed(interaction.guild, interaction.user), view=TrainerNavView(self.owner_id))

    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, row=1)
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_hub_embed(interaction.guild, interaction.user, include_trainer=True), view=self)


class MartItemSelect(discord.ui.Select):
    def __init__(self, nav: "MartNavView"):
        self.nav = nav
        start = nav.page * 25
        rows = nav.catalog[start:start + 25]
        options = []
        for name, cost in rows:
            price = max(1, int(round(int(cost) * (1.0 - nav.discount))))
            options.append(discord.SelectOption(label=_pretty(name)[:100], value=str(name), description=f"{price:,} Credits"[:100]))
        super().__init__(placeholder="Choose an item to purchase…", options=options or [discord.SelectOption(label="No items", value="__none__")])

    async def callback(self, interaction: discord.Interaction):
        item = self.values[0]
        if item == "__none__":
            return await interaction.response.send_message("No items are available.", ephemeral=True)
        await interaction.response.send_modal(MartQuantityModal(self.nav.owner_id, item))


class MartQuantityModal(discord.ui.Modal, title="Poké Mart Purchase"):
    quantity = discord.ui.TextInput(label="Quantity", default="1", min_length=1, max_length=2, placeholder="1-99")

    def __init__(self, owner_id: int, item_name: str):
        super().__init__()
        self.owner_id = int(owner_id)
        self.item_name = str(item_name)

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            return await interaction.response.send_message("This PokéNav session belongs to another trainer.", ephemeral=True)
        try:
            quantity = max(1, min(99, int(str(self.quantity.value))))
        except ValueError:
            return await interaction.response.send_message("Quantity must be a number from 1 to 99.", ephemeral=True)
        backend = interaction.client.get_cog("PokeCord")
        if backend is None:
            return await interaction.response.send_message("Poké Mart backend is unavailable.", ephemeral=True)
        await interaction.response.defer(thinking=True, ephemeral=True)
        result = await backend.purchase_from_mart(interaction.guild, interaction.user, self.item_name, quantity=quantity)
        item = _pretty(result.get("item_name") or self.item_name)
        if not result.get("ok"):
            if result.get("reason") == "insufficient_credits":
                return await interaction.followup.send(
                    f"You need **{int(result['total_cost']):,} Credits** for **{int(result['quantity'])}× {item}**, but have **{int(result['balance']):,}**.",
                    ephemeral=True,
                )
            return await interaction.followup.send(f"The Poké Mart could not sell **{item}** right now.", ephemeral=True)
        embed = discord.Embed(title="🛒 Purchase Complete", color=discord.Color.green())
        embed.description = f"Purchased **{int(result['quantity'])}× {item}**."
        embed.add_field(name="Total", value=f"{int(result['total_cost']):,} Credits", inline=True)
        embed.add_field(name="Balance", value=f"{int(result['balance']):,} Credits", inline=True)
        if float(result.get("discount") or 0) > 0:
            embed.add_field(name="Community Discount", value=f"{float(result['discount']) * 100:.1f}%", inline=True)
        await interaction.followup.send(embed=embed, ephemeral=True)


class MartNavView(OwnedView):
    def __init__(self, owner_id: int, catalog: list[list], *, discount: float, mart_level: int, page: int = 0):
        super().__init__(owner_id)
        self.catalog = [(str(row[0]), int(row[1])) for row in catalog]
        self.discount = float(discount)
        self.mart_level = int(mart_level)
        self.page = max(0, int(page))
        self.max_page = max(0, (len(self.catalog) - 1) // 25)
        self.page = min(self.page, self.max_page)
        self.add_item(MartItemSelect(self))
        self.previous.disabled = self.page <= 0
        self.next.disabled = self.page >= self.max_page

    def embed(self, balance: int) -> discord.Embed:
        embed = discord.Embed(title=f"🛒 PokéNav · Poké Mart · Lv.{self.mart_level}", color=discord.Color.blue())
        embed.description = (
            f"💳 **{balance:,} Credits** · 🏷️ **{self.discount * 100:.1f}% discount**\n"
            f"Catalog page **{self.page + 1}/{self.max_page + 1}** — select an item below to purchase."
        )
        return embed

    @discord.ui.button(label="Previous", emoji="◀️", style=discord.ButtonStyle.secondary, row=2)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        await refresh_mart_view(interaction, self)

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.secondary, row=2)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = min(self.max_page, self.page + 1)
        await refresh_mart_view(interaction, self)

    @discord.ui.button(label="PokéNav", emoji="⬅️", style=discord.ButtonStyle.secondary, row=2)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_hub_embed(interaction.guild, interaction.user, include_trainer=True), view=SessionHubView(self.owner_id))


async def open_mart(interaction: discord.Interaction, *, edit: bool = False) -> None:
    backend = interaction.client.get_cog("PokeCord")
    if backend is None:
        if edit:
            return await interaction.response.edit_message(content="Poké Mart backend is unavailable.", embed=None, view=None)
        return await interaction.response.send_message("Poké Mart backend is unavailable.", ephemeral=True)
    community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
    catalog = await backend.mart_catalog()
    mart_level, discount = await backend.mart_discount(community_id)
    wallet = await db.get_player_wallet(community_id, player_id)
    view = MartNavView(interaction.user.id, catalog, discount=discount, mart_level=mart_level)
    if edit:
        await interaction.response.edit_message(embed=view.embed(int(wallet["credits"] or 0)), view=view)
    else:
        await interaction.response.send_message(embed=view.embed(int(wallet["credits"] or 0)), view=view, ephemeral=True)


async def refresh_mart_view(interaction: discord.Interaction, old: MartNavView) -> None:
    community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
    wallet = await db.get_player_wallet(community_id, player_id)
    new = MartNavView(old.owner_id, old.catalog, discount=old.discount, mart_level=old.mart_level, page=old.page)
    await interaction.response.edit_message(embed=new.embed(int(wallet["credits"] or 0)), view=new)


class PokeInfoSelect(discord.ui.Select):
    def __init__(self, nav: "PokeInfoView"):
        self.nav = nav
        start = nav.page * nav.PAGE_SIZE
        page_rows = nav.rows[start:start + nav.PAGE_SIZE]
        options: list[discord.SelectOption] = []
        for row in page_rows:
            current_hp = int(row["battle_hp"] if row["battle_hp"] is not None else row["hp"] or 0)
            max_hp = int(row["hp"] or 0)
            flags = []
            if row.get("selected"):
                flags.append("Selected")
            if row.get("starred"):
                flags.append("Favorite")
            if row.get("shiny"):
                flags.append("Shiny")
            prefix = " · ".join(flags)
            detail = f"Lv.{int(row['lvl'] or 1)} · {float(row['ivpercentage'] or 0):.1f}% IV · HP {current_hp}/{max_hp}"
            if prefix:
                detail = f"{prefix} · {detail}"
            options.append(
                discord.SelectOption(
                    label=f"#{int(row['uid'])} {_pretty(row['name'])}"[:100],
                    value=str(int(row["uid"])),
                    description=detail[:100],
                    emoji="✨" if row.get("shiny") else "🐾",
                    default=False,
                )
            )
        super().__init__(
            placeholder="Choose a Pokémon to inspect…",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.guild is None:
            return await interaction.response.send_message("PokéNav only works inside a server.", ephemeral=True)

        uid = int(self.values[0])
        community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
        async with db.tenant_connection(community_id) as conn:
            row = await conn.fetchrow(
                'SELECT * FROM pokecord_poke_data_scoped WHERE "ownerid"=$1 AND "uid"=$2 LIMIT 1',
                player_id,
                uid,
            )
        if row is None:
            return await interaction.response.send_message("That Pokémon is no longer in your collection.", ephemeral=True)

        backend = interaction.client.get_cog("PokeCord")
        if backend is None:
            return await interaction.response.send_message("Pokémon info backend is unavailable.", ephemeral=True)

        await interaction.response.defer()
        try:
            embed, file = await backend.embed_info(interaction.user, row["name"], row)
        except Exception:
            log.exception("Unable to build PokéNav Pokémon info for user %s UID %s", interaction.user.id, uid)
            return await interaction.edit_original_response(
                content="I couldn't build that Pokémon's info card.",
                embed=None,
                view=self.nav,
                attachments=[],
            )

        embed.title = f"🔎 Poké Info · {_pretty(row['name'])}"
        embed.set_footer(
            text=f"UID {uid} · Page {self.nav.page + 1}/{self.nav.page_count} · {BRAND_NAME}"
        )
        await interaction.edit_original_response(
            content=None,
            embed=embed,
            view=self.nav,
            attachments=[file] if file is not None else [],
        )


class PokeInfoView(OwnedView):
    PAGE_SIZE = 25

    def __init__(self, owner_id: int, rows: list[dict[str, Any]], *, page: int = 0):
        super().__init__(owner_id)
        self.rows = rows
        self.page_count = max(1, (len(rows) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        self.page = max(0, min(int(page), self.page_count - 1))
        if rows:
            self.add_item(PokeInfoSelect(self))
        self.previous.disabled = self.page <= 0
        self.next.disabled = self.page >= self.page_count - 1

    def page_embed(self) -> discord.Embed:
        start = self.page * self.PAGE_SIZE
        page_rows = self.rows[start:start + self.PAGE_SIZE]
        embed = discord.Embed(
            title="🔎 PokéNav · Poké Info",
            description="Choose a Pokémon below to open its full trainer card.",
            color=discord.Color.blurple(),
        )
        if page_rows:
            embed.add_field(
                name=f"Collection · Page {self.page + 1}/{self.page_count}",
                value="\n".join(
                    f"{'🔴' if row.get('selected') else '⭐' if row.get('starred') else '•'} "
                    f"`#{int(row['uid'])}` **{_pretty(row['name'])}{' ✨' if row.get('shiny') else ''}** "
                    f"· Lv.{int(row['lvl'] or 1)} · {float(row['ivpercentage'] or 0):.1f}% IV"
                    for row in page_rows
                )[:1024],
                inline=False,
            )
        else:
            embed.description = "You don't have any Pokémon yet."
        embed.set_footer(text=f"{len(self.rows):,} Pokémon in collection · {BRAND_NAME}")
        return embed

    @discord.ui.button(label="Previous", emoji="⬅️", style=discord.ButtonStyle.secondary, row=1)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = PokeInfoView(self.owner_id, self.rows, page=self.page - 1)
        await interaction.response.edit_message(embed=view.page_embed(), view=view, attachments=[])

    @discord.ui.button(label="Next", emoji="➡️", style=discord.ButtonStyle.secondary, row=1)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = PokeInfoView(self.owner_id, self.rows, page=self.page + 1)
        await interaction.response.edit_message(embed=view.page_embed(), view=view, attachments=[])

    @discord.ui.button(label="Trainer", emoji="🎒", style=discord.ButtonStyle.primary, row=1)
    async def trainer(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            embed=await build_trainer_embed(interaction.guild, interaction.user),
            view=TrainerNavView(self.owner_id),
            attachments=[],
        )

    @discord.ui.button(label="PokéNav", emoji="🏠", style=discord.ButtonStyle.secondary, row=1)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            embed=await build_hub_embed(interaction.guild, interaction.user, include_trainer=True),
            view=SessionHubView(self.owner_id),
            attachments=[],
        )


class TrainerNavView(OwnedView):
    @discord.ui.button(label="Pokémon", emoji="🐾", style=discord.ButtonStyle.primary)
    async def pokemon(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
        async with db.tenant_connection(community_id) as conn:
            rows = await conn.fetch(
                '''SELECT "uid","name","lvl","ivpercentage","battle_hp","hp","shiny","selected"
                   FROM pokecord_poke_data_scoped WHERE "ownerid"=$1
                   ORDER BY "selected" DESC,"uid" DESC LIMIT 15''',
                player_id,
            )
        embed = discord.Embed(title="🐾 Your Pokémon", color=discord.Color.gold())
        embed.description = "\n".join(
            f"{'🔴' if row['selected'] else '•'} `#{row['uid']}` **{_pretty(row['name'])}{' ✨' if row['shiny'] else ''}** · Lv.{row['lvl']} · {float(row['ivpercentage'] or 0):.1f}% IV · HP {int(row['battle_hp'] if row['battle_hp'] is not None else row['hp'])}/{row['hp']}"
            for row in rows
        ) or "No Pokémon yet."
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Poké Info", emoji="🔎", style=discord.ButtonStyle.primary)
    async def poke_info(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
        async with db.tenant_connection(community_id) as conn:
            rows = await conn.fetch(
                '''SELECT "uid","name","lvl","ivpercentage","battle_hp","hp","shiny","selected","starred"
                   FROM pokecord_poke_data_scoped
                   WHERE "ownerid"=$1
                   ORDER BY "selected" DESC,"starred" DESC,"uid" DESC''',
                player_id,
            )
        collection = [dict(row) for row in rows]
        view = PokeInfoView(self.owner_id, collection)
        await interaction.response.edit_message(embed=view.page_embed(), view=view, attachments=[])

    @discord.ui.button(label="Bag", emoji="🎒", style=discord.ButtonStyle.primary)
    async def bag(self, interaction: discord.Interaction, button: discord.ui.Button):
        _, player_id, _ = await _community_context(interaction.guild, interaction.user)
        rows = await db.get_inventory(interaction.guild.id, player_id)
        embed = discord.Embed(title="🎒 Bag", color=discord.Color.orange())
        embed.description = "\n".join(f"• **{_pretty(row['item_name'])}** ×{int(row['quantity'])}" for row in rows[:30]) or "Your bag is empty."
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Pokédex", emoji="📘", style=discord.ButtonStyle.secondary)
    async def dex(self, interaction: discord.Interaction, button: discord.ui.Button):
        _, player_id, _ = await _community_context(interaction.guild, interaction.user)
        rows = await db.get_pokedex_entries(interaction.guild.id, player_id)
        embed = discord.Embed(title="📘 Pokédex", color=discord.Color.green())
        embed.description = f"Caught **{len(rows):,}** species.\nRecent: " + (", ".join(_pretty(row['name']) for row in rows[-12:]) if rows else "None yet")
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Mastery", emoji="⭐", style=discord.ButtonStyle.secondary)
    async def mastery(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
        rows = await db.fetch(
            '''SELECT dex_id,species_name,mastery_level,mastery_xp
               FROM pokecord_species_mastery WHERE community_id=$1 AND player_id=$2
               ORDER BY mastery_level DESC,mastery_xp DESC LIMIT 15''',
            community_id,
            player_id,
        )
        embed = discord.Embed(title="⭐ Species Mastery", color=discord.Color.gold())
        embed.description = "\n".join(
            f"• **{_pretty(row['species_name'])}** · Lv.{int(row['mastery_level'])} · {int(row['mastery_xp']):,} XP"
            for row in rows
        ) or "No species mastery yet."
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Memories", emoji="🧠", style=discord.ButtonStyle.secondary)
    async def memories(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
        rows = await db.fetch(
            '''SELECT m.summary,m.created_at,p.name,p.uid
               FROM pokecord_pokemon_memories m
               JOIN pokecord_poke_data p ON p.community_id=m.community_id AND p."ownerid"=m.ownerid AND p."uid"=m.uid
               WHERE m.community_id=$1 AND m.ownerid=$2
               ORDER BY m.created_at DESC LIMIT 10''',
            community_id,
            player_id,
        )
        embed = discord.Embed(title="🧠 Pokémon Memories", color=discord.Color.purple())
        embed.description = "\n".join(
            f"• **{_pretty(row['name'])} #{row['uid']}** — {str(row['summary'])[:170]}"
            for row in rows
        ) or "No Pokémon memories recorded yet."
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="PokéNav", emoji="⬅️", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_hub_embed(interaction.guild, interaction.user, include_trainer=True), view=SessionHubView(self.owner_id))


class BattleCenterView(OwnedView):
    @discord.ui.button(label="Challenge Trainer", emoji="⚔️", style=discord.ButtonStyle.danger)
    async def challenge(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            embed=discord.Embed(title="⚔️ Choose an Opponent", description="Select the trainer you want to challenge.", color=discord.Color.red()),
            view=BattleOpponentView(self.owner_id),
        )

    @discord.ui.button(label="PokéNav", emoji="⬅️", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_hub_embed(interaction.guild, interaction.user, include_trainer=True), view=SessionHubView(self.owner_id))


class BattleOpponentSelect(discord.ui.UserSelect):
    def __init__(self, nav: "BattleOpponentView"):
        self.nav = nav
        super().__init__(placeholder="Choose a trainer…", min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        opponent = self.values[0]
        if opponent.bot:
            return await interaction.response.send_message("Bots cannot be challenged.", ephemeral=True)
        if opponent.id == interaction.user.id:
            return await interaction.response.send_message("You can't battle yourself.", ephemeral=True)
        _, _, yours = await healthy_pokemon(interaction.guild, interaction.user)
        _, _, theirs = await healthy_pokemon(interaction.guild, opponent)
        if not yours:
            return await interaction.response.send_message("You have no healthy Pokémon available.", ephemeral=True)
        if not theirs:
            return await interaction.response.send_message(f"{opponent.display_name} has no healthy Pokémon available.", ephemeral=True)
        await interaction.response.edit_message(
            embed=discord.Embed(
                title="⚔️ Build the Battle Challenge",
                description=f"Opponent: {opponent.mention}\nChoose one Pokémon for each side, then send the challenge.",
                color=discord.Color.red(),
            ),
            view=BattlePokemonView(self.nav.owner_id, opponent, yours, theirs),
        )


class BattleOpponentView(OwnedView):
    def __init__(self, owner_id: int):
        super().__init__(owner_id)
        self.add_item(BattleOpponentSelect(self))

    @discord.ui.button(label="Back", emoji="⬅️", style=discord.ButtonStyle.secondary, row=1)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            embed=discord.Embed(title="⚔️ PokéNav · Battle Center", description="Choose **Challenge Trainer** to start a PvP challenge.", color=discord.Color.red()),
            view=BattleCenterView(self.owner_id),
        )


class PokemonUidSelect(discord.ui.Select):
    def __init__(self, nav: "BattlePokemonView", options: list[discord.SelectOption], *, yours: bool):
        self.nav = nav
        self.yours = yours
        super().__init__(placeholder="Your Pokémon…" if yours else "Opponent Pokémon…", options=options, row=0 if yours else 1)

    async def callback(self, interaction: discord.Interaction):
        if self.yours:
            self.nav.your_uid = int(self.values[0])
        else:
            self.nav.their_uid = int(self.values[0])
        self.nav.start.disabled = not (self.nav.your_uid and self.nav.their_uid)
        await interaction.response.edit_message(view=self.nav)


class BattlePokemonView(OwnedView):
    def __init__(self, owner_id: int, opponent: discord.Member | discord.User, yours: list[discord.SelectOption], theirs: list[discord.SelectOption]):
        super().__init__(owner_id)
        self.opponent = opponent
        self.your_uid: int | None = None
        self.their_uid: int | None = None
        self.add_item(PokemonUidSelect(self, yours, yours=True))
        self.add_item(PokemonUidSelect(self, theirs, yours=False))
        self.start.disabled = True

    @discord.ui.button(label="Send Challenge", emoji="⚔️", style=discord.ButtonStyle.danger, row=2)
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.your_uid is None or self.their_uid is None:
            return await interaction.response.send_message("Choose both Pokémon first.", ephemeral=True)
        poke = interaction.client.get_cog("PokeCord")
        if poke is None:
            return await interaction.response.send_message("Battle backend is not loaded.", ephemeral=True)
        command = getattr(poke, "blak_battle", None)
        callback = getattr(command, "callback", None)
        if callback is None:
            return await interaction.response.send_message("Battle command is unavailable.", ephemeral=True)
        await callback(poke, interaction, self.opponent, int(self.your_uid), int(self.their_uid))

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.secondary, row=2)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            embed=discord.Embed(title="⚔️ PokéNav · Battle Center", description="Challenge cancelled.", color=discord.Color.red()),
            view=BattleCenterView(self.owner_id),
        )


class GymRegionSelect(discord.ui.Select):
    def __init__(self, nav: "GymRegionView", options: list[discord.SelectOption]):
        self.nav = nav
        super().__init__(placeholder="Choose a region…", options=options)

    async def callback(self, interaction: discord.Interaction):
        region = self.values[0]
        poke = interaction.client.get_cog("PokeCord")
        module = __import__(poke.__module__, fromlist=["GYM_LEADERS"])
        leaders = getattr(module, "GYM_LEADERS", {}).get(region, [])
        options = [
            discord.SelectOption(
                label=str(row.get("name") or _pretty(row.get("key")))[:100],
                value=str(row.get("key")),
                description=f"{_pretty(row.get('type'))}-type · {row.get('badge', 'Badge')}"[:100],
            )
            for row in leaders
        ][:25]
        await interaction.response.edit_message(
            embed=discord.Embed(title=f"🏆 {_pretty(region)} League", description="Choose a Gym Leader.", color=discord.Color.gold()),
            view=GymLeaderView(self.nav.owner_id, region, options),
        )


class GymRegionView(OwnedView):
    def __init__(self, owner_id: int, options: list[discord.SelectOption]):
        super().__init__(owner_id)
        self.add_item(GymRegionSelect(self, options))

    @discord.ui.button(label="My Badges", emoji="📛", style=discord.ButtonStyle.primary, row=1)
    async def badges(self, interaction: discord.Interaction, button: discord.ui.Button):
        community_id, player_id, _ = await _community_context(interaction.guild, interaction.user)
        rows = await db.fetch(
            'SELECT region,leader,badge,wins,first_won_at FROM pokecord_gym_badges WHERE community_id=$1 AND player_id=$2 ORDER BY first_won_at',
            community_id,
            player_id,
        )
        embed = discord.Embed(title="📛 Gym Badges", color=discord.Color.gold())
        embed.description = "\n".join(
            f"• **{row['badge']}** · {_pretty(row['region'])} · {_pretty(row['leader'])} · {int(row['wins'])} win{'s' if int(row['wins']) != 1 else ''}"
            for row in rows
        ) or "You haven't defeated a Gym Leader yet."
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="PokéNav", emoji="⬅️", style=discord.ButtonStyle.secondary, row=1)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_hub_embed(interaction.guild, interaction.user, include_trainer=True), view=SessionHubView(self.owner_id))


class GymLeaderSelect(discord.ui.Select):
    def __init__(self, nav: "GymLeaderView", options: list[discord.SelectOption]):
        self.nav = nav
        super().__init__(placeholder="Choose a Gym Leader…", options=options)

    async def callback(self, interaction: discord.Interaction):
        leader = self.values[0]
        _, _, options = await healthy_pokemon(interaction.guild, interaction.user)
        if not options:
            return await interaction.response.send_message("You have no healthy Pokémon available for a Gym challenge.", ephemeral=True)
        await interaction.response.edit_message(
            embed=discord.Embed(
                title="🏆 Choose Your Starting Pokémon",
                description="This chooses your lead Pokémon. The full roster builder opens next.",
                color=discord.Color.gold(),
            ),
            view=GymStarterView(self.nav.owner_id, self.nav.region, leader, options),
        )


class GymLeaderView(OwnedView):
    def __init__(self, owner_id: int, region: str, options: list[discord.SelectOption]):
        super().__init__(owner_id)
        self.region = str(region)
        self.add_item(GymLeaderSelect(self, options))

    @discord.ui.button(label="Back", emoji="⬅️", style=discord.ButtonStyle.secondary, row=1)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        poke = interaction.client.get_cog("PokeCord")
        module = __import__(poke.__module__, fromlist=["GYM_REGION_META"])
        meta = getattr(module, "GYM_REGION_META", {})
        options = [discord.SelectOption(label=str(v.get("name") or _pretty(k))[:100], value=str(k)) for k, v in meta.items()][:25]
        await interaction.response.edit_message(embed=discord.Embed(title="🏆 Pokémon League", color=discord.Color.gold()), view=GymRegionView(self.owner_id, options))


class GymStarterSelect(discord.ui.Select):
    def __init__(self, nav: "GymStarterView", options: list[discord.SelectOption]):
        self.nav = nav
        super().__init__(placeholder="Choose your starter…", options=options)

    async def callback(self, interaction: discord.Interaction):
        self.nav.pokemon_uid = int(self.values[0])
        self.nav.start.disabled = False
        await interaction.response.edit_message(view=self.nav)


class GymStarterView(OwnedView):
    def __init__(self, owner_id: int, region: str, leader: str, options: list[discord.SelectOption]):
        super().__init__(owner_id)
        self.region = str(region)
        self.leader = str(leader)
        self.pokemon_uid: int | None = None
        self.add_item(GymStarterSelect(self, options))
        self.start.disabled = True

    @discord.ui.button(label="Build Roster & Challenge", emoji="🏆", style=discord.ButtonStyle.success, row=1)
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.pokemon_uid is None:
            return await interaction.response.send_message("Choose a starting Pokémon first.", ephemeral=True)
        poke = interaction.client.get_cog("PokeCord")
        command = getattr(poke, "gym_battle", None) if poke else None
        callback = getattr(command, "callback", None)
        if callback is None:
            return await interaction.response.send_message("Gym backend is unavailable.", ephemeral=True)
        await callback(poke, interaction, self.region, self.leader, int(self.pokemon_uid))

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.secondary, row=1)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=await build_hub_embed(interaction.guild, interaction.user, include_trainer=True), view=SessionHubView(self.owner_id))


class PokeNavCommands(commands.GroupCog, group_name="pokenav", group_description="SpryteAI unified Pokémon navigation"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._view_registered = False

    async def cog_load(self):
        if not self._view_registered:
            self.bot.add_view(PokeNavHubView())
            self._view_registered = True
            log.info("Registered persistent PokéNav hub view")

    async def _admin(self, interaction: discord.Interaction) -> bool:
        if await self.bot.is_owner(interaction.user):
            return True
        if isinstance(interaction.user, discord.Member):
            perms = interaction.user.guild_permissions
            if perms.administrator or perms.manage_guild:
                return True
        await interaction.response.send_message("You need **Manage Server** to configure PokéNav.", ephemeral=True)
        return False

    async def _save_config(
        self,
        guild: discord.Guild,
        *,
        pokenav_channel: discord.TextChannel,
        battle_channel: discord.TextChannel,
        gym_channel: discord.TextChannel,
        changed_by: int,
        panel_message_id: int | None = None,
    ) -> dict[str, Any]:
        community_id = await db.community_id_for_guild(guild)
        patch = {
            POKENAV_SECTION: {
                "channel_id": int(pokenav_channel.id),
                "battle_log_channel_id": int(battle_channel.id),
                "gym_log_channel_id": int(gym_channel.id),
                **({"panel_message_id": int(panel_message_id)} if panel_message_id else {}),
            }
        }
        await db.patch_community_override(community_id, patch, changed_by=changed_by)
        return patch[POKENAV_SECTION]

    @app_commands.command(name="setup", description="Configure or create PokéNav, battle-log and Gym-log channels")
    @app_commands.describe(
        pokenav_channel="Channel for the persistent PokéNav panel",
        battle_log_channel="Public PvP battle log channel",
        gym_log_channel="Public Gym battle log channel",
        create_missing="Create missing channels automatically",
    )
    async def setup(
        self,
        interaction: discord.Interaction,
        pokenav_channel: discord.TextChannel | None = None,
        battle_log_channel: discord.TextChannel | None = None,
        gym_log_channel: discord.TextChannel | None = None,
        create_missing: bool = True,
    ):
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage("Run this inside a server.")
        if not await self._admin(interaction):
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        guild = interaction.guild
        category = None
        if create_missing and (pokenav_channel is None or battle_log_channel is None or gym_log_channel is None):
            category = discord.utils.get(guild.categories, name="🛰️・POKÉNAV")
            if category is None:
                category = await guild.create_category("🛰️・POKÉNAV", reason="SpryteAI PokéNav setup")
        if pokenav_channel is None and create_missing:
            pokenav_channel = discord.utils.get(guild.text_channels, name="pokemon-pokenav") or await guild.create_text_channel("pokemon-pokenav", category=category, reason="SpryteAI PokéNav setup")
        if battle_log_channel is None and create_missing:
            battle_log_channel = discord.utils.get(guild.text_channels, name="pokemon-battles") or await guild.create_text_channel("pokemon-battles", category=category, reason="SpryteAI PokéNav setup")
        if gym_log_channel is None and create_missing:
            gym_log_channel = discord.utils.get(guild.text_channels, name="pokemon-gyms") or await guild.create_text_channel("pokemon-gyms", category=category, reason="SpryteAI PokéNav setup")
        if pokenav_channel is None or battle_log_channel is None or gym_log_channel is None:
            return await interaction.followup.send(
                "Choose all three channels, or set `create_missing:true`.", ephemeral=True
            )
        await self._save_config(
            guild,
            pokenav_channel=pokenav_channel,
            battle_channel=battle_log_channel,
            gym_channel=gym_log_channel,
            changed_by=interaction.user.id,
        )
        embed = await build_hub_embed(guild, interaction.user)
        message = await pokenav_channel.send(embed=embed, view=PokeNavHubView())
        await self._save_config(
            guild,
            pokenav_channel=pokenav_channel,
            battle_channel=battle_log_channel,
            gym_channel=gym_log_channel,
            changed_by=interaction.user.id,
            panel_message_id=message.id,
        )
        await interaction.followup.send(
            f"PokéNav configured.\n🛰️ {pokenav_channel.mention}\n⚔️ {battle_log_channel.mention}\n🏆 {gym_log_channel.mention}\nPanel: {message.jump_url}",
            ephemeral=True,
        )

    @app_commands.command(name="panel", description="Post or refresh the persistent PokéNav panel")
    async def panel(self, interaction: discord.Interaction):
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage("Run this inside a server.")
        community_id, _, cfg = await _community_context(interaction.guild, interaction.user)
        nav_cfg = _pokenav_config(cfg)
        channel = _channel_from_id(interaction.guild, nav_cfg.get("channel_id"))
        if channel is None or not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message(
                "PokéNav isn't configured yet. Run `/pokenav setup` first.", ephemeral=True
            )
        await interaction.response.defer(thinking=True, ephemeral=True)
        embed = await build_hub_embed(interaction.guild, interaction.user)
        message = None
        try:
            message_id = int(nav_cfg.get("panel_message_id") or 0)
        except (TypeError, ValueError):
            message_id = 0
        if message_id:
            try:
                message = await channel.fetch_message(message_id)
                await message.edit(embed=embed, view=PokeNavHubView())
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                message = None
        if message is None:
            message = await channel.send(embed=embed, view=PokeNavHubView())
            await db.patch_community_override(
                community_id,
                {POKENAV_SECTION: {"panel_message_id": int(message.id)}},
                changed_by=interaction.user.id,
            )
        await interaction.followup.send(f"PokéNav panel ready: {message.jump_url}", ephemeral=True)

    @app_commands.command(name="status", description="Show PokéNav channel routing for this community")
    async def status(self, interaction: discord.Interaction):
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage("Run this inside a server.")
        community_id, _, cfg = await _community_context(interaction.guild, interaction.user)
        nav = _pokenav_config(cfg)
        def mention(key: str) -> str:
            ch = _channel_from_id(interaction.guild, nav.get(key))
            return ch.mention if ch else "Not configured"
        embed = discord.Embed(title="🛰️ PokéNav Routing", color=discord.Color.blurple())
        embed.add_field(name="PokéNav", value=mention("channel_id"), inline=False)
        embed.add_field(name="Battle Logs", value=mention("battle_log_channel_id"), inline=False)
        embed.add_field(name="Gym Logs", value=mention("gym_log_channel_id"), inline=False)
        embed.set_footer(text=f"Community {community_id}")
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(PokeNavCommands(bot))
    log.info("Cog loaded: PokeNavCommands")
