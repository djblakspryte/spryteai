import sqlite3
import unittest
from datetime import datetime, timezone

from spryte_isle.db import IsleRepository, PLAYER_SQL
from spryte_isle.steam_web import OPENID, STEAM_ENDPOINT, claimed_steam_id


class ScopedQueries(unittest.IsolatedAsyncioTestCase):
    async def test_link_and_server_scope(self):
        with sqlite3.connect(":memory:") as db:
            db.row_factory = sqlite3.Row
            select = PLAYER_SQL.split("SELECT", 1)[1].split("FROM", 1)[0]
            for alias, table, required in [
                ("p", "players", ["server_id"]),
                ("l", "dinosaur_lives", ["server_id", "steam_id", "ended_at"]),
                ("c", "dinosaur_current", ["life_id"]),
                ("n", "nutrition", ["life_id"]),
            ]:
                columns = [field.rsplit(".", 1)[1].strip() for field in select.split(",")
                           if field.strip().startswith(alias + ".")]
                db.execute(f"CREATE TABLE spryte_v2_{table} ({', '.join(columns + required)})")
            db.executescript("""
                CREATE TABLE spryte_discord_links (discord_id, steam_id);
                INSERT INTO spryte_discord_links VALUES (1, '111'), (2, '222'), (3, '333');
                INSERT INTO spryte_v2_players (server_id, steam_id, player_name)
                VALUES ('one', '111', 'Alice'), ('one', '222', 'Bob'), ('two', '111', 'Other server');
            """)
            repo = IsleRepository(pool=None, server_id="one")

            async def fetch(query, args):
                return [dict(row) for row in db.execute(query.replace("%s", "?"), args)]

            repo._fetch = fetch
            self.assertEqual((await repo.own_player(1))["player_name"], "Alice")
            self.assertEqual((await repo.own_player(2))["player_name"], "Bob")
            self.assertIsNone((await repo.own_player(3))["player_name"])
            self.assertIsNone(await repo.own_player(4))
            db.execute("DELETE FROM spryte_discord_links WHERE discord_id=1")
            self.assertIsNone(await repo.own_player(1))


class SteamAssertionFields(unittest.TestCase):
    def test_callback_is_bound_to_original_request(self):
        callback = "https://example.com/steam/callback"
        claim = "http://steamcommunity.com/openid/id/76561198000000000"
        fields = {
            "openid.ns": OPENID,
            "openid.mode": "id_res",
            "openid.op_endpoint": STEAM_ENDPOINT,
            "openid.claimed_id": claim,
            "openid.identity": claim,
            "openid.return_to": callback + "?state=original",
            "openid.response_nonce": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "nonce",
            "openid.signed": "op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle",
        }
        self.assertEqual(claimed_steam_id(fields, "original", callback), "76561198000000000")
        self.assertIsNone(claimed_steam_id(fields, "another-request", callback))
        fields["openid.signed"] = fields["openid.signed"].replace(",return_to", "")
        self.assertIsNone(claimed_steam_id(fields, "original", callback))
