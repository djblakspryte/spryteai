"""Private dinosaur inventory and confirmation views."""
import json
import math
from collections import defaultdict

import discord

from .vault_map import FILENAME
from .parking_demo import vault


def stored_vital_percent(snapshot, key):
    physiology = snapshot.get("physiology") or {}
    amount = physiology.get(key, snapshot.get(key))
    maximum = physiology.get("max_" + key, snapshot.get("max_" + key))
    if maximum is None and key == "health":
        maximum = (snapshot.get("injuries") or {}).get("max_health")
    if not all(type(value) in (int, float) and math.isfinite(value) for value in (amount, maximum)):
        return "—"
    if maximum <= 0 or amount < 0:
        return "—"
    return f"{min(amount / maximum, 1):.0%}"


class VaultView(discord.ui.View):
    def __init__(self, owner, cog, rows, species=None, page=0, selected=None, park=False):
        super().__init__(timeout=300)
        self.owner, self.cog, self.rows = owner, cog, rows
        self.species, self.page = species, page
        self.selected, self.parking = selected, park
        self.submitted = False
        if selected is not None or park:
            self.remove_item(self.previous)
            self.remove_item(self.next_page)
            self.remove_item(self.status)
            if park:
                self.remove_item(self.saved)
                self.current.label = "Confirm Park"
                self.current.style = discord.ButtonStyle.danger
            else:
                self.saved.disabled = not selected["has_location"]
            return
        self.remove_item(self.current)
        self.remove_item(self.saved)
        groups = defaultdict(list)
        for row in rows:
            groups[row["species"]].append(row)
        self.items = list(groups) if species is None else groups[species]
        start = page * 25
        options = []
        for i, item in enumerate(self.items[start:start + 25], start):
            if species is None:
                label = f"{item} · {len(groups[item])} stored"
            else:
                growth = json.loads(item["snapshot"]).get("growth")
                label = f"#{item['id']}"
                if isinstance(growth, (int, float)):
                    label += f" · {growth:.0%} growth"
            description = None
            if species is not None:
                saved = json.loads(item["snapshot"])
                female = (saved.get("appearance") or {}).get("is_female")
                mutations = (saved.get("mutations") or {}).get("active") or []
                count = sum(bool(name and name != "None") for name in mutations)
                details = [f"{count} active mutation(s)"]
                if isinstance(female, bool):
                    details.insert(0, "Female" if female else "Male")
                description = " · ".join(details)
            options.append(discord.SelectOption(label=label[:100], value=str(i), description=description))
        if options:
            select = discord.ui.Select(options=options, row=0, placeholder="Choose a species" if species is None else "Choose a parked dinosaur")
            select.callback = self.select
            self.add_item(select)
        self.previous.disabled = page == 0
        self.next_page.disabled = start + 25 >= len(self.items)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner:
            return True
        await interaction.response.send_message("Open Dinosaur Storage to view your own inventory.", ephemeral=True)
        return False

    def card(self):
        color = 0xB49762
        if self.parking:
            return discord.Embed(title="Park active dinosaur", color=color,
                                 description="Parking requires full health and no active injuries. Confirming saves your active dinosaur and ends its current life.")
        if self.selected is None:
            count = len(self.rows) if self.species is None else len(self.items)
            return discord.Embed(title=self.species or "Dinosaur Vault", color=color,
                                 description=f"{count} parked dinosaur(s).")
        row = self.selected
        snapshot = json.loads(row["snapshot"])
        card = discord.Embed(title=f"{row['species']} · #{row['id']}", color=color,
                             description="Restore onto a living dinosaur of the same species. Your choice queues the restore.")
        growth = snapshot.get("growth")
        if isinstance(growth, (int, float)):
            card.add_field(name="Growth", value=f"{growth:.0%}")
        female = (snapshot.get("appearance") or {}).get("is_female")
        if isinstance(female, bool):
            card.add_field(name="Sex", value="Female" if female else "Male")
            card.description = "Spawn a living dinosaur of the same species. Restore applies the saved sex automatically."
        vitals = " · ".join(
            f"{key.title()} {stored_vital_percent(snapshot, key)}"
            for key in ("health", "stamina", "hunger", "thirst", "blood", "oxygen")
        )
        card.add_field(name="Stored vitals", value=vitals, inline=False)
        active = [name for name in (snapshot.get("mutations") or {}).get("active", []) if name and name != "None"]
        if active:
            card.add_field(name="Active mutations", value=", ".join(active)[:1024], inline=False)
        pos = snapshot.get("location") or {}
        card.add_field(name="Saved XYZ (cm)", value=" / ".join(str(pos.get(a, "—")) for a in "xyz")
                       if row["has_location"] else "Unavailable", inline=False)
        return card

    async def show(self, interaction, species=None, page=0, selected=None, park=False):
        view = VaultView(self.owner, self.cog, self.rows, species, page, selected, park)
        card = view.card()
        if selected is None or not selected["has_location"]:
            await interaction.response.edit_message(embed=card, view=view, attachments=[])
        else:
            await interaction.response.defer()
            position = json.loads(selected["snapshot"]).get("location")
            preview = await self.cog.gateway_map.preview(position)
            attachments = []
            if preview is not None:
                card.set_image(url=f"attachment://{FILENAME}")
                card.set_footer(text="Gateway basemap by IsleMaps")
                attachments.append(preview)
            await interaction.edit_original_response(embed=card, view=view, attachments=attachments)
        self.stop()

    async def select(self, interaction):
        item = self.items[int(interaction.data["values"][0])]
        if self.species is None:
            await self.show(interaction, item)
        else:
            await self.show(interaction, self.species, self.page, selected=item)

    async def submit(self, interaction, location):
        if self.submitted:
            await interaction.response.send_message("This confirmation was already used.", ephemeral=True)
            return
        self.submitted = True
        await self.cog._parking_request(interaction, True, self.selected["id"] if self.selected else None, location)

    @discord.ui.button(label="Previous", row=1)
    async def previous(self, interaction, button):
        await self.show(interaction, self.species, self.page - 1)

    @discord.ui.button(label="Next", row=1)
    async def next_page(self, interaction, button):
        await self.show(interaction, self.species, self.page + 1)

    @discord.ui.button(label="Back", row=1)
    async def back(self, interaction, button):
        if self.selected is not None or self.parking:
            if self.parking and not self.rows:
                menu = VaultMenu(self.owner, self.cog)
                await interaction.response.edit_message(embed=menu.card(), view=menu, attachments=[])
                self.stop()
            else:
                await self.show(interaction, self.species, self.page)
        else:
            if self.species is not None:
                await self.show(interaction)
            else:
                menu = VaultMenu(self.owner, self.cog)
                await interaction.response.edit_message(embed=menu.card(), view=menu, attachments=[])
                self.stop()

    @discord.ui.button(label="Request Status", row=2)
    async def status(self, interaction, button):
        await self.cog.stored.callback(self.cog, interaction)

    @discord.ui.button(label="Restore Here", style=discord.ButtonStyle.success, row=1)
    async def current(self, interaction, button):
        await self.submit(interaction, "current")

    @discord.ui.button(label="Restore at Saved Location", style=discord.ButtonStyle.primary, row=2)
    async def saved(self, interaction, button):
        await self.submit(interaction, "stored")


