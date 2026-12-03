"""Verified Discord ownership and durable requests for the parking demo."""
import uuid

import aiomysql


async def storage(repo, discord_id):
    return await repo._fetch("""
        SELECT d.id, d.species, JSON_VALUE(d.snapshot, '$.growth') AS growth, d.state
        FROM spryte_parking_demo d
        JOIN spryte_discord_links l ON l.steam_id=d.steam_id
        WHERE l.discord_id=%s AND d.server_id=%s
          AND d.state IN ('capture','parking','parked','restore','restoring','review')
        ORDER BY d.id DESC LIMIT 10
    """, (discord_id, repo.server_id))


async def queue(repo, discord_id, stored_id=None, location="current"):
    key = uuid.uuid4().hex
    async with repo.pool.acquire() as conn, conn.cursor() as cur:
        try:
            if stored_id is None:
                await cur.execute("""
                    INSERT INTO spryte_parking_demo
                        (server_id,steam_id,species,state,request_key,requested_at)
                    SELECT p.server_id,p.steam_id,l.species,'capture',%s,UTC_TIMESTAMP(3)
                    FROM spryte_discord_links k
                    JOIN spryte_v2_players p ON p.steam_id=k.steam_id
                    JOIN spryte_v2_dinosaur_lives l ON l.server_id=p.server_id
                        AND l.steam_id=p.steam_id AND l.ended_at IS NULL
                    JOIN spryte_v2_dinosaur_current c ON c.life_id=l.life_id
                    WHERE k.discord_id=%s AND p.server_id=%s AND p.is_connected=1
                        AND c.is_online=1 AND l.species IS NOT NULL
                        AND c.observed_at >= UTC_TIMESTAMP(3) - INTERVAL 60 SECOND
                    ORDER BY c.observed_at DESC, l.life_id DESC LIMIT 1
                """, (key, discord_id, repo.server_id))
            else:
                await cur.execute("""
                    UPDATE spryte_parking_demo d
                    JOIN spryte_discord_links k ON k.steam_id=d.steam_id
                    SET d.state='restore',d.request_key=%s,d.requested_at=UTC_TIMESTAMP(3),d.restore_location=%s
                    WHERE k.discord_id=%s AND d.server_id=%s AND d.id=%s AND d.state='parked'
                      AND (%s='current' OR JSON_CONTAINS_PATH(d.snapshot,'all','$.location.x','$.location.y','$.location.z')=1)
                """, (key, location, discord_id, repo.server_id, stored_id, location))
        except aiomysql.IntegrityError as exc:
            if exc.args[0] != 1062:
                raise
            return "You already have a request in progress or awaiting staff review."
        if cur.rowcount != 1:
            return "No eligible dinosaur found for your linked account on this server."
        return "Request queued. Run /isle stored to check its status."

async def vault(repo, discord_id):
    return await repo._fetch("""
        SELECT d.id,d.species,d.snapshot,
          JSON_CONTAINS_PATH(d.snapshot,'all','$.location.x','$.location.y','$.location.z') AS has_location
        FROM spryte_parking_demo d JOIN spryte_discord_links l ON l.steam_id=d.steam_id
        WHERE l.discord_id=%s AND d.server_id=%s AND d.state='parked'
        ORDER BY d.species,d.id DESC
    """, (discord_id, repo.server_id))
