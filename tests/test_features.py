import ast
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from features import FEATURES, enabled_features, load_feature_extensions


class FeatureTests(unittest.IsolatedAsyncioTestCase):
    def test_default_manifest_covers_existing_extensions(self):
        root = Path(__file__).resolve().parents[1]
        discovered = set()
        for path in (root / "cogs").rglob("*.py"):
            syntax = ast.parse(path.read_text(encoding="utf-8"))
            if any(isinstance(node, ast.AsyncFunctionDef) and node.name == "setup" for node in syntax.body):
                discovered.add(".".join(path.relative_to(root).with_suffix("").parts))

        extensions = [extension for feature in enabled_features({}) for extension in FEATURES[feature].extensions]
        self.assertCountEqual(extensions, discovered)
        positions = enabled_features({})
        self.assertLess(positions.index("pokemon"), positions.index("raids"))

    async def test_disabled_features_do_not_load(self):
        bot = AsyncMock()
        with self.assertLogs("features", level="WARNING"):
            selected = enabled_features({"pokemon": False, "isle": False})
        await load_feature_extensions(bot, selected)
        loaded = {call.args[0] for call in bot.load_extension.await_args_list}
        for feature in ("pokemon", "raids", "isle"):
            self.assertTrue(loaded.isdisjoint(FEATURES[feature].extensions))
        self.assertTrue(set(FEATURES["core"].extensions) <= loaded)

    def test_rejects_invalid_feature_config(self):
        for config in ({"isle": "false"}, {"islee": False}, {"core": False}, None):
            with self.subTest(config=config), self.assertRaises(ValueError):
                enabled_features(config)
