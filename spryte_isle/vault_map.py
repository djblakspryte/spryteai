"""Gateway previews using the same IsleMaps projection as SpryteHUD."""
import asyncio
import io
import logging
import math

import aiohttp
import discord
from PIL import Image, ImageDraw, UnidentifiedImageError

SOURCE = "https://www.islemaps.com/map/map-light.png"
FILENAME = "gateway-saved-location.png"
SIZE = 480
MAX_BYTES = 8 * 1024 * 1024
log = logging.getLogger(__name__)


def project(position):
    try:
        # Same swapped raw Unreal axis order used by this server in SpryteHUD.
        x, y = float(position["x"]), float(position["y"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    u, v = (x / 1000 + 560) / 1234, (y / 1000 + 618) / 1234
    if math.isfinite(u) and math.isfinite(v) and 0 <= u <= 1 and 0 <= v <= 1:
        return round(u * (SIZE - 1)), round(v * (SIZE - 1))
    return None


def load_basemap(data):
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG" or image.size != (2500, 2500):
            raise ValueError("Unexpected IsleMaps basemap format or dimensions")
        return image.convert("RGB").resize((SIZE, SIZE), Image.Resampling.LANCZOS)


def draw_pin(basemap, point):
    image = basemap.copy()
    x, y = point
    draw = ImageDraw.Draw(image)
    draw.ellipse((x - 10, y - 10, x + 10, y + 10), fill="#101411", outline="#fff7df", width=2)
    draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill="#eac187")
    result = io.BytesIO()
    image.save(result, format="PNG")
    result.seek(0)
    return result


class GatewayMap:
    def __init__(self):
        self.basemap = None
        self.lock = asyncio.Lock()
        self.retry_after = 0.0

    async def preview(self, position):
        point = project(position)
        if point is None:
            return None
        loop = asyncio.get_running_loop()
        async with self.lock:
            if self.basemap is None:
                if loop.time() < self.retry_after:
                    return None
                try:
                    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
                        async with session.get(SOURCE) as response:
                            response.raise_for_status()
                            data = bytearray()
                            async for chunk in response.content.iter_chunked(65536):
                                data.extend(chunk)
                                if len(data) > MAX_BYTES:
                                    raise ValueError("IsleMaps download exceeds limit")
                    self.basemap = await asyncio.to_thread(load_basemap, data)
                except (aiohttp.ClientError, TimeoutError, OSError, ValueError, UnidentifiedImageError) as exc:
                    self.retry_after = loop.time() + 60
                    log.info("Gateway map preview unavailable: %s", exc)
                    return None
        return discord.File(await asyncio.to_thread(draw_pin, self.basemap, point), filename=FILENAME)
