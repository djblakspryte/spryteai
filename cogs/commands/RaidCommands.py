from __future__ import annotations

import asyncio
import json
import logging
from weakref import WeakSet
import math
import random
from datetime import datetime, timezone
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from services import db
from utils.pokeapi import PokeAPIClient, PokeAPIError

log = logging.getLogger(__name__)


def _pretty(value: object) -> str:
    return str(value or "Unknown").replace("-", " ").replace("_", " ").title()


def _json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if not value:
        return {}
    try:
        return json.loads(value)
    except Exception:
        return {}


class RaidPublicView(discord.ui.View):
    """Persistent public controls. Each click resolves the active raid by community."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="Join Raid", emoji="🛡️", style=discord.ButtonStyle.success,
                       custom_id="spryteai:raid:join", row=0)
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog = interaction.client.get_cog("RaidCommands")
        if cog is None:
            return await interaction.response.send_message("Raid backend is unavailable.", ephemeral=True)
        await cog.discord_join(interaction)

    @discord.ui.button(label="Attack", emoji="⚔️", style=discord.ButtonStyle.danger,
                       custom_id="spryteai:raid:attack", row=0)
    async def attack(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog = interaction.client.get_cog("RaidCommands")
        if cog is None:
            return await interaction.response.send_message("Raid backend is unavailable.", ephemeral=True)
        await cog.discord_attack(interaction)

    @discord.ui.button(label="Status", emoji="📊", style=discord.ButtonStyle.secondary,
                       custom_id="spryteai:raid:status", row=0)
    async def status(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog = interaction.client.get_cog("RaidCommands")
        if cog is None:
            return await interaction.response.send_message("Raid backend is unavailable.", ephemeral=True)
        await cog.discord_status(interaction)


class RaidCommands(commands.GroupCog, group_name="raid-admin", group_description="Manage SpryteAI community raids"):
    ATTACK_COOLDOWN_SECONDS = 4

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.api = PokeAPIClient()
        self._persistent_views: WeakSet[RaidPublicView] = WeakSet()
        self._raid_locks: dict[int, asyncio.Lock] = {}

    def persistent_view(self) -> RaidPublicView:
        view = RaidPublicView()
        self._persistent_views.add(view)
        return view

    async def cog_load(self) -> None:
        await self.api.start()
        self.bot.add_view(self.persistent_view())

    async def cog_unload(self) -> None:
        for view in list(self._persistent_views):
            view.stop()
        await self.api.close()

    async def _is_admin(self, interaction: discord.Interaction) -> bool:
        if await self.bot.is_owner(interaction.user):
            return True
        if isinstance(interaction.user, discord.Member):
            perms = interaction.user.guild_permissions
            if perms.administrator or perms.manage_guild:
                return True
        await interaction.response.send_message("You need **Manage Server** to manage raids.", ephemeral=True)
        return False

    async def _community(self, guild: discord.Guild) -> int:
        return int(await db.community_id_for_guild(guild))

    async def _raid_channel(self, guild: discord.Guild) -> discord.TextChannel | None:
        cid = await self._community(guild)
        cfg = await db.get_community_config_by_id(cid)
        nav = cfg.get("pokenav", {}) if isinstance(cfg.get("pokenav"), dict) else {}
        try:
            channel_id = int(nav.get("raid_log_channel_id") or 0)
        except (TypeError, ValueError):
            channel_id = 0
        channel = guild.get_channel(channel_id) if channel_id else None
        return channel if isinstance(channel, discord.TextChannel) else None

    async def _selected_pokemon(self, community_id: int, player_id: int) -> Any | None:
        async with db.tenant_connection(community_id) as conn:
            return await conn.fetchrow(
                '''SELECT "uid","index","name","lvl","type","moves","hp","battle_hp",
                          "attack","defense","sp_attack","sp_defense","speed","base_speed","shiny"
                   FROM pokecord_poke_data_scoped
                   WHERE "ownerid"=$1 AND "selected"=TRUE
                   LIMIT 1''',
                int(player_id),
            )

    async def _pokemon_by_uid(self, community_id: int, player_id: int, uid: int) -> Any | None:
        async with db.tenant_connection(community_id) as conn:
            return await conn.fetchrow(
                '''SELECT "uid","index","name","lvl","type","moves","hp","battle_hp",
                          "attack","defense","sp_attack","sp_defense","speed","base_speed","shiny"
                   FROM pokecord_poke_data_scoped
                   WHERE "ownerid"=$1 AND "uid"=$2 LIMIT 1''',
                int(player_id), int(uid),
            )

    async def _move_for(self, pokemon: Any) -> dict[str, Any]:
        candidates: list[dict[str, Any]] = []
        for raw in pokemon["moves"] or []:
            try:
                move = json.loads(raw) if isinstance(raw, str) else dict(raw)
            except Exception:
                continue
            url = move.get("url")
            if not url:
                continue
            try:
                detail = await self.api.get_json(url)
            except Exception:
                continue
            if (detail.get("damage_class") or {}).get("name") == "status":
                continue
            candidates.append(detail)
        if not candidates:
            return await self.api.move(165)  # Struggle
        # Weighted toward useful attacks without making raids deterministic.
        candidates.sort(key=lambda m: int(m.get("power") or 0), reverse=True)
        return random.choice(candidates[: min(2, len(candidates))])

    @staticmethod
    def _boss_phase_multiplier(phase: int) -> float:
        return {1: 1.0, 2: 1.08, 3: 1.16, 4: 1.28}.get(int(phase), 1.0)

    async def _damage(self, pokemon: Any, raid: Any, move: dict[str, Any]) -> tuple[int, bool]:
        meta = _json(raid["metadata"])
        power = max(1, int(move.get("power") or 50))
        damage_class = (move.get("damage_class") or {}).get("name")
        atk = int(pokemon["sp_attack"] if damage_class == "special" else pokemon["attack"])
        defense = int(meta.get("sp_defense") if damage_class == "special" else meta.get("defense") or 80)
        if damage_class == "special":
            defense = int(meta.get("sp_defense") or 80)
        level = int(pokemon["lvl"])
        move_type = str((move.get("type") or {}).get("name") or "normal")
        types = pokemon["type"] or []
        stab = 1.5 if move_type in types else 1.0
        crit = random.random() < max(0.04, min(0.20, int(pokemon["base_speed"] or 50) / 1000))
        crit_mult = 1.5 if crit else 1.0
        raw = (((2 * level / 5 + 2) * power * max(1, atk) / max(1, defense)) / 50 + 2)
        damage = max(1, int(raw * stab * crit_mult * random.uniform(0.85, 1.0)))
        # Raid scale keeps individual hits meaningful against inflated boss HP.
        return max(1, damage * 3), crit

    async def _boss_counter(self, community_id: int, raid: Any, pokemon: Any, player_id: int) -> tuple[int, int]:
        meta = _json(raid["metadata"])
        phase_mult = self._boss_phase_multiplier(int(raid["phase"]))
        boss_attack = int(meta.get("attack") or 100)
        defense = max(1, int(pokemon["defense"] or 1))
        level = int(raid["boss_level"])
        power = int(meta.get("boss_move_power") or 70)
        raw = (((2 * level / 5 + 2) * power * boss_attack / defense) / 50 + 2)
        damage = max(1, int(raw * phase_mult * random.uniform(0.85, 1.0)))
        current = int(pokemon["battle_hp"] if pokemon["battle_hp"] is not None else pokemon["hp"])
        after = max(0, current - damage)
        async with db.tenant_connection(community_id) as conn:
            await conn.execute(
                '''UPDATE pokecord_poke_data_scoped SET "battle_hp"=$3
                   WHERE "ownerid"=$1 AND "uid"=$2''',
                int(player_id), int(pokemon["uid"]), after,
            )
        return damage, after

    async def build_raid_embed(self, raid: Any) -> discord.Embed:
        participants = await db.list_raid_participants(int(raid["raid_id"]), limit=10)
        hp = int(raid["boss_current_hp"])
        max_hp = int(raid["boss_max_hp"])
        pct = 0 if max_hp <= 0 else hp / max_hp
        blocks = 16
        filled = max(0, min(blocks, round(blocks * pct)))
        bar = "█" * filled + "░" * (blocks - filled)
        meta = _json(raid["metadata"])
        embed = discord.Embed(
            title=f"🔥 Community Raid · {_pretty(raid['boss_species_name'])}",
            description=(
                f"**Lv.{int(raid['boss_level'])} Raid Boss · Phase {int(raid['phase'])}**\n"
                f"`{bar}` **{hp:,}/{max_hp:,} HP**\n"
                f"Ends {discord.utils.format_dt(raid['ends_at'], style='R')}"
            ),
            color=discord.Color.red() if str(raid["status"]) == "active" else discord.Color.gold(),
        )
        image = str(meta.get("image_url") or "")
        if image:
            embed.set_thumbnail(url=image)
        if participants:
            leaders = []
            for idx, row in enumerate(participants[:5], 1):
                leaders.append(f"**{idx}.** <@{int(row['player_id'])}> · {int(row['damage_dealt']):,} dmg · {int(row['attacks'])} hits")
            embed.add_field(name=f"Raid Team · {len(participants)} trainer(s)", value="\n".join(leaders), inline=False)
        else:
            embed.add_field(name="Raid Team", value="No trainers have joined yet.", inline=False)
        actions = await db.recent_raid_actions(int(raid["raid_id"]), limit=5)
        if actions:
            lines = []
            for row in actions:
                if str(row["action_type"]) == "attack":
                    lines.append(f"⚔️ <@{int(row['player_id'])}> used **{_pretty(row['move_name'])}** for **{int(row['damage']):,}**")
            if lines:
                embed.add_field(name="Recent Actions", value="\n".join(lines)[-1024:], inline=False)
        embed.set_footer(text="Join and attack from Discord PokéNav or Twitch chat with !raid")
        return embed

    async def refresh_public_message(self, guild: discord.Guild, raid: Any | None = None) -> None:
        if raid is None:
            raid = await db.get_active_raid(await self._community(guild))
        if raid is None:
            return
        try:
            channel_id = int(raid["log_channel_id"] or 0)
            message_id = int(raid["log_message_id"] or 0)
        except Exception:
            return
        channel = guild.get_channel(channel_id)
        if not isinstance(channel, discord.TextChannel) or not message_id:
            return
        try:
            message = await channel.fetch_message(message_id)
            await message.edit(embed=await self.build_raid_embed(raid), view=self.persistent_view())
        except discord.HTTPException:
            log.exception("Unable to refresh raid message %s", message_id)

    async def _overlay_update(self, community_id: int, raid: Any, *, last_action: str | None = None) -> None:
        twitch = self.bot.get_cog("TwitchCommands")
        overlay = getattr(twitch, "overlay", None) if twitch else None
        if overlay is None or not getattr(overlay, "started", False):
            return
        try:
            await overlay.show_raid(
                community_id,
                boss_name=str(raid["boss_species_name"]),
                boss_hp=int(raid["boss_current_hp"]),
                boss_max_hp=int(raid["boss_max_hp"]),
                phase=int(raid["phase"]),
                image_url=str(_json(raid["metadata"]).get("image_url") or ""),
                ends_at_ms=int(raid["ends_at"].timestamp() * 1000),
                last_action=last_action,
                active=str(raid["status"]) == "active",
            )
        except Exception:
            log.exception("Unable to update raid overlay")

    async def start_raid_for_guild(self, guild: discord.Guild, *, species: str, level: int, duration_minutes: int, created_by: int | None) -> Any:
        community_id = await self._community(guild)
        data = await self.api.pokemon(species.strip().lower().replace(" ", "-"))
        stats = {str(x["stat"]["name"]): int(x["base_stat"]) for x in data.get("stats", [])}
        lvl = max(5, min(100, int(level)))
        normal_hp = int(((2 * stats.get("hp", 80) * lvl) / 100) + lvl + 10)
        max_hp = max(1500, normal_hp * 28)
        metadata = {
            "types": [x["type"]["name"] for x in data.get("types", [])],
            "attack": stats.get("attack", 100),
            "defense": stats.get("defense", 100),
            "sp_attack": stats.get("special-attack", 100),
            "sp_defense": stats.get("special-defense", 100),
            "speed": stats.get("speed", 100),
            "boss_move_power": 70,
            "image_url": self.api.artwork_url(data) or "",
        }
        raid = await db.create_raid(
            community_id,
            boss_dex_id=int(data["id"]),
            boss_species_name=str(data["name"]),
            boss_level=lvl,
            boss_max_hp=max_hp,
            duration_minutes=duration_minutes,
            created_by=created_by,
            metadata=metadata,
        )
        channel = await self._raid_channel(guild)
        if channel is None:
            raise ValueError("PokéNav raid logging is not configured. Run `/pokenav setup` first.")
        message = await channel.send(embed=await self.build_raid_embed(raid), view=self.persistent_view())
        await db.set_raid_log_message(int(raid["raid_id"]), channel.id, message.id)
        raid = await db.get_active_raid(community_id)
        await db.add_world_event(
            community_id,
            "raid",
            f"{_pretty(data['name'])} Raid",
            description=f"A Lv.{lvl} {_pretty(data['name'])} raid has begun!",
            metadata={"raid_id": int(raid["raid_id"]), "dex_id": int(data["id"])},
            duration_seconds=int(duration_minutes) * 60,
        )
        await self._overlay_update(community_id, raid, last_action="RAID STARTED")
        return raid

    async def join_player(self, community_id: int, player_id: int, *, platform: str) -> str:
        raid = await db.get_active_raid(community_id)
        if raid is None:
            return "There is no active raid right now."
        pokemon = await self._selected_pokemon(community_id, player_id)
        if pokemon is None:
            return "Select a Pokémon before joining the raid."
        hp = int(pokemon["battle_hp"] if pokemon["battle_hp"] is not None else pokemon["hp"])
        if hp <= 0:
            return f"{_pretty(pokemon['name'])} has fainted. Heal or select another Pokémon first."
        await db.join_raid(
            int(raid["raid_id"]), community_id, player_id,
            pokemon_uid=int(pokemon["uid"]), pokemon_dex_id=int(pokemon["index"]),
            pokemon_species_name=str(pokemon["name"]), platform=platform,
        )
        return f"Joined the {_pretty(raid['boss_species_name'])} raid with {_pretty(pokemon['name'])} (UID {pokemon['uid']})."

    async def attack_player(self, community_id: int, player_id: int, *, platform: str) -> str:
        lock = self._raid_locks.setdefault(int(community_id), asyncio.Lock())
        async with lock:
            raid = await db.get_active_raid(community_id)
            if raid is None:
                return "There is no active raid right now."
            participant = await db.get_raid_participant(int(raid["raid_id"]), player_id)
            if participant is None:
                return "Join the raid first."
            last = participant["last_action_at"]
            if last is not None:
                elapsed = (datetime.now(timezone.utc) - last).total_seconds()
                if elapsed < self.ATTACK_COOLDOWN_SECONDS:
                    return f"Attack cooldown: {math.ceil(self.ATTACK_COOLDOWN_SECONDS - elapsed)}s."
            pokemon = await self._pokemon_by_uid(community_id, player_id, int(participant["pokemon_uid"]))
            if pokemon is None:
                return "Your raid Pokémon could not be found. Rejoin the raid."
            hp = int(pokemon["battle_hp"] if pokemon["battle_hp"] is not None else pokemon["hp"])
            if hp <= 0:
                return f"{_pretty(pokemon['name'])} has fainted. Heal it, then rejoin with a healthy Pokémon."
            move = await self._move_for(pokemon)
            damage, crit = await self._damage(pokemon, raid, move)
            # Boss retaliation occurs only if this hit does not finish the raid.
            projected = max(0, int(raid["boss_current_hp"]) - damage)
            counter_damage = 0
            after_hp = hp
            if projected > 0:
                counter_damage, after_hp = await self._boss_counter(community_id, raid, pokemon, player_id)
            result = await db.apply_raid_attack(
                int(raid["raid_id"]), community_id, player_id,
                move_name=str(move.get("name") or "attack"), requested_damage=damage,
                pokemon_hp_after=after_hp,
                metadata={"platform": platform, "critical": crit, "counter_damage": counter_damage},
            )
            updated = result["raid"]
            action = f"{_pretty(pokemon['name'])} used {_pretty(move.get('name'))}: {int(result['damage']):,} dmg"
            if crit:
                action += " · CRITICAL"
            if counter_damage:
                action += f" · boss hit back for {counter_damage}"
            await self._overlay_update(community_id, updated, last_action=action)
            guild_id = await db.primary_guild_id_for_community(community_id)
            guild = self.bot.get_guild(int(guild_id)) if guild_id else None
            if guild:
                await self.refresh_public_message(guild, updated)
            if result["defeated"]:
                await self.finalize_victory(community_id, updated)
                return f"⚔️ {_pretty(pokemon['name'])} dealt {int(result['damage']):,} damage with {_pretty(move.get('name'))}. 🏆 RAID BOSS DEFEATED!"
            faint = " · Your Pokémon fainted!" if after_hp <= 0 else f" · HP {after_hp}/{int(pokemon['hp'])}"
            return f"⚔️ {_pretty(pokemon['name'])} used {_pretty(move.get('name'))} for {int(result['damage']):,} damage.{faint} Boss HP: {int(updated['boss_current_hp']):,}/{int(updated['boss_max_hp']):,}."

    async def finalize_victory(self, community_id: int, raid: Any) -> None:
        participants = await db.list_raid_participants(int(raid["raid_id"]), limit=100)
        total = max(1, sum(int(x["damage_dealt"]) for x in participants))
        for row in participants:
            player_id = int(row["player_id"])
            share = int(row["damage_dealt"]) / total
            credits = 300 + int(700 * share)
            materials = 25 + int(75 * share)
            if not await db.mark_raid_rewarded(int(raid["raid_id"]), player_id, community_id, credits=credits, materials=materials):
                continue
            await db.change_player_credits(community_id, player_id, credits)
            await db.award_world_materials(community_id, player_id, materials)
            try:
                await db.record_mastery_event(
                    community_id, player_id, int(row["pokemon_dex_id"]), str(row["pokemon_species_name"]), "raid_win"
                )
                await db.record_pokemon_memory(
                    community_id, player_id, int(row["pokemon_uid"]), "raid-victory",
                    f"Helped defeat the Lv.{int(raid['boss_level'])} {_pretty(raid['boss_species_name'])} raid boss.",
                    metadata={"raid_id": int(raid["raid_id"]), "damage": int(row["damage_dealt"])},
                )
                await db.add_pokemon_bond(community_id, player_id, int(row["pokemon_uid"]), 6)
            except Exception:
                log.exception("Unable to record raid progression for player %s", player_id)
        await db.record_world_activity(community_id, "raid", research_xp=10, activity_score=5, amount=1)
        await db.add_world_event(
            community_id, "raid-victory", f"{_pretty(raid['boss_species_name'])} defeated!",
            description=f"{len(participants)} trainers defeated the community raid boss.",
            metadata={"raid_id": int(raid["raid_id"]), "participants": len(participants)},
            active=False,
        )
        await self._overlay_update(community_id, raid, last_action="RAID CLEARED")
        guild_id = await db.primary_guild_id_for_community(community_id)
        guild = self.bot.get_guild(int(guild_id)) if guild_id else None
        if guild:
            await self.refresh_public_message(guild, raid)
            channel = await self._raid_channel(guild)
            if channel:
                top = sorted(participants, key=lambda r: int(r["damage_dealt"]), reverse=True)[:3]
                lines = [f"{idx}. <@{int(r['player_id'])}> — **{int(r['damage_dealt']):,}** damage" for idx, r in enumerate(top, 1)]
                await channel.send(
                    embed=discord.Embed(
                        title=f"🏆 Raid Victory · {_pretty(raid['boss_species_name'])}",
                        description="\n".join(lines) or "Raid cleared!",
                        color=discord.Color.gold(),
                    )
                )

    async def discord_join(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message("Raids only work inside a server.", ephemeral=True)
        community_id, player_id = await db.resolve_discord_player(interaction.guild, interaction.user)
        text = await self.join_player(int(community_id), int(player_id), platform="discord")
        await interaction.response.send_message(text, ephemeral=True)
        raid = await db.get_active_raid(int(community_id))
        if raid:
            await self.refresh_public_message(interaction.guild, raid)

    async def discord_attack(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message("Raids only work inside a server.", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        community_id, player_id = await db.resolve_discord_player(interaction.guild, interaction.user)
        text = await self.attack_player(int(community_id), int(player_id), platform="discord")
        await interaction.followup.send(text, ephemeral=True)

    async def discord_status(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return await interaction.response.send_message("Raids only work inside a server.", ephemeral=True)
        community_id = await self._community(interaction.guild)
        raid = await db.get_active_raid(community_id)
        if raid is None:
            return await interaction.response.send_message("There is no active raid right now.", ephemeral=True)
        await interaction.response.send_message(embed=await self.build_raid_embed(raid), ephemeral=True)

    async def twitch_command(self, community_id: int, player_id: int, name: str, args: list[str]) -> str:
        sub = args[0].casefold() if args else "status"
        if sub == "join":
            return f"@{name} {await self.join_player(community_id, player_id, platform='twitch')}"
        if sub in {"attack", "hit"}:
            return f"@{name} {await self.attack_player(community_id, player_id, platform='twitch')}"
        raid = await db.get_active_raid(community_id)
        if raid is None:
            return f"@{name} there is no active raid right now."
        participants = await db.list_raid_participants(int(raid["raid_id"]), limit=100)
        return (
            f"🔥 {_pretty(raid['boss_species_name'])} Lv.{int(raid['boss_level'])} · Phase {int(raid['phase'])} · "
            f"HP {int(raid['boss_current_hp']):,}/{int(raid['boss_max_hp']):,} · {len(participants)} trainers · "
            f"use !raid join then !raid attack"
        )

    @app_commands.command(name="start", description="Start a community raid boss")
    @app_commands.describe(species="Pokémon species/name", level="Raid boss level", duration_minutes="Raid duration")
    async def start(self, interaction: discord.Interaction, species: str, level: app_commands.Range[int, 5, 100] = 60, duration_minutes: app_commands.Range[int, 5, 180] = 30):
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage("Run this inside a server.")
        if not await self._is_admin(interaction):
            return
        await interaction.response.defer(thinking=True, ephemeral=True)
        try:
            raid = await self.start_raid_for_guild(
                interaction.guild, species=species, level=int(level), duration_minutes=int(duration_minutes), created_by=interaction.user.id
            )
        except (ValueError, PokeAPIError) as exc:
            return await interaction.followup.send(str(exc), ephemeral=True)
        await interaction.followup.send(
            f"🔥 {_pretty(raid['boss_species_name'])} raid started with {int(raid['boss_max_hp']):,} HP.", ephemeral=True
        )

    @app_commands.command(name="end", description="Cancel the active community raid")
    async def end(self, interaction: discord.Interaction):
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage("Run this inside a server.")
        if not await self._is_admin(interaction):
            return
        community_id = await self._community(interaction.guild)
        raid = await db.get_active_raid(community_id)
        if raid is None:
            return await interaction.response.send_message("There is no active raid.", ephemeral=True)
        await db.cancel_raid(int(raid["raid_id"]), community_id)
        await interaction.response.send_message("Raid cancelled.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(RaidCommands(bot))
    log.info("Cog loaded: RaidCommands")
