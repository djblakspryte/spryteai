"""Local dashboard: uvicorn spryte_isle.dashboard:app --host 127.0.0.1 --port 8765.
All routes require HTTP Basic. Put behind HTTPS reverse proxy for nonlocal access.
"""
from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from .db import IsleRepository, iso

repo: IsleRepository | None = None
security = HTTPBasic()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global repo
    if not os.getenv("ISLE_DASH_USER") or not os.getenv("ISLE_DASH_PASSWORD"):
        raise RuntimeError("Set ISLE_DASH_USER and ISLE_DASH_PASSWORD; no default credentials")
    repo = await IsleRepository.connect()
    try:
        yield
    finally:
        await repo.close()
        repo = None


app = FastAPI(title="SpryteBridge Dashboard", docs_url=None, redoc_url=None, lifespan=lifespan)


def authenticate(credentials: HTTPBasicCredentials = Depends(security)) -> None:
    name = os.environ["ISLE_DASH_USER"]
    password = os.environ["ISLE_DASH_PASSWORD"]
    if not (hmac.compare_digest(credentials.username.encode(), name.encode()) and
            hmac.compare_digest(credentials.password.encode(), password.encode())):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Invalid credentials", headers={"WWW-Authenticate": "Basic"})


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(authenticate)])
async def index():
    return HTML


@app.get("/api/overview", dependencies=[Depends(authenticate)])
async def overview():
    return iso(await repo.overview())


@app.get("/api/players", dependencies=[Depends(authenticate)])
async def players():
    return iso(await repo.players(100))


@app.get("/api/events", dependencies=[Depends(authenticate)])
async def events():
    return iso(await repo.recent_events(20))


@app.get("/api/positions", dependencies=[Depends(authenticate)])
async def positions(hours: int = 1):
    return iso(await repo.positions(hours, 2000))


HTML = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SpryteBridge • Admin</title><style>
:root{color-scheme:dark;font-family:system-ui,Arial,sans-serif;background:#0e1420;color:#eaf0f8}
body{max-width:1200px;margin:24px auto;padding:0 18px}h1{font-size:25px;margin-bottom:4px}
small,.muted{color:#98abc3}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin:22px 0}
.card,.panel{border:1px solid #344359;background:#182337;border-radius:12px;padding:17px}
.card strong{font-size:29px;display:block;margin-top:8px}.panel{margin:16px 0;overflow:auto}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{text-align:left;padding:10px;border-bottom:1px solid #344359}th{color:#aabdd3}
svg{background:#0d1829;width:100%;height:360px;border-radius:8px}circle{opacity:.65;fill:#61bbff}
button{background:#2f668d;color:white;border:0;border-radius:7px;padding:8px 14px;cursor:pointer}
</style></head><body><h1>SpryteBridge • Admin dashboard</h1>
<small>Server-side read-only MariaDB metrics • UTC timestamps • world coordinates are not a geographic map</small>
<div class="grid"><div class="card">Connected players<strong id="connected">—</strong></div>
<div class="card">Online dinosaurs<strong id="dinos">—</strong></div><div class="card">Last dinosaur sample<small id="sample">—</small></div></div>
<section class="panel"><h2>Live dinosaurs</h2><table><thead><tr><th>Steam ID</th><th>Species</th><th>Growth</th><th>Health</th><th>XYZ (cm)</th><th>Observed UTC</th></tr></thead><tbody id="players"></tbody></table></section>
<section class="panel"><h2>Recent movement (X/Y world projection)</h2><small>Last hour, up to 2,000 samples; no Gateway map calibration applied</small>
<svg viewBox="0 0 1000 360" preserveAspectRatio="none" id="plot" aria-label="World-coordinate movement scatter"></svg></section>
<section class="panel"><h2>Recent events</h2><table><thead><tr><th>Time UTC</th><th>Event</th><th>Steam ID</th></tr></thead><tbody id="events"></tbody></table></section>
<p class="muted" id="status">Refreshing every 15 seconds</p><button onclick="refresh()">Refresh now</button>
<script>
const $=x=>document.getElementById(x);const f=v=>v==null?'—':typeof v==='number'?v.toFixed(2):String(v);
const node=(name,text)=>{const e=document.createElement(name);e.textContent=text;return e};
async function api(p){const r=await fetch(p,{cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return r.json()}
function table(id,rows,cols){const body=$(id);body.replaceChildren();for(const r of rows){const tr=node('tr','');for(const c of cols)tr.append(node('td',f(r[c])));body.append(tr)}}
function plot(rows){const root=$('plot');root.replaceChildren();const pts=rows.filter(p=>Number.isFinite(p.x)&&Number.isFinite(p.y));if(!pts.length)return;
let xs=pts.map(p=>p.x),ys=pts.map(p=>p.y),minx=Math.min(...xs),maxx=Math.max(...xs),miny=Math.min(...ys),maxy=Math.max(...ys);
for(const p of pts){const circle=document.createElementNS('http://www.w3.org/2000/svg','circle');circle.setAttribute('cx',20+960*(p.x-minx)/Math.max(1,maxx-minx));circle.setAttribute('cy',20+320*(1-(p.y-miny)/Math.max(1,maxy-miny)));circle.setAttribute('r','3');root.append(circle)}}
async function refresh(){try{const [o,p,e,xy]=await Promise.all([api('/api/overview'),api('/api/players'),api('/api/events'),api('/api/positions?hours=1')]);
$('connected').textContent=o.connected_players;$('dinos').textContent=o.online_dinosaurs;$('sample').textContent=o.last_dino_sample||'—';
table('players',p,['steam_id','species','growth','health','pos_x','observed_at']);table('events',e,['occurred_at','event_type','steam_id']);plot(xy);$('status').textContent='Updated '+new Date().toLocaleTimeString()}
catch(ex){$('status').textContent='Error: '+ex.message}}
refresh();setInterval(refresh,15000)
</script></body></html>'''