class VaultMenu(discord.ui.View):
    def __init__(self, owner, cog):
        super().__init__(timeout=300)
        self.owner = owner
        self.cog = cog

    def card(self):
        return discord.Embed(title="Dinosaur Vault", color=0xB49762)

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner:
            return True
        await interaction.response.send_message("Open Dinosaur Vault to use your own controls.", ephemeral=True)
        return False

    @discord.ui.button(label="Restore Dino", style=discord.ButtonStyle.primary)
    async def restore(self, interaction, button):
        await interaction.response.defer()
        try:
            rows = await vault(await self.cog._repository(), interaction.user.id)
        except Exception:
            await self.cog._fail(interaction)
            return
        view = VaultView(self.owner, self.cog, rows)
        await interaction.edit_original_response(embed=view.card(), view=view, attachments=[])
        self.stop()

    @discord.ui.button(label="Park Active Dino", style=discord.ButtonStyle.danger)
    async def park(self, interaction, button):
        view = VaultView(self.owner, self.cog, [], park=True)
        await interaction.response.edit_message(embed=view.card(), view=view, attachments=[])
        self.stop()

    async def _economy_cog(self, interaction):
        cog = interaction.client.get_cog("IsleEconomyCommands")
        if cog is None:
            await interaction.response.send_message("The Isle economy is temporarily unavailable.", ephemeral=True)
        return cog

    @discord.ui.button(label="Balance", style=discord.ButtonStyle.secondary, row=1)
    async def balance(self, interaction, button):
        cog = await self._economy_cog(interaction)
        if cog is not None:
            await cog.balance.callback(cog, interaction)

    @discord.ui.button(label="Claim Daily", style=discord.ButtonStyle.success, row=1)
    async def daily(self, interaction, button):
        cog = await self._economy_cog(interaction)
        if cog is not None:
            await cog.daily.callback(cog, interaction)

    @discord.ui.button(label="Buy Dino", style=discord.ButtonStyle.primary, row=2)
    async def buy(self, interaction, button):
        cog = await self._economy_cog(interaction)
        if cog is not None:
            await cog.open_store(interaction, self.owner)

    @discord.ui.button(label="Redeem Pass", style=discord.ButtonStyle.success, row=2)
    async def redeem(self, interaction, button):
        cog = await self._economy_cog(interaction)
        if cog is not None:
            await cog.open_redemptions(interaction, self.owner)

