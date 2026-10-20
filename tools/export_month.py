"""Export one month of services as JSON, for building a spreadsheet.

    python tools/export_month.py 2026-10

Writes export.json with the services that have a time in that month (plus a
day either side, to allow for time zones): type, name, notes, songs and keys,
and the roster (person, team, position, status). The workflow uploads that
file as a short-lived Actions artifact. Only counts are printed to the log,
never people's names, emails or tokens.
"""
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv

from worshiptools import WorshipToolsClient

load_dotenv()
month = sys.argv[1] if len(sys.argv) > 1 else date.today().strftime("%Y-%m")
first = date.fromisoformat(f"{month}-01")
nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
lo, hi = (first - timedelta(days=1)).isoformat(), (nxt + timedelta(days=1)).isoformat()

wt = WorshipToolsClient(
    os.environ["WORSHIPTOOLS_EMAIL"], os.environ["WORSHIPTOOLS_PASSWORD"], os.environ["WORSHIPTOOLS_ACCOUNT_ID"]
)


def safe(fn, default=None):
    try:
        return fn()
    except Exception as exc:  # keep going with partial data
        print(f"warn: {type(exc).__name__}: {str(exc)[:200]}")
        return default


types = safe(wt.service_types, {}) or {}
people = {str(p.get("id")): p for p in (safe(wt.people, []) or [])}
positions = {}
for team in safe(wt.roles, []) or []:
    for r in team.get("roles") or []:
        positions[str(r.get("id"))] = (team.get("name"), r.get("name"))


def roster(sid):
    rows = []
    for m in safe(lambda: wt.service_team(sid), []) or []:
        p = people.get(str(m.get("user"))) or {}
        team, pos = positions.get(str(m.get("role")), (None, None))
        rows.append(
            {
                "person": " ".join(x for x in (p.get("firstName"), p.get("lastName")) if x) or None,
                "person_id": m.get("user"),
                "team": team,
                "position": pos,
                "role_id": m.get("role"),
                "status": m.get("status") or "waiting",
            }
        )
    return rows

tz = safe(lambda: wt.account_get("meta/time-zone"))
everything = wt.services(upcoming_only=False)
picked = [s for s in everything if any(lo <= str(t)[:10] <= hi for t in (s.get("times") or []))]

out = []
for s in picked:
    sid = str(s.get("id"))
    plan = safe(lambda: wt.service_plan(sid)) or {}
    svc = plan.get("service") or {}
    items = []
    for it in plan.get("items") or []:
        song = it.get("song") or {}
        items.append(
            {
                "type": it.get("type"),
                "title": it.get("displayName") or song.get("name"),
                "song": song.get("name"),
                "artist": song.get("artist"),
                "ccli": song.get("ccli"),
                "key": it.get("key") or song.get("defaultKey"),
            }
        )
    stype = svc.get("type")
    out.append(
        {
            "id": sid,
            "times": s.get("times") or svc.get("times"),
            "name": s.get("name") or plan.get("name"),
            "type_id": s.get("type"),
            "type": (stype.get("name") if isinstance(stype, dict) else None) or types.get(str(s.get("type"))),
            "notes": svc.get("notes"),
            "archived": s.get("archived"),
            "role_status": s.get("roleStatus"),
            "items": items,
            "roster": roster(sid),
        }
    )

with open("export.json", "w") as f:
    json.dump({"month": month, "time_zone": tz, "services": out}, f, ensure_ascii=False)
rostered = [r for s in out for r in s["roster"]]
print(f"services in account: {len(everything)}, in window {lo}..{hi}: {len(out)}")
print(f"people in account: {len(people)}, positions: {len(positions)}, roster entries: {len(rostered)}, "
      f"unmatched people: {sum(1 for r in rostered if not r['person'])}, unmatched positions: {sum(1 for r in rostered if not r['position'])}")
