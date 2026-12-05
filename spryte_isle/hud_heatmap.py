"""Steam-authenticated, delayed Gateway activity aggregates."""
import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request

from .hud_auth import bearer_key, response

router = APIRouter()
log = logging.getLogger(__name__)
CELL_COUNT = 25
BUCKET_SECONDS = 15
DELAY_MINUTES = 0.5
WINDOW_MINUTES = 30
MIN_PLAYERS = 2

# Match the SpryteHaven HUD projection with Swap live map X / Y enabled.
QUERY = f"""
WITH visits AS (
    SELECT FLOOR((p.x + 560000) * {CELL_COUNT} / 1234000) AS col,
           FLOOR((p.y + 618000) * {CELL_COUNT} / 1234000) AS grid_row,
           l.steam_id, p.life_id, MAX(p.observed_at) AS last_visit
    FROM spryte_v2_positions AS p
    JOIN spryte_v2_dinosaur_lives AS l ON l.life_id = p.life_id
    WHERE l.server_id = %s
      AND p.observed_at >= %s AND p.observed_at < %s
      AND p.x >= -560000 AND p.x < 674000
      AND p.y >= -618000 AND p.y < 616000
    GROUP BY col, grid_row, l.steam_id, p.life_id
),
weighted_visits AS (
    SELECT col, grid_row, steam_id,
           CASE (
               SELECT CASE WHEN h.weight >= 3000 THEN 2 WHEN h.weight >= 1000 THEN 1 ELSE 0 END
               FROM spryte_v2_vitals_history AS h
               WHERE h.life_id = visits.life_id AND h.observed_at <= visits.last_visit
                 AND h.observed_at >= visits.last_visit - INTERVAL 5 MINUTE
                 AND h.weight IS NOT NULL
               ORDER BY h.observed_at DESC LIMIT 1
           ) WHEN 2 THEN 1.5 WHEN 1 THEN 1.25 ELSE 1.0 END AS size_weight
    FROM visits
),
players_by_cell AS (
    SELECT col, grid_row, steam_id, MAX(size_weight) AS size_weight
    FROM weighted_visits
    GROUP BY col, grid_row, steam_id
)
SELECT col, grid_row, COUNT(*) AS players, SUM(size_weight) AS weighted_total
FROM players_by_cell
GROUP BY col, grid_row
HAVING COUNT(*) >= %s
"""


def activity_level(players: int, weighted_total: float) -> int:
    # More distinct visitors increase intensity beyond their individual weights.
    score = weighted_total + max(0, players - MIN_PLAYERS) * 0.35
    if score >= 12:
        return 3
    return 2 if score >= 3 else 1


@router.get("/hud/v1/heatmap")
async def heatmap(request: Request):
    state = request.app.state
    session = state.hud_sessions.get(bearer_key(request))
    if session is None or session[0] <= time.monotonic():
        return response({"error": "Sign in again."}, 401)

    bucket = int(time.time()) // BUCKET_SECONDS * BUCKET_SECONDS
    if not hasattr(state, "hud_heatmap_lock"):
        state.hud_heatmap_lock = asyncio.Lock()

    async with state.hud_heatmap_lock:
        cached = getattr(state, "hud_heatmap_cache", None)
        if cached is not None and cached[0] == bucket:
            return response(cached[1])

        end = datetime.fromtimestamp(bucket, timezone.utc).replace(tzinfo=None) - timedelta(minutes=DELAY_MINUTES)
        start = end - timedelta(minutes=WINDOW_MINUTES)
        repo = state.hud_repo
        try:
            rows = await asyncio.wait_for(
                repo._fetch(QUERY, (repo.server_id, start, end, MIN_PLAYERS)),
                timeout=6,
            )
        except Exception:
            log.exception("Could not read Gateway activity aggregates")
            return response({"error": "Activity heat map unavailable."}, 503)

        cells = [
            {"col": int(row["col"]), "row": int(row["grid_row"]),
             "level": activity_level(int(row["players"]), float(row["weighted_total"]))}
            for row in rows
        ]
        payload = {"grid_size": CELL_COUNT, "cells": cells}
        state.hud_heatmap_cache = bucket, payload
        return response(payload)
