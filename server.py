"""Authenticated FastAPI PWA and background scan scheduler."""
import asyncio
import html
import json
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.responses import Response
import requests
from apscheduler.schedulers.asyncio import AsyncIOScheduler

import db
from config import (
    AUTH_TOKEN,
    BASE_RESALE_RUB,
    BASE_WH,
    PORT,
    PUBLIC_IP,
    SCAN_INTERVAL_MIN,
    TARGET_CITY,
    TARGET_SERIES,
    TARGET_VOLTAGE,
)
from ai_export import build_ai_review
from parser import get_runtime, run_scan
from query_miner import seed_queries
from workers import apply_quality_migration, run_maintenance

lock = asyncio.Lock()
scheduler = AsyncIOScheduler()

def authorized(request: Request, token: str | None = None):
    supplied = token or request.query_params.get("token") or request.headers.get("X-Auth-Token") or request.cookies.get("auth_token")
    return bool(AUTH_TOKEN and AUTH_TOKEN not in {"change-me", "change_me"} and
                secrets.compare_digest(supplied or "", AUTH_TOKEN))

def require_auth(request: Request, token: str | None = None):
    if not authorized(request, token):
        raise HTTPException(401, "Authentication required")

async def scan_job():
    if lock.locked():
        return
    async with lock:
        await asyncio.to_thread(run_scan)


async def maintenance_job():
    await asyncio.to_thread(run_maintenance)


def _read_cpu_times():
    with open("/proc/stat", encoding="utf-8") as source:
        values = [int(value) for value in source.readline().split()[1:]]
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    return sum(values), idle


async def _cpu_percent():
    try:
        before_total, before_idle = _read_cpu_times()
        await asyncio.sleep(.1)
        after_total, after_idle = _read_cpu_times()
        delta = after_total - before_total
        return round(100 * (delta - (after_idle - before_idle)) / delta, 1) if delta else 0.0
    except (OSError, ValueError):
        return None


def _memory_telemetry():
    result = {"system_total_mb": None, "system_used_mb": None, "process_rss_mb": None}
    try:
        with open("/proc/meminfo", encoding="utf-8") as source:
            info = {line.split(":", 1)[0]: int(line.split()[1]) for line in source if ":" in line}
        total, available = info.get("MemTotal"), info.get("MemAvailable")
        if total is not None and available is not None:
            result.update({"system_total_mb": round(total / 1024), "system_used_mb": round((total - available) / 1024)})
        with open("/proc/self/status", encoding="utf-8") as source:
            rss = next((int(line.split()[1]) for line in source if line.startswith("VmRSS:")), None)
        result["process_rss_mb"] = round(rss / 1024, 1) if rss is not None else None
    except (OSError, ValueError, StopIteration):
        pass
    return result

@asynccontextmanager
async def lifespan(app):
    db.init_db()
    await asyncio.to_thread(apply_quality_migration)
    seed_queries()
    scheduler.add_job(scan_job, "interval", minutes=SCAN_INTERVAL_MIN, id="scan", max_instances=1, coalesce=True)
    scheduler.add_job(maintenance_job, "interval", minutes=30, id="maintenance", max_instances=1, coalesce=True)
    scheduler.add_job(scan_job, "date", run_date=datetime.now(timezone.utc) + timedelta(seconds=5), id="startup-scan")
    scheduler.add_job(maintenance_job, "date", run_date=datetime.now(timezone.utc) + timedelta(seconds=30),
                      id="startup-maintenance")
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)

app = FastAPI(title="Ebike Hunt", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="./static"), name="static")

@app.middleware("http")
async def protect_http(request: Request, call_next):
    if not authorized(request):
        return JSONResponse({"detail": "Authentication required"}, status_code=401)
    return await call_next(request)

@app.get("/", response_class=HTMLResponse)
async def home(request: Request, token: str | None = None):
    if not authorized(request, token):
        raise HTTPException(401, "Open this page with ?token=AUTH_TOKEN")
    response = HTMLResponse(open("./static/index.html", encoding="utf-8").read())
    if token:
        response.set_cookie("auth_token", token, httponly=True, samesite="strict", secure=request.url.scheme == "https", max_age=60*60*24*30)
        response.headers["Location"] = "/"
        response.status_code = 303
    return response

