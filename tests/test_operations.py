import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from operations import EXTENSIONS, PANEL_EXTENSION, POKEMON, Operations


NAV = "cogs.commands.PokeNavCommands"
RAIDS = "cogs.commands.RaidCommands"
WORLD = "cogs.commands.WorldCommands"
TWITCH = "cogs.commands.TwitchCommands"


class OperationsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = SimpleNamespace(
            extensions=dict.fromkeys(EXTENSIONS),
            load_extension=AsyncMock(),
            unload_extension=AsyncMock(),
            reload_extension=AsyncMock(),
        )
        self.operations = Operations(self.bot)

    async def test_reload_cascades_without_restarting_optional_integration(self):
        changed = await self.operations.change_extension(RAIDS, "reload")
        self.assertEqual(changed, ["PokeCordCommands", "PokeNavCommands", "WorldCommands", "RaidCommands"])
        self.bot.reload_extension.assert_any_await(POKEMON)
        self.assertNotIn(TWITCH, [call.args[0] for call in self.bot.reload_extension.await_args_list])

    def test_unload_starts_with_dependents(self):
        plan = self.operations.extension_plan(POKEMON, "unload")
        self.assertEqual(plan[-1], POKEMON)
        self.assertEqual(set(plan[:-1]), {NAV, RAIDS, WORLD})

    async def test_load_starts_with_dependency(self):
        self.bot.extensions = {}
        await self.operations.change_extension(NAV, "load")
        self.assertEqual([call.args[0] for call in self.bot.load_extension.await_args_list], [POKEMON, NAV])

    async def test_operations_cannot_unload_itself(self):
        with self.assertRaises(ValueError):
            await self.operations.change_extension(PANEL_EXTENSION, "unload")
        self.bot.unload_extension.assert_not_awaited()

    async def test_restart_steam_hud_service(self):
        self.bot.isle_web = None
        self.bot.start_isle_web = AsyncMock()
        self.bot.stop_isle_web = AsyncMock()
        await self.operations.change_service("isle", "restart")
        self.bot.stop_isle_web.assert_awaited_once()
        self.bot.start_isle_web.assert_awaited_once()
