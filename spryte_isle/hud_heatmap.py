"""Steam-authenticated, delayed Gateway activity aggregates."""
import asyncio
import logging
from collections import defaultdict
from math import hypot
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request

from .hud_auth import bearer_key, response

router = APIRouter()
log = logging.getLogger(__name__)
CELL_COUNT = 25
BUCKET_SECONDS = 15
VISIT_SLICE_SECONDS = 30
DELAY_MINUTES = 0.5
WINDOW_MINUTES = 2
MIN_PLAYERS = 2

# Match the SpryteHaven HUD projection with Swap live map X / Y enabled.
PROXIMITY_CM = 15_000
MAX_SEGMENT_CM = 40_000
ROUNDING_CM = 5_000
RADIUS_CM = 16_000
MAP_WIDTH_CM = 1_234_000

QUERY = f"""
WITH samples AS (
    SELECT p.life_id, p.observed_at, p.x, p.y, l.steam_id,
           FLOOR(TIMESTAMPDIFF(SECOND, '1970-01-01', p.observed_at) / {VISIT_SLICE_SECONDS}) AS visit_slice
    FROM spryte_v2_positions AS p
    JOIN spryte_v2_dinosaur_lives AS l ON l.life_id = p.life_id
    WHERE l.server_id = %s
      AND p.observed_at >= %s AND p.observed_at < %s
      AND p.x >= -560000 AND p.x < 674000
      AND p.y >= -618000 AND p.y < 616000
),
ranked AS (
    SELECT samples.*, ROW_NUMBER() OVER (
        PARTITION BY steam_id, visit_slice ORDER BY observed_at DESC, life_id DESC
    ) AS sample_rank
    FROM samples
)
SELECT steam_id, visit_slice, x, y,
       (SELECT h.weight FROM spryte_v2_vitals_history AS h
        WHERE h.life_id = r.life_id AND h.observed_at <= r.observed_at
          AND h.observed_at >= r.observed_at - INTERVAL 5 MINUTE AND h.weight IS NOT NULL
        ORDER BY h.observed_at DESC LIMIT 1) AS weight
FROM ranked AS r
WHERE sample_rank = 1
ORDER BY visit_slice
"""


def activity_level(players: int, weighted_total: float) -> int:
    # More distinct visitors increase intensity beyond their individual weights.
    score = weighted_total + max(0, players - MIN_PLAYERS) * 0.35
    if score >= 12:
        return 3
    return 2 if score >= 3 else 1


def activity_payload(rows):
    slices = defaultdict(list)
    for row in rows:
        slices[int(row["visit_slice"])].append(row)

    def unit_point(x, y):
        x = round(x / ROUNDING_CM) * ROUNDING_CM
        y = round(y / ROUNDING_CM) * ROUNDING_CM
        return (
            round(max(0, min(1, (x + 560_000) / MAP_WIDTH_CM)), 5),
            round(max(0, min(1, (y + 618_000) / MAP_WIDTH_CM)), 5),
        )

    hotspots = {}
    bands = {}
    previous = []
    previous_slice = None
    for slice_id, samples in sorted(slices.items()):
        clusters = []
        remaining = set(range(len(samples)))
        while remaining:
            first = min(remaining)
            remaining.remove(first)
            members = [first]
            for index in members:
                member = samples[index]
                neighbors = [
                    other for other in sorted(remaining)
                    if hypot(samples[other]["x"] - member["x"], samples[other]["y"] - member["y"])
                    <= PROXIMITY_CM
                ]
                remaining.difference_update(neighbors)
                members.extend(neighbors)
            if len(members) < MIN_PLAYERS:
                continue

            group = [samples[index] for index in members]
            count = len(group)
            x = sum(member["x"] for member in group) / count
            y = sum(member["y"] for member in group) / count
            ids = {member["steam_id"] for member in group}
            weight = sum(1.5 if (member["weight"] or 0) >= 3000 else
                         1.25 if (member["weight"] or 0) >= 1000 else 1 for member in group)
            level = activity_level(count, weight)
            point = unit_point(x, y)
            hotspots[point] = max(hotspots.get(point, 0), level)

            if previous_slice == slice_id - 1:
                for old_x, old_y, old_ids, old_level in previous:
                    if len(ids & old_ids) < MIN_PLAYERS or hypot(x - old_x, y - old_y) > MAX_SEGMENT_CM:
                        continue
                    old_point = unit_point(old_x, old_y)
                    if old_point != point:
                        band = tuple(sorted((old_point, point)))
                        bands[band] = max(bands.get(band, 0), min(level, old_level))
            clusters.append((x, y, ids, level))

        previous = clusters
        previous_slice = slice_id

    # Keep coarse cells available to clients that predate proximity rendering.
    cells = {}
    for (u, v), level in hotspots.items():
        cell = (min(CELL_COUNT - 1, int(u * CELL_COUNT)), min(CELL_COUNT - 1, int(v * CELL_COUNT)))
        cells[cell] = max(cells.get(cell, 0), level)
    return {
        "grid_size": CELL_COUNT,
        "cells": [{"col": col, "row": row, "level": level} for (col, row), level in sorted(cells.items())],
        "hotspots": [{"u": u, "v": v, "level": level} for (u, v), level in sorted(hotspots.items())],
        "bands": [{"u": a[0], "v": a[1], "to_u": b[0], "to_v": b[1], "level": level}
                  for (a, b), level in sorted(bands.items())],
        "radius": RADIUS_CM / MAP_WIDTH_CM,
    }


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
                repo._fetch(QUERY, (repo.server_id, start, end)),
                timeout=6,
            )
        except Exception:
            log.exception("Could not read Gateway activity aggregates")
            return response({"error": "Activity heat map unavailable."}, 503)

        payload = activity_payload(rows)
        state.hud_heatmap_cache = bucket, payload
        return response(payload)
