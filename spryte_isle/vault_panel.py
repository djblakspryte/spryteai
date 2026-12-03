"""Private dinosaur inventory and confirmation views."""
import json
from collections import defaultdict

import discord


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
            self.remove_item(self.park)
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
            options.append(discord.SelectOption(label=label[:100], value=str(i)))
        if options:
            select = discord.ui.Select(options=options, row=0, placeholder="Choose a species" if species is None else "Choose a parked dinosaur")
            select.callback = self.select
            self.add_item(select)
        self.previous.disabled = page == 0
        self.next_page.disabled = start + 25 >= len(self.items)
        self.back.disabled = species is None

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner:
            return True
        await interaction.response.send_message("Open Dinosaur Storage to view your own inventory.", ephemeral=True)
        return False

    def card(self):
        color = 0xB49762
        if self.parking:
            return discord.Embed(title="Park active dinosaur", color=color,
                                 description="Confirm to save and slay the dinosaur you are currently playing.")
        if self.selected is None:
            count = len(self.rows) if self.species is None else len(self.items)
            return discord.Embed(title=self.species or "Dinosaur Storage", color=color,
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
            card.description = "Match both species and sex on the spawn screen before restoring."
        physiology = snapshot.get("physiology") or {}
        vitals = []
        for key in ("health", "stamina", "hunger", "thirst", "blood", "oxygen"):
            amount = physiology.get(key, snapshot.get(key))
            if isinstance(amount, (int, float)):
                vitals.append(f"{key.title()} {amount:.2f}")
        if vitals:
            card.add_field(name="Stored vitals", value=" · ".join(vitals), inline=False)
        active = [name for name in (snapshot.get("mutations") or {}).get("active", []) if name and name != "None"]
        if active:
            card.add_field(name="Active mutations", value=", ".join(active)[:1024], inline=False)
        pos = snapshot.get("location") or {}
        card.add_field(name="Saved XYZ (cm)", value=" / ".join(str(pos.get(a, "—")) for a in "xyz")
                       if row["has_location"] else "Unavailable", inline=False)
        return card

    async def show(self, interaction, species=None, page=0, selected=None, park=False):
        view = VaultView(self.owner, self.cog, self.rows, species, page, selected, park)
        await interaction.response.edit_message(embed=view.card(), view=view)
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
            await self.show(interaction, self.species, self.page)
        else:
            await self.show(interaction)

    @discord.ui.button(label="Park Active Dino", style=discord.ButtonStyle.danger, row=1)
    async def park(self, interaction, button):
        await self.show(interaction, self.species, self.page, park=True)

    @discord.ui.button(label="Restore Here", style=discord.ButtonStyle.success, row=1)
    async def current(self, interaction, button):
        await self.submit(interaction, "current")

    @discord.ui.button(label="Restore at Saved Location", style=discord.ButtonStyle.primary, row=2)
    async def saved(self, interaction, button):
        await self.submit(interaction, "stored")
