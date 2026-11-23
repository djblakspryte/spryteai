"""Fixed waypoint requests exchanged with SpryteBridge through a private share."""
import asyncio
import math
import re
import time
import uuid
from pathlib import Path

WINDOW_SECONDS = 30


def _publish(root: Path, steam_id: str, request_id: str) -> None:
    pending = root / f"{steam_id}.request"
    temporary = root / f"{request_id}.tmp"
    try:
        temporary.write_text(f"{request_id} {int(time.time()) + WINDOW_SECONDS} waypoint\n", encoding="ascii")
        temporary.replace(pending)
    finally:
        temporary.unlink(missing_ok=True)


def _result(path: Path, request_id: str) -> str | None:
    try:
        with path.open("r", encoding="ascii") as result:
            fields = result.read(256).split()
    except FileNotFoundError:
        return None
    if not fields or fields[0] != request_id:
        return None
    status = fields[1] if len(fields) > 1 else ""
    messages = {
        "moved": "Unreal accepted the teleport.",
        "rejected": "Unreal rejected the teleport (returned false).",
        "unavailable": "SpryteBridge could not verify a live, server-owned dinosaur and its rotation.",
        "error": "The teleport call raised an error. Check the SpryteBridge log.",
    }
    if status not in messages:
        return "The server returned an unrecognized teleport result. Check that both sides are updated."
    message = messages[status]
    if len(fields) == 5:
        xyz = [float(field) for field in fields[2:]]
        if all(math.isfinite(value) for value in xyz):
            message += "\nActual XYZ (cm): `" + ", ".join(f"{value:.1f}" for value in xyz) + "`"
    return message


async def run_probe(root: Path, steam_id: str) -> str:
    if not re.fullmatch(r"[0-9]{17}", steam_id):
        raise ValueError("Invalid linked Steam ID")
    request_id = uuid.uuid4().hex
    result_path = root / f"{steam_id}.result"
    await asyncio.to_thread(_publish, root, steam_id, request_id)
    try:
        async with asyncio.timeout(WINDOW_SECONDS):
            while True:
                result = await asyncio.to_thread(_result, result_path, request_id)
                if result is not None:
                    return result
                await asyncio.sleep(1)
    except TimeoutError:
        return "SpryteBridge did not return a result within 30 seconds. Stay spawned in and check the shared folder and Bridge log."