@app.get("/manifest.json")
async def manifest():
    return JSONResponse({"name":"Ebike Hunt 72V", "short_name":"Ebike Hunt", "start_url":"/", "display":"standalone", "background_color":"#0b1020", "theme_color":"#0b1020", "icons":[{"src":"/static/icon.svg","sizes":"any","type":"image/svg+xml","purpose":"any maskable"}]})

@app.get("/api/items")
async def items(request: Request, tab: str = "all", sort: str = "price"):
    require_auth(request)
    return JSONResponse(db.list_items(tab, sort))

@app.get("/api/counts")
async def counts(request: Request):
    require_auth(request)
    return JSONResponse(db.item_counts())

@app.get("/api/runs")
async def runs(request: Request):
    require_auth(request)
    return JSONResponse(db.recent_runs())


@app.post("/api/export/ai")
async def export_for_ai(request: Request):
    """Download a filtered, contact-redacted review bundle; no model API is called."""
    require_auth(request)
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "Invalid JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "Expected a JSON object")

    tab = payload.get("tab", "all")
    sort = payload.get("sort", "price")
    if not isinstance(tab, str) or tab not in {"all", "imba", "ready_72v", "diy_donor", "hidden"}:
        raise HTTPException(422, "Unsupported screener tab")
    if not isinstance(sort, str) or sort not in {"price", "net", "energy", "date"}:
        raise HTTPException(422, "Unsupported sort mode")
    raw_ids = payload.get("ids")
    if not isinstance(raw_ids, list) or len(raw_ids) > 500:
        raise HTTPException(422, "Expected up to 500 listing IDs")
    try:
        requested_ids = {
            int(value) for value in raw_ids
            if not isinstance(value, bool) and (isinstance(value, int) or str(value).isdigit())
        }
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "Listing IDs must be integers") from exc

    current_rows = db.list_items(tab, sort, limit=500)
    selected = [row for row in current_rows if row["id"] in requested_ids]
    filters = payload.get("filters") if isinstance(payload.get("filters"), dict) else {}
    document = build_ai_review(selected, filters=filters, target={
        "city": TARGET_CITY,
        "voltage_v": TARGET_VOLTAGE,
        "series": TARGET_SERIES,
        "base_wh": BASE_WH,
        "base_resale_rub": BASE_RESALE_RUB,
    })
    return Response(
        content=json.dumps(document, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="ebike-hunt-ai-review.json"'},
    )


@app.get("/api/telemetry")
async def telemetry(request: Request):
    require_auth(request)
    runtime = get_runtime()
    with db.connect() as conn:
        rows = [dict(row) for row in conn.execute("""SELECT page_count,started_at,finished_at FROM runs
                       WHERE finished_at>=datetime('now','-24 hours') AND status IN ('ok','captcha_cooldown')""")]
    elapsed = 24 * 3600
    if rows:
        try:
            starts = [datetime.fromisoformat(row["started_at"]) for row in rows if row.get("started_at")]
            if starts:
                elapsed = max(60, (datetime.now(timezone.utc) - min(starts).astimezone(timezone.utc)).total_seconds())
        except ValueError:
            pass
    pages = sum(int(row.get("page_count") or 0) for row in rows)
    health = db.source_health()
    for source, live in runtime.get("source_health", {}).items():
        health[source] = {**health.get(source, {}), **live}
    return JSONResponse({
        "cpu_percent": await _cpu_percent(),
        **_memory_telemetry(),
        "pages_per_hour": round(pages * 3600 / elapsed, 1),
        "pages_last_24h": pages,
        "scan_interval_min": SCAN_INTERVAL_MIN,
        "active_source": runtime.get("active_source"),
        "active_query": runtime.get("active_query"),
        "scan_running": lock.locked(),
        "target_city": TARGET_CITY,
        "sources": health,
        "query_pool": db.query_pool_size(),
        "top_queries_24h": db.telemetry_queries(5),
        "last_scan_finished_at": runtime.get("last_scan_finished_at"),
    })

@app.post("/api/hide/{item_id}")
async def hide(request: Request, item_id: int):
    require_auth(request)
    if not db.hide_item(item_id):
        raise HTTPException(404, "Item not found")
    return {"ok": True}

@app.post("/api/scan")
async def scan(request: Request):
    require_auth(request)
    if lock.locked():
        return JSONResponse({"ok": False, "message": "Проверка уже выполняется"}, status_code=409)
    asyncio.create_task(scan_job())
    return {"ok": True, "message": "Проверка запущена"}

@app.get("/captcha", response_class=HTMLResponse)
async def captcha(request: Request, token: str | None = None):
    require_auth(request, token)
    # Keep the noVNC document, its proxied assets, and its WebSocket on the same
    # authenticated session. Passing the token in both URLs also supports a
    # direct /captcha?token=... entry before the browser has a session cookie.
    current_token = (token or request.query_params.get("token")
                     or request.headers.get("X-Auth-Token")
                     or request.cookies.get("auth_token"))
    is_https = request.url.scheme == "https"
    ws_path = "captcha/ws"
    if current_token:
        ws_path += "?" + urlencode({"token": current_token})
    no_vnc_params = {"autoconnect": "1", "resize": "scale", "host": request.url.hostname or PUBLIC_IP,
                    "port": str(request.url.port or (443 if is_https else PORT)), "path": ws_path,
                    "encrypt": "1" if is_https else "0"}
    if current_token:
        no_vnc_params["token"] = current_token
    qs = urlencode(no_vnc_params)
    src = html.escape("/captcha/novnc/vnc.html?" + qs, quote=True)
    response = HTMLResponse(f"""<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'><title>Ручная проверка</title>
    <style>body{{margin:0;background:#111827;color:#fff;font:16px sans-serif}}header{{padding:12px}}iframe{{width:100%;height:88vh;border:0}}</style>
    <header>Окно удалённого браузера. Пройдите проверку, затем вернитесь в приложение.</header><iframe src="{src}" allow="clipboard-read; clipboard-write"></iframe>""")
    # A query token must also be available to noVNC's subsequent relative
    # static asset requests, which do not inherit the iframe URL's query.
    if current_token and current_token != request.cookies.get("auth_token"):
        response.set_cookie("auth_token", current_token, httponly=True, samesite="strict",
                            secure=is_https, max_age=60 * 60 * 24 * 30)
    return response

@app.get("/captcha/novnc")
@app.get("/captcha/novnc/{asset:path}")
async def novnc_asset(request: Request, asset: str = "vnc.html"):
    require_auth(request)
    path = asset or "vnc.html"
    if path.startswith("/") or ".." in path.split("/"):
        raise HTTPException(400, "Invalid asset path")
    try:
        upstream = requests.get("http://127.0.0.1:6080/" + path, params=dict(request.query_params), timeout=10)
    except requests.RequestException:
        raise HTTPException(503, "noVNC is unavailable")
    headers = {k: v for k, v in upstream.headers.items() if k.lower() in {"content-type", "cache-control"}}
    return Response(upstream.content, status_code=upstream.status_code, headers=headers)

@app.websocket("/captcha/ws")
async def novnc_socket(websocket: WebSocket):
    supplied = websocket.query_params.get("token") or websocket.cookies.get("auth_token")
    if not (AUTH_TOKEN not in {"change-me", "change_me"} and secrets.compare_digest(supplied or "", AUTH_TOKEN)):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    try:
        from websockets import connect
        async with connect("ws://127.0.0.1:6080/websockify", subprotocols=websocket.scope.get("subprotocols", [])) as upstream:
            async def to_vnc():
                while True:
                    message = await websocket.receive()
                    if message.get("type") == "websocket.disconnect":
                        break
                    payload = message.get("bytes") if message.get("bytes") is not None else message.get("text")
                    if payload is not None:
                        await upstream.send(payload)
            async def from_vnc():
                async for message in upstream:
                    if isinstance(message, bytes):
                        await websocket.send_bytes(message)
                    else:
                        await websocket.send_text(message)
            tasks = [asyncio.create_task(to_vnc()), asyncio.create_task(from_vnc())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
    except (WebSocketDisconnect, Exception):
        try:
            await websocket.close()
        except Exception:
            pass

@app.get("/health")
async def health(request: Request):
    require_auth(request)
    return {"ok": True, "scan_running": lock.locked()}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=PORT)
