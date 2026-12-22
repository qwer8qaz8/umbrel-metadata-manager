import asyncio
import os
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
import httpx

from app.config import ConfigManager
from app.library import apply_metadata, probe_streams, scan_library
from app.organizer import organize_drop_folder, scan_drop_folder
from app.providers import search_all

cfg_manager = ConfigManager()
STATIC_DIR = Path(__file__).parent / "static"
RECENT_MOVES: deque[dict] = deque(maxlen=50)


async def _trigger_jellyfin_refresh(url: str, api_key: str) -> None:
    if not url or not api_key:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(
                f"{url.rstrip('/')}/Library/Refresh",
                headers={"Authorization": f'MediaBrowser Token="{api_key}"'},
            )
    except Exception:
        pass


async def _is_discvault_busy(url: str) -> bool:
    if not url:
        return False
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(f"{url.rstrip('/')}/api/status")
            state = (r.json() or {}).get("state", "")
            return state in ("detecting", "ripping", "encoding", "syncing")
    except Exception:
        return False


async def _drop_watcher_loop() -> None:
    while True:
        try:
            s = cfg_manager.settings
            if s.auto_organize and not await _is_discvault_busy(s.discvault_url):
                moves = organize_drop_folder(s.drop_dir, s.media_dir)
                if moves:
                    RECENT_MOVES.extendleft(reversed(moves))
                    await _trigger_jellyfin_refresh(s.jellyfin_url, s.jellyfin_api_key)
        except Exception:
            pass
        await asyncio.sleep(15)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    os.umask(0)
    task = asyncio.create_task(_drop_watcher_loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="Umbrel Metadata Manager", version="1.1.0", lifespan=lifespan)


@app.get("/", response_class=HTMLResponse)
async def index():
    return (STATIC_DIR / "index.html").read_text(encoding="utf-8")


@app.get("/api/library")
async def api_library():
    s = cfg_manager.settings
    return {"media_dir": s.media_dir, "items": scan_library(s.media_dir)}


@app.get("/api/probe")
async def api_probe(item_id: str):
    s = cfg_manager.settings
    root = Path(s.media_dir).resolve()
    target = (root / item_id).resolve()
    if not str(target).startswith(str(root)) or not target.is_dir():
        raise HTTPException(status_code=404, detail="Item not found")
    files = sorted(f for f in target.iterdir() if f.is_file() and f.suffix.lower() in {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".mp3", ".flac", ".m4a"})
    if not files:
        return {"streams": {}}
    return {"file": files[0].name, "streams": probe_streams(files[0])}


@app.get("/api/search")
async def api_search(q: str, media_type: str = "movie"):
    s = cfg_manager.settings
    return {"results": await search_all(q, media_type, s.tmdb_api_key)}


@app.post("/api/apply")
async def api_apply(payload: dict):
    s = cfg_manager.settings
    try:
        res = await apply_metadata(
            media_dir=s.media_dir,
            item_id=payload["item_id"],
            title=payload["title"],
            year=payload.get("year", ""),
            overview=payload.get("overview", ""),
            artist=payload.get("artist", ""),
            poster_url=payload.get("poster_url", ""),
            source=payload.get("source", ""),
            source_id=payload.get("source_id", ""),
            rename_folder=bool(payload.get("rename_folder", True)),
        )
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/drop")
async def api_drop_status():
    s = cfg_manager.settings
    return {
        "drop_dir": s.drop_dir,
        "auto_organize": s.auto_organize,
        "pending": scan_drop_folder(s.drop_dir),
        "recent_moves": list(RECENT_MOVES),
    }


@app.post("/api/drop/organize")
async def api_drop_organize():
    s = cfg_manager.settings
    moves = organize_drop_folder(s.drop_dir, s.media_dir)
    if moves:
        RECENT_MOVES.extendleft(reversed(moves))
        await _trigger_jellyfin_refresh(s.jellyfin_url, s.jellyfin_api_key)
    return {"ok": True, "moved": len(moves), "moves": moves}


@app.get("/api/settings")
async def api_get_settings():
    s = cfg_manager.settings
    return {
        "media_dir": s.media_dir,
        "drop_dir": s.drop_dir,
        "auto_organize": s.auto_organize,
        "discvault_url": s.discvault_url,
        "jellyfin_url": s.jellyfin_url,
        "jellyfin_api_key_set": bool(s.jellyfin_api_key),
        "tmdb_api_key_set": bool(s.tmdb_api_key),
    }


@app.post("/api/settings")
async def api_update_settings(payload: dict):
    s = cfg_manager.save(payload)
    return {
        "ok": True,
        "media_dir": s.media_dir,
        "drop_dir": s.drop_dir,
        "auto_organize": s.auto_organize,
        "discvault_url": s.discvault_url,
        "jellyfin_url": s.jellyfin_url,
    }


@app.get("/api/discvault")
async def api_discvault_status():
    s = cfg_manager.settings
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(f"{s.discvault_url.rstrip('/')}/api/status")
            return r.json()
    except Exception as e:
        return {"reachable": False, "error": str(e)}


@app.post("/api/jellyfin/refresh")
async def api_jellyfin_refresh():
    s = cfg_manager.settings
    if not s.jellyfin_api_key:
        raise HTTPException(status_code=400, detail="Set Jellyfin API key in Settings first")
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(
            f"{s.jellyfin_url.rstrip('/')}/Library/Refresh",
            headers={"Authorization": f'MediaBrowser Token="{s.jellyfin_api_key}"'},
        )
        return {"ok": r.status_code in (200, 204), "status": r.status_code}


@app.post("/mcp")
async def mcp_endpoint(request: Request):
    body = await request.json()
    req_id = body.get("id")
    method = body.get("method")
    params = body.get("params") or {}

    if method == "initialize":
        return JSONResponse({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "metadata-manager", "version": "1.0.0"},
            },
        })

    if method == "tools/list":
        return JSONResponse({
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {"name": "metadata_library", "description": "List media folders and NFO/poster status", "inputSchema": {"type": "object", "properties": {}}},
                    {"name": "metadata_search", "description": "Search TMDb, TVMaze, MusicBrainz, and iTunes", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "media_type": {"type": "string"}}, "required": ["query"]}},
                    {"name": "metadata_apply", "description": "Write Jellyfin NFO, download poster, and rename folder in place", "inputSchema": {"type": "object", "properties": {"item_id": {"type": "string"}, "title": {"type": "string"}, "year": {"type": "string"}}, "required": ["item_id", "title"]}},
                ]
            },
        })

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "metadata_library":
            res = scan_library(cfg_manager.settings.media_dir)
        elif name == "metadata_search":
            res = await search_all(args.get("query", ""), args.get("media_type", "movie"), cfg_manager.settings.tmdb_api_key)
        elif name == "metadata_apply":
            res = await apply_metadata(
                cfg_manager.settings.media_dir,
                args["item_id"],
                args["title"],
                year=args.get("year", ""),
                overview=args.get("overview", ""),
                poster_url=args.get("poster_url", ""),
            )
        else:
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Unknown tool"}})
        import json as _json
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": _json.dumps(res, indent=2)}]}})

    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})
