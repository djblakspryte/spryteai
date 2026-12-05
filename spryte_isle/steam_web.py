"""Steam OpenID callbacks and authenticated SpryteHUD telemetry."""
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

import aiohttp
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

from .linking import LinkRepository, callback_url
from .db import IsleRepository
from .hud_auth import router as hud_router
from .hud_heatmap import router as hud_heatmap_router

STEAM_ENDPOINT = "https://steamcommunity.com/openid/login"
OPENID = "http://specs.openid.net/auth/2.0"
SELECT_ID = OPENID + "/identifier_select"
STATE = re.compile(r"[A-Za-z0-9_-]{43}")
CLAIM = re.compile(r"https?://steamcommunity\.com/openid/id/([0-9]{17})")


def steam_login_url(state: str, callback: str | None = None) -> str:
    callback = callback or callback_url()
    return STEAM_ENDPOINT + "?" + urlencode({
        "openid.ns": OPENID, "openid.mode": "checkid_setup",
        "openid.claimed_id": SELECT_ID, "openid.identity": SELECT_ID,
        "openid.return_to": callback + "?state=" + state,
        "openid.realm": "https://" + urlsplit(callback).netloc + "/",
    })


def claimed_steam_id(fields: dict[str, str], state: str, callback: str) -> str | None:
    claimed = fields.get("openid.claimed_id", "")
    match = CLAIM.fullmatch(claimed)
    signed = set(fields.get("openid.signed", "").split(","))
    required = {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce", "assoc_handle"}
    if not (match and required <= signed and fields.get("openid.identity") == claimed
            and fields.get("openid.ns") == OPENID and fields.get("openid.mode") == "id_res"
            and fields.get("openid.op_endpoint") == STEAM_ENDPOINT
            and fields.get("openid.return_to") == callback + "?state=" + state):
        return None
    try:
        nonce_time = datetime.strptime(fields["openid.response_nonce"][:20], "%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, KeyError):
        return None
    age = (datetime.now(timezone.utc) - nonce_time.replace(tzinfo=timezone.utc)).total_seconds()
    return match[1] if -60 <= age <= 600 else None


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.callback = callback_url()
    links = await LinkRepository.connect_web()
    app.state.links = links
    app.state.hud_callback = app.state.callback.removesuffix("/steam/callback") + "/hud/auth/steam"
    app.state.hud_repo = IsleRepository(
        pool=links.pool, server_id=os.getenv("ISLE_SERVER_ID") or "sprytehaven"
    )
    app.state.hud_pending = {}
    app.state.hud_codes = {}
    app.state.hud_sessions = {}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as session:
            app.state.http = session
            yield
    finally:
        links.pool.close()
        await links.pool.wait_closed()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(hud_router)
app.include_router(hud_heatmap_router)


def reply(message: str, status: int = 200) -> PlainTextResponse:
    return PlainTextResponse(message, status_code=status, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    })


@app.get("/steam/start")
async def steam_start(request: Request):
    states = request.query_params.getlist("state")
    if len(states) != 1 or not STATE.fullmatch(states[0]):
        return reply("Invalid link. Open /isle link in Discord to start again.", 400)
    return RedirectResponse(steam_login_url(states[0]), headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
    })


@app.get("/steam/callback")
async def steam_callback(request: Request):
    pairs = request.query_params.multi_items()
    params = dict(pairs)
    state = params.get("state", "")
    if len(params) != len(pairs) or not STATE.fullmatch(state):
        return reply("Invalid link. Open /isle link in Discord to start again.", 400)
    fields = {key: value for key, value in pairs if key.startswith("openid.")}
    steam_id = claimed_steam_id(fields, state, request.app.state.callback)
    if steam_id is None:
        return reply("Steam sign-in could not be verified. Start again in Discord.", 400)
    fields["openid.mode"] = "check_authentication"
    try:
        async with request.app.state.http.post(STEAM_ENDPOINT, data=fields, allow_redirects=False) as response:
            if response.status != 200:
                return reply("Steam verification is unavailable. Try again shortly.", 502)
            valid = await response.text()
    except (aiohttp.ClientError, TimeoutError):
        return reply("Steam verification is unavailable. Try again shortly.", 502)
    if "is_valid:true" not in valid.splitlines():
        return reply("Steam sign-in could not be verified. Start again in Discord.", 400)
    code = await request.app.state.links.verify_steam(state, steam_id)
    if code is None:
        return reply("That link has expired or already been used. Start again in Discord.", 400)
    return reply(f"Steam account {steam_id} verified. Enter this code in Discord using /isle confirm. "
                 f"Keep it private.\n\n{code}\n")
