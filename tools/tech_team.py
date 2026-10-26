"""Copy the Tech Team rotation onto the remaining Sunday services.

    python tools/tech_team.py plan    # read-only: writes plan.json
    python tools/tech_team.py apply   # adds people from tools/tech_team_assign.json

Plan mode lists every service from 1 Oct 2026 on, with who is on each Tech
Team role, so we can see the pattern Adam set up and which Sundays are left.

Apply mode adds the people listed in tools/tech_team_assign.json. It never
calls the notify endpoint, so nobody gets an invite. APPLY_LIMIT (from
tools/tech_team_apply_limit.txt) caps how many are added; 0 is a dry run.

The log shows only dates, role names and counts. Names go to the 1-day
artifact.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

from worshiptools import WorshipToolsClient  # noqa: E402

load_dotenv()
MODE = sys.argv[1] if len(sys.argv) > 1 else "plan"
EMAIL, PASSWORD, ACCOUNT = (os.environ[k] for k in ("WORSHIPTOOLS_EMAIL", "WORSHIPTOOLS_PASSWORD", "WORSHIPTOOLS_ACCOUNT_ID"))
wt = WorshipToolsClient(EMAIL, PASSWORD, ACCOUNT)
HERE = os.path.dirname(__file__)
EMAIL_LIKE = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)


def out(*parts):
    text = " ".join(str(p) for p in parts)
    for v in (EMAIL, PASSWORD, ACCOUNT, wt._token or "\0"):
        text = text.replace(v, "<redacted>")
    print(EMAIL_LIKE.sub("<email>", text), flush=True)


def role_index():
    idx = {}
    for t in wt.roles() or []:
        for r in t.get("roles") or []:
            idx[str(r.get("id"))] = {"team": t.get("name"), "role": r.get("name"),
                                     "archived": bool(r.get("archived") or t.get("archived"))}
    return idx


def plan():
    types = wt.service_types() or {}
    roles = role_index()
    people = {str(p.get("id")): f"{p.get('firstName') or ''} {p.get('lastName') or ''}".strip() for p in wt.people() or []}
    tech_roles = {rid: r for rid, r in roles.items() if (r["team"] or "").lower().startswith("tech")}
    out("TECH ROLES", sorted((r["role"], r["archived"]) for r in tech_roles.values()))

    svcs = []
    for s in wt.services(upcoming_only=False):
        times = [str(t) for t in s.get("times") or []]
        if not times or times[0][:10] < "2026-10-01":
            continue
        d = times[0][:10]
        team = wt.service_team(str(s.get("id")))
        tech = [
            {"role": tech_roles[str(m.get("role"))]["role"], "user": str(m.get("user")),
             "person": people.get(str(m.get("user"))), "status": m.get("status"),
             "notified": bool(m.get("notified"))}
            for m in team if str(m.get("role")) in tech_roles
        ]
        rec = {"id": str(s.get("id")), "date": d, "weekday": date.fromisoformat(d).strftime("%a"),
               "times": times, "type": types.get(str(s.get("type"))) or str(s.get("type")),
               "name": s.get("name") or None, "archived": s.get("archived"), "tech": tech}
        svcs.append(rec)
        out(f"SVC {d} {rec['weekday']} times={times} type={rec['type']} named={'yes' if rec['name'] else 'no'} "
            f"archived={rec['archived']} tech={dict(Counter(t['role'] for t in tech))} "
            f"notified={sum(t['notified'] for t in tech)}")
    svcs.sort(key=lambda x: x["times"][0])
    with open("plan.json", "w") as f:
        json.dump({"services": svcs, "tech_roles": tech_roles, "people": people}, f, ensure_ascii=False, indent=1)
    out(f"services: {len(svcs)}; wrote plan.json")


def add_person(service_id: str, user: str, role: str):
    path = f"account/{ACCOUNT}/service/{service_id}/people"
    assert "notify" not in path  # never send invites from here
    return wt.request("POST", path, json={"user": user, "role": role})


def apply(limit: int):
    assign = json.load(open(os.path.join(HERE, "tech_team_assign.json")))["adds"]
    results, done = [], 0
    teams = {}
    for i, a in enumerate(assign):
        rec = dict(a)
        results.append(rec)
        if a["service_id"] not in teams:
            teams[a["service_id"]] = wt.service_team(a["service_id"])
        before = teams[a["service_id"]]
        if any(str(m.get("user")) == a["user"] and str(m.get("role")) == a["role_id"] for m in before):
            rec["outcome"] = "already there"
        elif done >= limit:
            rec["outcome"] = "would add (dry run)"
        else:
            try:
                add_person(a["service_id"], a["user"], a["role_id"])
                done += 1
                after = wt.service_team(a["service_id"])
                teams[a["service_id"]] = after
                new = [m for m in after if str(m.get("user")) == a["user"] and str(m.get("role")) == a["role_id"]]
                rec["outcome"] = "added" if new else "added but not visible yet"
                rec["notified"] = [bool(m.get("notified")) for m in new]
                if any(rec["notified"]):
                    rec["outcome"] = "added AND MARKED NOTIFIED"
                    out(f"STOP: entry {i} shows as notified after adding; stopping")
                    break
            except Exception as exc:
                rec["outcome"] = f"failed: {type(exc).__name__}: {str(exc)[:200]}"
        out(f"ADD {i:2} {a['date']} {a['role']:<10} {rec['outcome']}")
    out("SUMMARY", dict(Counter(r.get("outcome", "not reached").split(":")[0] for r in results)))
    with open("result.json", "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)


if MODE == "plan":
    plan()
elif MODE == "apply":
    apply(int(os.environ.get("APPLY_LIMIT", "0")))
else:
    sys.exit(f"unknown mode {MODE}")
