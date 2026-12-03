"""Explicit player-owned telemetry snapshots, independent of live-row cleanup."""

import aiomysql


async def store_snapshot(repo, discord_id: int) -> str:
    async with repo.pool.acquire() as connection, connection.cursor() as cursor:
        try:
            await cursor.execute("""
                INSERT INTO spryte_dinosaur_snapshots
                    (server_id, steam_id, life_id, species, growth, observed_at, telemetry_json)
                SELECT c.server_id, c.steam_id, c.life_id, l.species, c.growth,
                       c.observed_at,
                       COALESCE(c.source_telemetry_json, JSON_OBJECT(
                           'species', l.species, 'growth', c.growth,
                           'health', c.health, 'max_health', c.max_health,
                           'stamina', c.stamina, 'max_stamina', c.max_stamina,
                           'hunger', c.hunger, 'max_hunger', c.max_hunger,
                           'thirst', c.thirst, 'max_thirst', c.max_thirst,
                           'blood', c.blood, 'max_blood', c.max_blood,
                           'oxygen', c.oxygen, 'max_oxygen', c.max_oxygen,
                           'weight', c.weight,
                           'position', JSON_OBJECT('x', c.pos_x, 'y', c.pos_y, 'z', c.pos_z),
                           'nutrients', JSON_OBJECT(
                               'protein', n.protein, 'lipids', n.lipid, 'carbs', n.carbohydrate
                           )
                       ))
                FROM spryte_discord_links AS link
                JOIN spryte_v2_players AS p ON p.steam_id=link.steam_id
                JOIN spryte_v2_dinosaur_lives AS l
                  ON l.server_id=p.server_id AND l.steam_id=p.steam_id
                JOIN spryte_v2_dinosaur_current AS c
                  ON c.life_id=l.life_id AND c.server_id=l.server_id AND c.steam_id=l.steam_id
                LEFT JOIN spryte_v2_nutrition AS n ON n.life_id=c.life_id
                WHERE link.discord_id=%s AND p.server_id=%s
                  AND p.is_connected=1 AND c.is_online=1 AND l.ended_at IS NULL
                  AND c.observed_at >= UTC_TIMESTAMP(3) - INTERVAL 60 SECOND
                  AND l.species IS NOT NULL AND c.growth IS NOT NULL
                ORDER BY l.spawned_at DESC, l.life_id DESC LIMIT 1
            """, (discord_id, repo.server_id))
        except aiomysql.IntegrityError as exc:
            if exc.args[0] != 1062:
                raise
            return "You already captured a snapshot of this dinosaur life."
        if cursor.rowcount == 0:
            return "No active dinosaur with species and growth updated in the last 60 seconds was found for your linked Steam account."
    return "Dinosaur snapshot captured. Your in-game dinosaur is still active. Restore is not available yet."


async def list_snapshots(repo, discord_id: int):
    return await repo._fetch("""
        SELECT s.life_id, s.species, s.growth, s.stored_at
        FROM spryte_dinosaur_snapshots AS s
        JOIN spryte_discord_links AS link ON link.steam_id=s.steam_id
        WHERE link.discord_id=%s AND s.server_id=%s
        ORDER BY s.stored_at DESC, s.life_id DESC LIMIT 10
    """, (discord_id, repo.server_id))
