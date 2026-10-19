"""Check each part of the WorshipTools API against the real service.

    python tools/check_login.py

Reads the login from .env (or the environment). Prints counts and names only,
never tokens. Exits non-zero if any step fails.
"""
import os
import sys
import traceback

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv

from worshiptools import WorshipToolsClient

load_dotenv()
missing = [k for k in ("WORSHIPTOOLS_EMAIL", "WORSHIPTOOLS_PASSWORD", "WORSHIPTOOLS_ACCOUNT_ID") if not os.environ.get(k)]
if missing:
    sys.exit(f"Missing settings: {', '.join(missing)}")

wt = WorshipToolsClient(os.environ["WORSHIPTOOLS_EMAIL"], os.environ["WORSHIPTOOLS_PASSWORD"], os.environ["WORSHIPTOOLS_ACCOUNT_ID"])
failures = []


def shape(value, depth=0, max_depth=3):
    """Describe a value's structure (keys and types) without printing its content."""
    if isinstance(value, str):
        try:
            import json
            parsed = json.loads(value)
            if isinstance(parsed, (dict, list)):
                return "json-string -> " + shape(parsed, depth, max_depth)
        except ValueError:
            pass
        return f"str(len={len(value)})"
    if isinstance(value, dict):
        if depth >= max_depth:
            return f"dict({len(value)} keys)"
        inner = ", ".join(f"{k}: {shape(v, depth + 1, max_depth)}" for k, v in list(value.items())[:15])
        return "{" + inner + "}"
    if isinstance(value, list):
        if not value:
            return "[]"
        return f"list(len={len(value)}) of " + shape(value[0], depth + 1, max_depth)
    return type(value).__name__


def step(name, fn):
    try:
        result = fn()
        print(f"PASS  {name}")
        return result
    except Exception as exc:  # report every step, don't stop at the first
        print(f"FAIL  {name}: {type(exc).__name__}: {exc}")
        traceback.print_exc(limit=3)
        failures.append(name)
        return None


step("login", wt.login)
types = step("service types", wt.service_types) or {}
print(f"      {len(types)} types: {', '.join(list(types.values())[:10])}")
services = step("upcoming services", lambda: wt.services(limit=20)) or []
for s in services[:5]:
    print(f"      {s.get('times')}  {s.get('name')}  [{types.get(str(s.get('type')), s.get('type'))}]")
if services:
    print(f"      service record shape: {shape(services[0], max_depth=1)}")
songs = step("song library", wt.songs) or []
print(f"      {len(songs)} songs")
if services:
    # Prefer a service that already has songs planned.
    target = next((s for s in services if s.get("songs")), services[0])
    detail = step("service run sheet (Firestore)", lambda: wt.service_detail(str(target.get("id"))))
    if detail:
        print(f"      {len(detail['items'])} items, {sum(1 for i in detail['items'] if i.get('song_id'))} songs")
        print(f"      titles: {', '.join(str(i.get('title')) for i in detail['items'][:12])}")
if songs:
    song = step("song detail (Firestore)", lambda: wt.song_detail(str(songs[0].get("id"))))
    if song is not None:
        print(f"      {song['name']} by {song['artist']}, key {song['default_key']}, {len(song['slides'])} slides")
        if song["slides"]:
            print(f"      slide shape: {shape(song['slides'][0], max_depth=1)}")

print()
if failures:
    sys.exit(f"{len(failures)} step(s) failed: {', '.join(failures)}")
print("All checks passed")
