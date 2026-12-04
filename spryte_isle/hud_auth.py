"""Steam browser sign-in and player-scoped telemetry for SpryteHUD."""
import hashlib
import re
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import aiohttp
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

router = APIRouter()
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
LOGIN_SECONDS = 300
SESSION_SECONDS = 7 * 24 * 3600


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def response(data, status=200):
    return JSONResponse(data, status_code=status, headers=HEADERS)


def remove_expired(records):
    now = time.monotonic()
    for key, entry in list(records.items()):
        if entry[0] <= now:
            del records[key]


class StartRequest(BaseModel):
    port: int = Field(ge=1024, le=65535, strict=True)
    challenge: str = Field(pattern=r"^[a-f0-9]{64}$")


class ExchangeRequest(BaseModel):
    state: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    verifier: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


@router.post("/hud/auth/start")
async def start(body: StartRequest, request: Request):
    from .steam_web import steam_login_url

    server = request.app.state
    pending = server.hud_pending
    remove_expired(pending)
    if len(pending) >= 500:
        return response({"error": "Sign-in is busy. Try again shortly."}, 429)
    state = secrets.token_urlsafe(32)
    pending[state] = (time.monotonic() + LOGIN_SECONDS, body.port, body.challenge)
    return response({
        "state": state,
        "url": steam_login_url(state, server.hud_callback),
    })


@router.get("/hud/auth/steam")
async def steam_callback(request: Request):
    from .steam_web import STEAM_ENDPOINT, claimed_steam_id, reply

    pairs = request.query_params.multi_items()
    params = dict(pairs)
    state = params.get("state", "")
    server = request.app.state
    pending = server.hud_pending
    remove_expired(pending)
    entry = pending.get(state)
    if len(params) != len(pairs) or not TOKEN.fullmatch(state) or not entry:
        return reply("Sign-in expired. Start again in SpryteHUD.", 400)
    fields = {key: value for key, value in pairs if key.startswith("openid.")}
    steam_id = claimed_steam_id(fields, state, server.hud_callback)
    if steam_id is None:
        return reply("Steam sign-in could not be verified.", 400)
    fields["openid.mode"] = "check_authentication"
    try:
        async with server.http.post(STEAM_ENDPOINT, data=fields, allow_redirects=False) as verification:
            if verification.status != 200:
                return reply("Steam verification is temporarily unavailable.", 502)
            valid = await verification.text()
    except (aiohttp.ClientError, TimeoutError):
        return reply("Steam verification is temporarily unavailable.", 502)
    if "is_valid:true" not in valid.splitlines():
        return reply("Steam sign-in could not be verified.", 400)
    if pending.pop(state, None) != entry or entry[0] <= time.monotonic():
        return reply("Sign-in expired. Start again in SpryteHUD.", 400)
    code = secrets.token_urlsafe(32)
    _, port, challenge = entry
    remove_expired(server.hud_codes)
    if len(server.hud_codes) >= 500:
        return reply("Sign-in is busy. Try again shortly.", 429)
    server.hud_codes[state] = (time.monotonic() + 60, token_hash(code), challenge, steam_id)
    callback = f"http://127.0.0.1:{port}/callback?" + urlencode({"state": state, "code": code})
    return RedirectResponse(callback, status_code=303, headers=HEADERS)


@router.post("/hud/auth/exchange")
async def exchange(body: ExchangeRequest, request: Request):
    server = request.app.state
    remove_expired(server.hud_codes)
    entry = server.hud_codes.get(body.state)
    if not entry or not secrets.compare_digest(entry[1], token_hash(body.code)) or not secrets.compare_digest(
        entry[2], token_hash(body.verifier)
    ):
        return response({"error": "Invalid or expired sign-in."}, 401)
    remove_expired(server.hud_sessions)
    if len(server.hud_sessions) >= 2000:
        return response({"error": "Sign-in is busy. Try again shortly."}, 429)
    del server.hud_codes[body.state]
    token = secrets.token_urlsafe(32)
    server.hud_sessions[token_hash(token)] = (time.monotonic() + SESSION_SECONDS, entry[3])
    return response({"access_token": token})


def bearer_key(request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token_hash(token) if scheme.lower() == "bearer" and TOKEN.fullmatch(token) else None


@router.post("/hud/auth/logout")
async def logout(request: Request):
    request.app.state.hud_sessions.pop(bearer_key(request), None)
    return response({"ok": True})


def player_payload(row, server_id):
    payload = {"online": False, "server_id": server_id}
    if not row or not row["is_connected"] or not row["is_online"] or not row["observed_at"]:
        return payload
    observed = row["observed_at"]
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=timezone.utc)
    age = max(0, (datetime.now(timezone.utc) - observed).total_seconds())
    if age > 60:
        return payload
    stats = {key: row.get(key) for key in (
        "health", "max_health", "stamina", "max_stamina", "hunger",
        "max_hunger", "thirst", "max_thirst", "blood", "max_blood", "oxygen", "max_oxygen",
    )}
    if row.get("speed") is not None:
        stats["speed"] = row["speed"] / 100
    payload.update(
        online=True, species=row["species"], growth=row["growth"],
        age_seconds=age, stats=stats,
        position={axis: row.get(f"pos_{axis}") for axis in ("x", "y", "z")},
        nutrition={key: row.get(key) for key in ("protein", "lipid", "carbohydrate")},
    )
    return payload


@router.get("/hud/v1/me")
async def me(request: Request):
    server = request.app.state
    key = bearer_key(request)
    entry = server.hud_sessions.get(key)
    if not entry or entry[0] <= time.monotonic():
        server.hud_sessions.pop(key, None)
        return response({"error": "Sign in again."}, 401)
    repo = server.hud_repo
    row = await repo.player(entry[1])
    return response(player_payload(row, repo.server_id))
