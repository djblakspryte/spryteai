import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from discord.ext import commands

from cogs.commands.IsleCommands import IsleCommands, IslePanel, SteamCodeModal

EXTENSION = "cogs.commands.IsleCommands"
GUILD_ID = 123456789012345678


class IsleIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_global_registration_reload_and_unload_without_database(self):
        guild = discord.Object(id=GUILD_ID)
        other_guild = discord.Object(id=GUILD_ID + 1)
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())

        @bot.tree.command(name="pokemon")
        async def pokemon(interaction: discord.Interaction):
            pass

        with patch.dict(os.environ, {"ISLE_DISCORD_GUILD_ID": str(GUILD_ID), "ISLE_LINK_CALLBACK": ""}), patch(
            "spryte_isle.db.IsleRepository.connect", new_callable=AsyncMock
        ) as connect:
            async with bot:
                await bot.load_extension(EXTENSION)
                self.assertEqual({command.name for command in bot.tree.get_commands()}, {"pokemon", "isle"})
                self.assertIsNone(bot.tree.get_command("isle", guild=other_guild))
                self.assertEqual(
                    {command.name for command in bot.tree.get_command("isle").commands},
                    {"link", "confirm", "unlink", "me", "panel", "teleport-test"},
                )
                self.assertEqual(len(bot.persistent_views), 1)
                await bot.reload_extension(EXTENSION)
                self.assertEqual(len(bot.persistent_views), 1)
                self.assertIsNotNone(bot.tree.get_command("isle"))
                self.assertIsNone(bot.tree.get_command("isle", guild=guild))
                await bot.unload_extension(EXTENSION)
                self.assertIsNone(bot.tree.get_command("isle"))
                self.assertEqual(len(bot.persistent_views), 0)
                connect.assert_not_awaited()

    async def test_no_guild_configuration_still_registers_isle(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.none())
        with patch.dict(os.environ, {"ISLE_DISCORD_GUILD_ID": ""}):
            async with bot:
                await bot.load_extension(EXTENSION)
                self.assertIsNotNone(bot.get_cog("isle"))
                self.assertIsNotNone(bot.tree.get_command("isle"))

    async def test_lazy_pool_recovers_after_connection_failure(self):
        cog = IsleCommands(None)
        repo = AsyncMock()
        with patch(
            "spryte_isle.db.IsleRepository.connect", new_callable=AsyncMock,
            side_effect=[OSError("MariaDB unavailable"), repo],
        ) as connect:
            with self.assertRaises(OSError):
                await cog._repository()
            self.assertIs(await cog._repository(), repo)
            self.assertIs(await cog._repository(), repo)
            self.assertEqual(connect.await_count, 2)
            await cog.cog_unload()
            repo.close.assert_awaited_once()

    async def test_me_uses_the_callers_discord_id_and_replies_privately(self):
        with patch.dict(os.environ, {"ISLE_LINK_CALLBACK": "https://example.com/steam/callback"}):
            cog = IsleCommands(None)
        repo = AsyncMock()
        repo.own_player.return_value = None
        interaction = SimpleNamespace(
            guild_id=GUILD_ID, user=SimpleNamespace(id=8123),
            response=AsyncMock(), followup=AsyncMock(),
        )
        with patch.object(cog, "_repository", new=AsyncMock(return_value=repo)):
            await cog.me.callback(cog, interaction)
        repo.own_player.assert_awaited_once_with(8123)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

    async def test_panel_is_public_and_buttons_use_each_callers_account(self):
        with patch.dict(os.environ, {"ISLE_LINK_CALLBACK": "https://example.com/steam/callback"}):
            cog = IsleCommands(None)
        interaction = SimpleNamespace(
            client=SimpleNamespace(get_cog=lambda name: cog),
            user=SimpleNamespace(id=8123), response=AsyncMock(), followup=AsyncMock(),
        )
        await cog.panel.callback(cog, interaction)
        options = interaction.response.send_message.await_args.kwargs
        self.assertFalse(options.get("ephemeral", False))
        panel = options["view"]
        self.assertIsInstance(panel, IslePanel)
        self.assertTrue(panel.is_persistent())
        self.assertTrue(await panel.interaction_check(interaction))
        self.assertEqual(
            {button.label for button in panel.children},
            {"Link Steam", "Enter Code", "My Dinosaur", "Unlink Steam", "Teleport Test"},
        )

        repo = AsyncMock()
        repo.own_player.return_value = None
        with patch.object(cog, "_repository", new=AsyncMock(return_value=repo)):
            await panel.my_dinosaur.callback(interaction)
            other = SimpleNamespace(
                client=interaction.client, user=SimpleNamespace(id=8124),
                response=AsyncMock(), followup=AsyncMock(),
            )
            await panel.my_dinosaur.callback(other)
        self.assertEqual([call.args for call in repo.own_player.await_args_list], [(8123,), (8124,)])
        self.assertTrue(other.followup.send.await_args.kwargs["ephemeral"])
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

        await panel.enter_code.callback(interaction)
        modal = interaction.response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, SteamCodeModal)
        self.assertTrue(await modal.interaction_check(interaction))
        self.assertFalse(await modal.interaction_check(SimpleNamespace(user=SimpleNamespace(id=8124))))
        modal.code.component._value = "0123456789abcdef"
        with patch.object(cog, "_confirm", new_callable=AsyncMock) as confirm:
            await modal.on_submit(interaction)
            confirm.assert_awaited_once_with(interaction, "0123456789abcdef")

    async def test_teleport_button_scopes_request_to_clicker_and_reports_privately(self):
        repo = AsyncMock()
        repo.own_player.return_value = {
            "verified_steam_id": "76561198000000001", "is_connected": True, "is_online": True,
        }
        with patch.dict(os.environ, {"ISLE_TELEPORT_PROBE_DIR": "/probe"}):
            cog = IsleCommands(SimpleNamespace(is_owner=AsyncMock(return_value=True)))
            interaction = SimpleNamespace(
                client=SimpleNamespace(get_cog=lambda name: cog), user=SimpleNamespace(id=8123),
                response=AsyncMock(), followup=AsyncMock(),
            )
            run_probe = AsyncMock(return_value="Probe passed")
            with patch.object(cog, "_repository", new=AsyncMock(return_value=repo)), patch.dict(
                cog._teleport_test.__func__.__globals__, {"run_probe": run_probe},
            ):
                await IslePanel().teleport_test.callback(interaction)
        repo.own_player.assert_awaited_once_with(8123)
        self.assertEqual(run_probe.await_args.args[1], "76561198000000001")
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])

    async def test_teleport_denies_non_owner_before_database_lookup(self):
        cog = IsleCommands(SimpleNamespace(is_owner=AsyncMock(return_value=False)))
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=8124), response=AsyncMock(), followup=AsyncMock(),
        )
        with patch.dict(os.environ, {"ISLE_TELEPORT_PROBE_DIR": "/probe"}), patch.object(
            cog, "_repository", new_callable=AsyncMock,
        ) as repository:
            await cog._teleport_test(interaction)
        repository.assert_not_awaited()
        self.assertIn("restricted", interaction.followup.send.await_args.args[0])
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])
