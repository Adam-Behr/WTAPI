"""Our own small REST API in front of WorshipTools.

Run:  uvicorn server:app --host 0.0.0.0 --port 8000
Every request needs the header  X-API-Key: <API_KEY from .env>
Interactive docs are at /docs once it's running.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile

from worshiptools import AuthError, WorshipToolsClient, WorshipToolsError

load_dotenv()

app = FastAPI(title="C3 Destiny WorshipTools API", version="0.1.0")

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))
STATE_FILE = DATA_DIR / "state.json"
_state_lock = threading.Lock()


@lru_cache
def wt() -> WorshipToolsClient:
    return WorshipToolsClient(
        os.environ["WORSHIPTOOLS_EMAIL"],
        os.environ["WORSHIPTOOLS_PASSWORD"],
        os.environ["WORSHIPTOOLS_ACCOUNT_ID"],
    )


def require_key(x_api_key: str = Header(default="")) -> None:
    expected = os.environ.get("API_KEY", "")
    if not expected:
        raise HTTPException(500, "API_KEY is not set on the server")
    if not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(401, "missing or wrong X-API-Key")


def call(fn, *args, **kwargs) -> Any:
    try:
        return fn(*args, **kwargs)
    except AuthError as exc:
        raise HTTPException(502, f"WorshipTools login failed: {exc}") from exc
    except WorshipToolsError as exc:
        # WorshipTools answers 405 (not 404) for paths it doesn't know.
        if exc.status_code in (404, 405):
            raise HTTPException(404, str(exc)) from exc
        raise HTTPException(502, str(exc)) from exc


def _load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_state(state: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE_FILE)


def _simplify_service(s: dict, type_names: dict[str, str]) -> dict:
    return {
        "id": s.get("id") or s.get("_id"),
        # Services often have no name of their own; fall back to the type's name.
        "name": s.get("name") or type_names.get(str(s.get("type"))),
        "type": type_names.get(str(s.get("type")), s.get("type")),
        "times": s.get("times"),
        "song_ids": s.get("songs") or [],
    }


auth = [Depends(require_key)]


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/services", dependencies=auth)
def list_services(upcoming_only: bool = True, limit: int = 50) -> dict:
    types = call(wt().service_types)
    items = call(wt().services, upcoming_only=upcoming_only, limit=limit)
    return {"count": len(items), "services": [_simplify_service(s, types) for s in items]}


@app.get("/services/new", dependencies=auth)
def new_services() -> dict:
    """Upcoming services not returned by this endpoint before. Good for notifications."""
    types = call(wt().service_types)
    items = call(wt().services, upcoming_only=True)
    with _state_lock:
        state = _load_state()
        first_run = "seen_services" not in state
        seen = set(state.get("seen_services", []))
        fresh = [s for s in items if str(s.get("id")) not in seen]
        state["seen_services"] = sorted(seen | {str(s.get("id")) for s in items})
        _save_state(state)
    return {
        "first_run": first_run,
        "count": len(fresh),
        "services": [_simplify_service(s, types) for s in fresh],
    }


@app.get("/services/{service_id}", dependencies=auth)
def service_detail(service_id: str, include_raw: bool = False) -> dict:
    detail = call(wt().service_detail, service_id)
    if detail is None:
        raise HTTPException(404, "service not found")
    if not include_raw:
        detail.pop("raw", None)
    return detail


@app.get("/service-types", dependencies=auth)
def service_types() -> dict:
    return call(wt().service_types)


@app.get("/songs", dependencies=auth)
def list_songs() -> dict:
    songs = call(wt().songs)
    return {
        "count": len(songs),
        "songs": [
            {
                **{k: s.get(k) for k in ("id", "name", "artist", "ccli", "key", "tempo", "tags")},
                "last_used": (s.get("lastUsed") or {}).get("date") or None,
            }
            for s in songs
        ],
    }


@app.get("/songs/{song_id}", dependencies=auth)
def song_detail(song_id: str, include_raw: bool = False) -> dict:
    doc = call(wt().song_detail, song_id)
    if doc is None:
        raise HTTPException(404, "song not found")
    if not include_raw:
        doc.pop("raw", None)
    return doc


@app.post("/files", dependencies=auth)
async def upload(files: list[UploadFile] = File(...), description: str | None = Form(None)) -> Any:
    payload = [(f.filename or "upload", await f.read(), f.content_type or "application/octet-stream") for f in files]
    fields = {"description": description} if description else {}
    return call(wt().upload_files, payload, fields)


@app.get("/raw/{path:path}", dependencies=auth)
def raw(path: str, request: Request) -> Any:
    """Pass a GET straight through, for exploring endpoints we haven't mapped yet.

    /raw/song?rows=1              -> api.worship.tools/v1/account/<id>/song?rows=1
    /raw/config/firebase?global=1 -> api.worship.tools/v1/config/firebase
    Turn off with ENABLE_RAW=0 once you're done exploring.
    """
    if os.environ.get("ENABLE_RAW", "1") != "1":
        raise HTTPException(404, "raw passthrough is disabled")
    params = {k: v for k, v in request.query_params.items() if k != "global"}
    if request.query_params.get("global") == "1":
        return call(wt().request, "GET", path, params=params)
    return call(wt().account_get, path, params)
