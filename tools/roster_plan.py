"""Plan (and later apply) the Nov 2026 – Jan 2027 service-roles roster.

    python tools/roster_plan.py plan     # read-only: writes plan.json

Plan mode is read-only. It:
  * reads the web app's JavaScript to show how "add person to service" and
    "notify" requests are built, so we can be sure adding does not send invites;
  * lists the services between 31 Oct 2026 and 1 Feb 2027;
  * lists every team and role name;
  * matches each name on the paper roster (tools/roster_nov_jan.json) to
    people in WorshipTools.

The log only shows code from the web app, counts, team/role names and service
dates. People's names go only into plan.json, which the workflow keeps as a
1-day artifact.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv  # noqa: E402

from worshiptools import WorshipToolsClient  # noqa: E402
from worshiptools.client import PLANNING_ORIGIN  # noqa: E402

load_dotenv()
MODE = sys.argv[1] if len(sys.argv) > 1 else "plan"
EMAIL, PASSWORD, ACCOUNT = (os.environ[k] for k in ("WORSHIPTOOLS_EMAIL", "WORSHIPTOOLS_PASSWORD", "WORSHIPTOOLS_ACCOUNT_ID"))
wt = WorshipToolsClient(EMAIL, PASSWORD, ACCOUNT)
HERE = os.path.dirname(__file__)
ROSTER = json.load(open(os.path.join(HERE, "roster_nov_jan.json")))
EMAIL_LIKE = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)


def out(*parts):
    text = " ".join(str(p) for p in parts)
    for v in (EMAIL, PASSWORD, ACCOUNT, wt._token or "\0"):
        text = text.replace(v, "<redacted>")
    print(EMAIL_LIKE.sub("<email>", text), flush=True)


def safe(fn, default=None):
    try:
        return fn()
    except Exception as exc:
        out(f"warn: {type(exc).__name__}: {str(exc)[:200]}")
        return default


# ------------------------------------------------------------ 1. web app JS
def js_bundles() -> str:
    wt.login()
    r = wt._http.get(PLANNING_ORIGIN + "/app")
    queue = [str(r.url.join(m)) for m in re.findall(r"""(?:src|href)=["']([^"']+\.js)["']""", r.text)]
    seen, texts = set(), []
    while queue and len(seen) < 200:
        u = queue.pop(0)
        if u in seen or "worshiptools.com" not in u:
            continue
        seen.add(u)
        rr = wt._http.get(u)
        if rr.status_code != 200:
            continue
        texts.append(rr.text)
        for mm in set(re.findall(r"""["'`]((?:\.{0,2}/)?[\w./-]*?[\w~-]+\.[0-9a-f]{6,}\.js)["'`]""", rr.text)):
            queue.append(str(rr.url.join(mm)))
        for mm in re.finditer(r'\{((?:"[\w~-]+":"[0-9a-f]{8}",?){3,})\}', rr.text):
            for name, h in re.findall(r'"([\w~-]+)":"([0-9a-f]{8})"', mm.group(1)):
                queue.append(str(rr.url.join(f"/app/static/js/{name}.{h}.js")))
    out(f"js files fetched: {len(texts)}")
    return "\n".join(texts)


def show_js(alltxt: str) -> None:
    pats = [r"people/notify", r"/people[`\"']", r"/people/\$\{", r"\bnotify\s*:", r"sendNotification", r"notifyPeople"]
    for pat in pats:
        ctxs = []
        for m in re.finditer(pat, alltxt):
            c = alltxt[max(0, m.start() - 700): m.end() + 700].replace("\n", " ")
            if c not in ctxs:
                ctxs.append(c)
        out(f"\n=== JS pattern {pat!r}: {len(ctxs)} places")
        for c in ctxs[:8]:
            out("JSCTX", c)


# --------------------------------------------------------------- 2. services
def sydney_date(t: str) -> str:
    # Times are stored without a zone and are already local.
    return str(t)[:10]


def services_in_window():
    types = safe(wt.service_types, {}) or {}
    picked = []
    for s in wt.services(upcoming_only=False):
        for t in s.get("times") or []:
            d = sydney_date(t)
            if "2026-10-31" <= d <= "2027-02-01":
                picked.append(
                    {
                        "id": str(s.get("id")),
                        "date": d,
                        "time": str(t),
                        "type": types.get(str(s.get("type"))) or str(s.get("type")),
                        "name": s.get("name") or None,
                        "archived": s.get("archived"),
                        "roleStatus": s.get("roleStatus"),
                    }
                )
                break
    return sorted(picked, key=lambda x: x["time"])


# ------------------------------------------------------------ 3. roles/people
SLOT_WORDS = {
    "Preach": ["preach", "speaker", "sermon", "message"],
    "Tithe/Offering": ["tithe", "offering", "giving"],
    "Communion": ["communion"],
    "Chair": ["chair", "host", "mc", "emcee"],
    "Counters": ["count"],
}


def match_people(names, people):
    res = {}
    for n in sorted(set(names)):
        parts = n.lower().split()
        first, rest = parts[0], " ".join(parts[1:])
        cands = []
        for p in people:
            fn = (p.get("firstName") or "").strip().lower()
            ln = (p.get("lastName") or "").strip().lower()
            full = f"{fn} {ln}".strip()
            if full == n.lower() or fn == n.lower() or fn.replace("-", " ") == n.lower():
                cands.append(p)
            elif fn == first and rest and (ln.startswith(rest.rstrip(".")) or ln == rest):
                cands.append(p)
            elif fn.startswith(first) and len(first) >= 4 and not rest:
                cands.append(p)  # e.g. Chidi -> Chidinma
        res[n] = [
            {"id": str(p.get("id")), "name": f"{p.get('firstName') or ''} {p.get('lastName') or ''}".strip()} for p in cands
        ]
    return res


def plan():
    show_js(js_bundles())

    svcs = services_in_window()
    out(f"\n=== services 2026-10-31..2027-02-01: {len(svcs)}")
    for s in svcs:
        out(f"SVC {s['date']} {datetime.fromisoformat(s['date']).strftime('%a')} time={s['time']} type={s['type']} "
            f"named={'yes' if s['name'] else 'no'} archived={s['archived']} roleStatus={s['roleStatus']}")

    teams = safe(wt.roles, []) or []
    out(f"\n=== teams: {len(teams)}")
    role_index = {}
    for t in teams:
        out(f"TEAM {t.get('name')} archived={t.get('archived')}")
        for r in t.get("roles") or []:
            out(f"   ROLE {r.get('name')} archived={r.get('archived')}")
            role_index[str(r.get("id"))] = {"team": t.get("name"), "role": r.get("name"), "archived": r.get("archived")}
    slot_roles = {}
    for slot, words in SLOT_WORDS.items():
        hits = [
            {"id": rid, **info}
            for rid, info in role_index.items()
            if not info["archived"] and any(re.search(rf"\b{w}", (info["role"] or "").lower()) for w in words)
        ]
        slot_roles[slot] = hits
        out(f"SLOTMAP {slot} -> {[(h['team'], h['role']) for h in hits]}")

    people = safe(wt.people, []) or []
    names = [s["name"] for s in ROSTER["slots"]]
    matches = match_people(names, people)
    counts = Counter(len(v) for v in matches.values())
    out(f"\n=== people in account: {len(people)}; distinct roster names: {len(matches)}; "
        f"matched once: {counts.get(1, 0)}, none: {counts.get(0, 0)}, several: {sum(v for k, v in counts.items() if k > 1)}")

    # Qualified roles per person (admin view), to help pick between candidates.
    org = (safe(wt.account_info, {}) or {}).get("org")
    qualified = {}
    if org:
        for u in safe(lambda: wt.request("GET", f"org/{org}/account/{ACCOUNT}/user"), []) or []:
            d = u.get("data") or {}
            qualified[str(d.get("id"))] = [role_index.get(str(r), {}).get("role") or str(r) for r in u.get("roles") or []]

    # Existing roster on those services (counts by role only in the log).
    existing = {}
    for s in svcs:
        team = safe(lambda: wt.service_team(s["id"]), []) or []
        existing[s["id"]] = [{"user": str(m.get("user")), "role": str(m.get("role")), "status": m.get("status"), "notified": m.get("notified")} for m in team]
        out(f"EXISTING {s['date']} {s['type']}: {len(team)} entries, roles={Counter(role_index.get(str(m.get('role')), {}).get('role') for m in team)}")

    by_date = defaultdict(list)
    for s in svcs:
        by_date[s["date"]].append(s)
    missing_dates = sorted({x["date"] for x in ROSTER["slots"]} - set(by_date))
    out(f"roster dates with no service: {missing_dates}")

    with open("plan.json", "w") as f:
        json.dump(
            {
                "services": svcs,
                "slot_roles": slot_roles,
                "matches": matches,
                "qualified": {pid: qualified.get(pid) for m in matches.values() for pid in [c["id"] for c in m]},
                "existing": existing,
                "missing_dates": missing_dates,
                "roster": ROSTER,
            },
            f,
            ensure_ascii=False,
            indent=1,
        )
    out("wrote plan.json")


# ---------------------------------------------------------------- 4. apply
# Paper roster slot -> (team, role) in WorshipTools. "Chair" has no role in
# WorshipTools, so it is never added. Both counters go on "Usher \ Counters"
# (the separate "Counters" team is archived).
SLOT_ROLE = {
    "Preach": ("Pulpit Team", "Speaker"),
    "Tithe/Offering": ("Pulpit Team", "Offering"),
    "Communion": ("Pulpit Team", "Communion"),
    "Counters": ("Pulpit Team", "Usher \\ Counters"),
}


def add_person(service_id: str, user: str, role: str):
    path = f"account/{ACCOUNT}/service/{service_id}/people"
    assert "notify" not in path  # never send invites from here
    return wt.request("POST", path, json={"user": user, "role": role})


def apply(limit: int):
    """Add people to services. Never calls the notify endpoint.

    limit=0 is a dry run. After every add the service roster is re-read and
    the run stops if the new entry shows as notified.
    """
    role_ids = {}
    for t in wt.roles() or []:
        for r in t.get("roles") or []:
            role_ids[(t.get("name"), r.get("name"))] = str(r.get("id"))
    people = wt.people() or []
    matches = match_people([s["name"] for s in ROSTER["slots"]], people)
    svcs = [s for s in services_in_window() if s["time"].endswith("T08:00:00")]
    by_date = defaultdict(list)
    for s in svcs:
        by_date[s["date"]].append(s)

    results, done = [], 0
    for i, slot in enumerate(ROSTER["slots"]):
        rec = {"date": slot["date"], "slot": slot["slot"], "name": slot["name"]}
        results.append(rec)
        cands = matches.get(slot["name"]) or []
        if slot["slot"] not in SLOT_ROLE:
            rec["outcome"] = "skipped: no matching role in WorshipTools"
        elif len(by_date[slot["date"]]) != 1:
            rec["outcome"] = f"skipped: {len(by_date[slot['date']])} services on this date"
        elif len(cands) != 1:
            rec["outcome"] = f"skipped: {len(cands)} people match this name"
        else:
            svc = by_date[slot["date"]][0]
            role = role_ids[SLOT_ROLE[slot["slot"]]]
            user = cands[0]["id"]
            rec.update(person=cands[0]["name"], service_id=svc["id"], role=SLOT_ROLE[slot["slot"]][1])
            before = wt.service_team(svc["id"])
            if any(str(m.get("user")) == user and str(m.get("role")) == role for m in before):
                rec["outcome"] = "already there"
            elif done >= limit:
                rec["outcome"] = "would add (dry run)"
            else:
                try:
                    resp = add_person(svc["id"], user, role)
                    rec["response_keys"] = sorted(resp) if isinstance(resp, dict) else type(resp).__name__
                    done += 1
                    after = wt.service_team(svc["id"])
                    new = [m for m in after if str(m.get("user")) == user and str(m.get("role")) == role]
                    rec["outcome"] = "added" if new else "added but not visible yet"
                    rec["status"] = [m.get("status") for m in new]
                    rec["notified"] = [m.get("notified") or m.get("notifiedBy") for m in new]
                    if any(rec["notified"]):
                        rec["outcome"] = "added AND MARKED NOTIFIED"
                        out(f"STOP: slot {i} shows as notified after adding; stopping")
                        break
                except Exception as exc:
                    rec["outcome"] = f"failed: {type(exc).__name__}: {str(exc)[:200]}"
        out(f"SLOT {i:2} {rec['date']} {rec['slot']:<15} {rec['outcome']} "
            f"{'resp=' + str(rec.get('response_keys')) if 'response_keys' in rec else ''} "
            f"{'status=' + str(rec.get('status')) + ' notified=' + str(rec.get('notified')) if 'notified' in rec else ''}")
    out("SUMMARY", dict(Counter(r.get("outcome", "not reached").split(":")[0] for r in results)))
    with open("result.json", "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)


if MODE == "plan":
    plan()
elif MODE == "apply":
    apply(int(os.environ.get("APPLY_LIMIT", "0")))
else:
    sys.exit(f"unknown mode {MODE}")
