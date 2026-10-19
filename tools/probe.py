"""Read-only probe of the real WorshipTools API (runs in GitHub Actions).

    python tools/probe.py [sections]     sections: client server js rest firestore (default: all)

Prints only shapes (keys and types), counts, status codes and non-personal
labels. Never prints tokens, emails, names or the password.
STRICTLY READ-ONLY: the only POSTs are the login, the Firebase custom-token
sign-in and Firestore read RPCs (listCollectionIds, runAggregationQuery).
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import tempfile
import traceback
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import httpx  # noqa: E402

from worshiptools import AuthError, WorshipToolsClient, WorshipToolsError  # noqa: E402
from worshiptools.client import API_ORIGIN, FIRESTORE_ORIGIN, PLANNING_ORIGIN  # noqa: E402

EMAIL, PASSWORD, ACCOUNT = (os.environ.get(k, "") for k in ("WORSHIPTOOLS_EMAIL", "WORSHIPTOOLS_PASSWORD", "WORSHIPTOOLS_ACCOUNT_ID"))
if not (EMAIL and PASSWORD and ACCOUNT):
    sys.exit("secrets missing")
SECTIONS = set(sys.argv[1:]) or {"client", "server", "js", "js2", "rest", "rest2", "firestore", "verify"}
wt = WorshipToolsClient(EMAIL, PASSWORD, ACCOUNT)
RESULTS = Counter()
SECRET_VALUES = [v for v in (EMAIL, PASSWORD, ACCOUNT) if v]

ID_LIKE = re.compile(r"^(?=.*\d)[A-Za-z0-9_-]{12,}$|^[0-9a-f-]{20,}$")
EMAIL_LIKE = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)


def scrub(text: str) -> str:
    text = str(text)
    for v in SECRET_VALUES + [t for t in (wt._token,) if t]:
        text = text.replace(v, "<redacted>")
    text = EMAIL_LIKE.sub("<email>", text)
    return text


def out(*parts):
    print(scrub(" ".join(str(p) for p in parts)), flush=True)


def safe_key(k: str) -> str:
    k = str(k)
    if EMAIL_LIKE.search(k):
        return "<email-key>"
    if ID_LIKE.match(k):
        return "<id>"
    return k


def shape(value, depth=0, max_depth=3, max_keys=40):
    if isinstance(value, str):
        if value[:1] in "{[":
            try:
                parsed = json.loads(value)
                return "json-str->" + shape(parsed, depth, max_depth)
            except ValueError:
                pass
        return f"str({len(value)})"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return type(value).__name__
    if value is None:
        return "null"
    if isinstance(value, dict):
        if not value:
            return "{}"
        keys = list(value.keys())
        if sum(1 for k in keys if safe_key(k) in ("<id>", "<email-key>")) > len(keys) / 2:
            first = value[keys[0]]
            return f"map<id>(n={len(keys)}) of " + shape(first, depth + 1, max_depth)
        if depth >= max_depth:
            return "{" + ",".join(safe_key(k) for k in keys[:max_keys]) + "}"
        inner = ", ".join(f"{safe_key(k)}: {shape(value[k], depth + 1, max_depth)}" for k in keys[:max_keys])
        more = f", …+{len(keys) - max_keys}" if len(keys) > max_keys else ""
        return "{" + inner + more + "}"
    if isinstance(value, list):
        if not value:
            return "[]"
        return f"list({len(value)}) of " + shape(value[0], depth + 1, max_depth)
    return type(value).__name__


def step(name, fn):
    try:
        r = fn()
        out(f"PASS  {name}")
        RESULTS["pass"] += 1
        return r
    except Exception as exc:
        out(f"FAIL  {name}: {type(exc).__name__}: {str(exc)[:300]}")
        out("      " + traceback.format_exc(limit=2).replace("\n", " | ")[-500:])
        RESULTS["fail"] += 1
        return None


def check(name, cond, info=""):
    out(("PASS  " if cond else "FAIL  ") + name + (f"  ({info})" if info else ""))
    RESULTS["pass" if cond else "fail"] += 1


def raw_get(path, params=None, glob=False, token=None):
    """GET api.worship.tools/v1/... returning (status, body or None) without raising."""
    wt.login()
    url = f"{API_ORIGIN}/v1/{path}" if glob else f"{API_ORIGIN}/v1/account/{ACCOUNT}/{path}"
    r = wt._http.get(url, params=params, headers={"Authorization": f"Bearer {token or wt._token}", "Origin": PLANNING_ORIGIN})
    try:
        body = r.json()
    except ValueError:
        body = ("text", r.headers.get("content-type", ""), len(r.content))
    return r.status_code, body


# ======================================================================= client
types, services, past_and_all, songs = {}, [], [], []
if SECTIONS & {"client", "server", "firestore", "rest2", "verify"}:
    out("\n===== CLIENT =====")
    t1 = step("login", wt.login)
    t2 = step("login cached returns same token", wt.login)
    check("login is cached", t1 is not None and t1 == t2)
    t3 = step("login(force=True)", lambda: wt.login(force=True))
    check("forced login yields a token", bool(t3), f"changed={t3 != t1}")
    out("      cookies after login:", sorted({c.name for c in wt._http.cookies.jar}))

    bad = WorshipToolsClient("probe-nobody@example.invalid", "wrong-password-x", ACCOUNT)
    try:
        bad.login()
        check("bad credentials raise AuthError", False, "login unexpectedly succeeded")
    except AuthError as e:
        check("bad credentials raise AuthError", True, str(e)[:80])
    except Exception as e:
        check("bad credentials raise AuthError", False, f"{type(e).__name__}: {e}")

    types = step("service_types", wt.service_types) or {}
    out(f"      {len(types)} types: {list(types.values())}")
    st, body = raw_get("meta/service-types")
    out(f"      raw meta/service-types {st} shape: {shape(body, max_depth=2)}")

    services = step("services(upcoming)", wt.services) or []
    out(f"      upcoming count={len(services)}")
    if services:
        out("      service record shape:", shape(services[0], max_depth=2))
        times = [(s.get("times") or [""])[0] for s in services]
        check("upcoming sorted by time asc", times == sorted(times), f"first={times[0]} last={times[-1]}")
        named = sum(1 for s in services if s.get("name"))
        out(f"      services with own name: {named}/{len(services)}; with songs: {sum(1 for s in services if s.get('songs'))}")
        out("      type distribution:", Counter(types.get(str(s.get("type")), "?") for s in services))
        out("      roleStatus shape:", shape(next((s.get("roleStatus") for s in services if s.get("roleStatus")), None), max_depth=3))
        out("      archived values:", Counter(str(s.get("archived")) for s in services))
    past_and_all = step("services(upcoming_only=False)", lambda: wt.services(upcoming_only=False)) or []
    out(f"      all count={len(past_and_all)}")
    if past_and_all:
        ts = sorted((s.get("times") or [""])[0] for s in past_and_all if s.get("times"))
        out(f"      date range {ts[0] if ts else None} .. {ts[-1] if ts else None}; no-times={sum(1 for s in past_and_all if not s.get('times'))}")
        ids = [s.get("id") for s in past_and_all]
        check("no duplicate ids across pages", len(ids) == len(set(ids)), f"{len(ids)} vs {len(set(ids))}")
    lim = step("services(limit=3)", lambda: wt.services(limit=3)) or []
    check("limit respected", len(lim) <= 3, str(len(lim)))
    small = step("paginate(service, page_size=7)", lambda: list(wt.paginate("service", {"sort": "times_ss asc", "past": "include"}, page_size=7))) or []
    check("page_size=7 gives same set as default", {s.get("id") for s in small} == {s.get("id") for s in past_and_all}, f"{len(small)} vs {len(past_and_all)}")
    st, body = raw_get("service", {"rows": 1, "start": 0})
    if isinstance(body, dict):
        out(f"      raw service list {st} top keys: {list(body)}; response keys: {list((body.get('response') or {}).keys())}")
        out("      other top-level (non-docs) shape:", shape({k: v for k, v in body.items() if k != "response"}, max_depth=3))
    for p in ({"past": "only"}, {"archived": "true"}, {"q": "a"}, {"type": next(iter(types), "")}, {"sort": "times_ss desc"}, {"rows": 1000}):
        st, body = raw_get("service", {"rows": 5, "start": 0, **p})
        n = (body.get("response") or {}).get("numFound") if isinstance(body, dict) else None
        out(f"      service params {list(p)}={list(p.values())} -> {st} numFound={n}")

    songs = step("songs", wt.songs) or []
    out(f"      songs count={len(songs)}")
    if songs:
        out("      song list record shape:", shape(songs[0], max_depth=2))
        keys = Counter(k for s in songs for k in s)
        out("      song list key coverage:", dict(keys))
        for k in ("id", "name", "artist", "ccli", "key"):
            out(f"      server /songs field {k!r} present in {keys.get(k, 0)}/{len(songs)} records")
    for p in ({"q": "love"}, {"sort": "name asc"}, {"rows": 1000}):
        st, body = raw_get("song", {"rows": 5, "start": 0, **p})
        n = (body.get("response") or {}).get("numFound") if isinstance(body, dict) else None
        out(f"      song params {p} -> {st} numFound={n}")

    # service detail across several services (with and without songs)
    pool = [s for s in services if s.get("songs")][:3] + [s for s in services if not s.get("songs")][:1] + [s for s in past_and_all if s.get("songs")][:2]
    for s in pool:
        d = step(f"service_detail({'songs' if s.get('songs') else 'nosongs'})", lambda s=s: wt.service_detail(str(s.get("id"))))
        if d:
            raw = d.get("raw") or {}
            out(f"      items={len(d['items'])} song_items={sum(1 for i in d['items'] if i.get('song_id'))} keys={sum(1 for i in d['items'] if i.get('key'))} title_set={bool(d['title'])} times={bool(d['times'])} notes={bool(d['notes'])}")
            out("      item types:", Counter(i.get("type") for i in d["items"]))
            out("      cuelist doc shape:", shape(raw, max_depth=2))
            cues = (raw.get("data") or {}).get("cues") or []
            if cues:
                out("      cue shape:", shape(cues[0], max_depth=3))
            sm = (raw.get("data") or {}).get("songMeta") or {}
            if sm:
                out("      songMeta entry shape:", shape(next(iter(sm.values())), max_depth=2))
            listed = set(s.get("songs") or [])
            found = {i.get("song_id") for i in d["items"] if i.get("song_id")}
            check("service list songs == run sheet songs", not listed or listed == found, f"list={len(listed)} sheet={len(found)} overlap={len(listed & found)}")
            if not raw:
                out("      (no Firestore cuelist doc for this service)")
    d = step("service_detail(bad id)", lambda: wt.service_detail("doesnotexist000"))
    check("service_detail bad id signals not-found", d is None, f"got {shape(d, max_depth=1)}")

    for s in songs[:3] + [x for x in songs if x.get("name")][-1:]:
        sd = step("song_detail", lambda s=s: wt.song_detail(str(s.get("id"))))
        if sd:
            out(f"      '{sd['name']}' artist={bool(sd['artist'])} ccli={bool(sd['ccli'])} key={sd['default_key']} slides={len(sd['slides'])} order={len(sd['order'])} charts={len(sd['chart_links'])}")
            out("      song doc shape:", shape(sd["raw"], max_depth=2))
            if sd["slides"]:
                out("      slide shape:", shape(sd["slides"][0], max_depth=2))
            if sd["chart_links"]:
                out("      chart link shape:", shape(sd["chart_links"][0], max_depth=2))
    check("song_detail bad id -> None", step("song_detail(bad)", lambda: wt.song_detail("doesnotexist000")) is None)

    # 401 handling
    good = wt._token
    wt._token = "invalid-token-for-probe"
    r = step("request re-logins after 401 (corrupted token)", lambda: wt.account_get("meta/service-types"))
    check("re-login replaced token", wt._token not in (None, "invalid-token-for-probe"), "")
    st, _ = raw_get("meta/service-types", token="invalid-token-for-probe")
    out(f"      invalid bearer status: {st}")
    if wt._firebase:
        wt._firebase["idToken"] = "bad"
        step("Firestore re-auth after bad idToken", lambda: wt.service_detail(str((pool or services or [{}])[0].get("id", "x"))))
    try:
        wt.account_get("definitely-not-an-endpoint")
        check("unknown endpoint raises WorshipToolsError", False)
    except WorshipToolsError as e:
        check("unknown endpoint raises WorshipToolsError", True, str(e)[:120])
    for bad_seg in ("..", "."):
        try:
            wt.document("songs", bad_seg)
            check(f"document rejects {bad_seg!r}", False)
        except ValueError:
            check(f"document rejects {bad_seg!r}", True)

# ======================================================================= server
if "server" in SECTIONS:
    out("\n===== SERVER (FastAPI TestClient) =====")
    from fastapi.testclient import TestClient

    import server

    key = secrets.token_hex(16)
    os.environ["API_KEY"] = key
    tmp = tempfile.mkdtemp()
    server.DATA_DIR = __import__("pathlib").Path(tmp)
    server.STATE_FILE = server.DATA_DIR / "state.json"
    server.wt = lambda: wt
    tc = TestClient(server.app, raise_server_exceptions=False)
    H = {"X-API-Key": key}

    def hit(method, path, headers=H, expect=200, **kw):
        r = tc.request(method, path, headers=headers, **kw)
        try:
            body = r.json()
        except ValueError:
            body = r.text[:100]
        check(f"{method} {path} -> {expect}", r.status_code == expect, f"got {r.status_code}")
        return body

    hit("GET", "/health")
    hit("GET", "/services", headers={}, expect=401)
    hit("GET", "/services", headers={"X-API-Key": "wrong"}, expect=401)
    b = hit("GET", "/services")
    out("      /services shape:", shape(b, max_depth=3), "count:", b.get("count") if isinstance(b, dict) else None)
    if isinstance(b, dict) and b.get("services"):
        out("      /services names:", Counter(s.get("name") for s in b["services"]))
    b = hit("GET", "/services?upcoming_only=false&limit=500")
    out("      /services all count:", b.get("count") if isinstance(b, dict) else b)
    hit("GET", "/services?limit=abc", expect=422)
    b1 = hit("GET", "/services/new")
    b2 = hit("GET", "/services/new")
    check("/services/new first_run then empty", isinstance(b1, dict) and b1.get("first_run") and b2.get("count") == 0 and not b2.get("first_run"), f"{b1.get('count') if isinstance(b1, dict) else b1} then {b2.get('count') if isinstance(b2, dict) else b2}")
    st = json.loads(server.STATE_FILE.read_text())
    st["seen_services"] = st["seen_services"][1:]
    server.STATE_FILE.write_text(json.dumps(st))
    b3 = hit("GET", "/services/new")
    check("/services/new reports a dropped id as new", isinstance(b3, dict) and b3.get("count") == 1, str(b3.get("count") if isinstance(b3, dict) else b3))
    sid = next((s.get("id") for s in services if s.get("songs")), None)
    if sid:
        b = hit("GET", f"/services/{sid}")
        out("      /services/{id} shape:", shape(b, max_depth=2))
        b = hit("GET", f"/services/{sid}?include_raw=true")
        check("include_raw adds raw", isinstance(b, dict) and "raw" in b)
    b = hit("GET", "/services/doesnotexist000", expect=404)
    out("      /services/bad body shape:", shape(b, max_depth=2))
    b = hit("GET", "/service-types")
    out("      /service-types count:", len(b) if isinstance(b, dict) else b)
    b = hit("GET", "/songs")
    if isinstance(b, dict) and b.get("songs"):
        out("      /songs count:", b["count"], "null-field counts:", {k: sum(1 for s in b["songs"] if s.get(k) in (None, "")) for k in b["songs"][0]})
    if songs:
        b = hit("GET", f"/songs/{songs[0].get('id')}")
        out("      /songs/{id} shape:", shape(b, max_depth=2))
    hit("GET", "/songs/doesnotexist000", expect=404)
    b = hit("GET", "/raw/song?rows=1&start=0")
    out("      /raw/song shape:", shape(b, max_depth=2))
    b = hit("GET", "/raw/config/firebase?global=1")
    out("      /raw/config/firebase keys:", list(b) if isinstance(b, dict) else b)
    hit("GET", "/raw/definitely-not-an-endpoint", expect=404)
    os.environ["ENABLE_RAW"] = "0"
    hit("GET", "/raw/song", expect=404)
    os.environ["ENABLE_RAW"] = "1"
    hit("POST", "/files", expect=422)  # validation only, never reaches WorshipTools
    hit("POST", "/files", headers={}, expect=401, files={"files": ("x.txt", b"x", "text/plain")})
    out("      NOTE: live upload intentionally not tested (no writes).")

# =========================================================================== js
JS_PATHS: set[str] = set()
if "js" in SECTIONS:
    out("\n===== WEB APP JS =====")
    wt.login()
    seen_js, queue = set(), []
    pages = ["/app", "/", "/app/", "/manifest.json", "/asset-manifest.json"]
    for p in pages:
        try:
            r = wt._http.get(PLANNING_ORIGIN + p)
        except httpx.HTTPError as e:
            out(f"      {p}: {e}")
            continue
        out(f"      GET planning{p} -> {r.status_code} {r.headers.get('content-type')} {len(r.content)}B loc={r.headers.get('location')}")
        if r.status_code == 200:
            for m in re.findall(r"""(?:src|href)=["']([^"']+\.(?:js|mjs)(?:\?[^"']*)?)["']""", r.text):
                queue.append(str(r.url.join(m)))
            for m in re.findall(r'"([^"\s]+\.js)"', r.text):
                queue.append(str(r.url.join(m)))
    bundles = {}
    while queue and len(seen_js) < 150:
        u = queue.pop(0)
        if u in seen_js or "worshiptools" not in httpx.URL(u).host and "worship.tools" not in httpx.URL(u).host:
            continue
        seen_js.add(u)
        try:
            r = wt._http.get(u)
        except httpx.HTTPError:
            continue
        if r.status_code != 200:
            continue
        txt = r.text
        bundles[u] = txt
        base = r.url
        for m in set(re.findall(r"""["'`]((?:\.{0,2}/)?[\w./-]*?[\w-]+\.[0-9a-f]{6,}\.(?:chunk\.)?js)["'`]""", txt)):
            queue.append(str(base.join(m)))
        for m in set(re.findall(r"""["'`](/?(?:static|assets|js|build|dist)/[\w./-]+\.js)["'`]""", txt)):
            queue.append(str(base.join(m)))
    out(f"      fetched {len(bundles)} js files, total {sum(len(t) for t in bundles.values())} chars")
    for u, t in list(bundles.items())[:60]:
        out(f"        {httpx.URL(u).path} {len(t)}")
    alltxt = "\n".join(bundles.values())
    hosts = Counter(re.findall(r"https?://[a-z0-9.-]+\.[a-z]{2,}", alltxt))
    out("      hosts:", dict(hosts.most_common(60)))
    ctx = Counter()
    for m in re.finditer(r"""account/|/v1/|accounts/""", alltxt):
        s = alltxt[max(0, m.start() - 70): m.end() + 110].replace("\n", " ")
        ctx[s] += 1
    out(f"      {len(ctx)} unique 'account/' or '/v1/' contexts")
    for s, n in sorted(ctx.items()):
        out(f"CTX  {s}")
    # string literals that look like API paths
    lits = set(re.findall(r"""["'`](/?(?:v1/)?(?:account|accounts|config|firebase|user|users|me|auth|public|admin)[/\w${}.:?=&-]*)["'`]""", alltxt))
    for l in sorted(lits):
        out(f"LIT  {l}")
    coll = Counter(re.findall(r"""collection\(\s*[\w.]+\s*,\s*["'`]([^"'`]+)["'`]""", alltxt))
    coll.update(re.findall(r"""\.collection\(\s*["'`]([^"'`]+)["'`]""", alltxt))
    coll.update(re.findall(r"""\.doc\(\s*["'`]([^"'`]+)["'`]""", alltxt))
    out("      firestore collection()/doc() literals:", dict(coll))
    meth = Counter()
    for m in re.finditer(r"""\b(get|post|put|patch|delete|del)\s*\(\s*[`"']([^`"']{2,120})[`"']""", alltxt, re.I):
        if "/" in m.group(2):
            meth[f"{m.group(1).upper()} {m.group(2)}"] += 1
    for k in sorted(meth):
        out(f"METH {k}")
    for m in re.finditer(r"""method\s*:\s*["'](POST|PUT|PATCH|DELETE|GET)["']""", alltxt):
        out("MCTX " + alltxt[max(0, m.start() - 160): m.end() + 40].replace("\n", " "))

# ========================================================================= rest
if "rest" in SECTIONS:
    out("\n===== REST DISCOVERY (GET only) =====")
    acct_paths = """people person persons user users member members team teams role roles position positions
    roster rosters schedule schedules availability blockout blockouts unavailable files file folders folder media
    tags tag templates template service-templates service/{svc} song/{song} songs services arrangements keys setlists
    reports report usage song-usage ccli notifications settings integrations chat messages calendar ical events event
    meta meta/song-tags meta/tags meta/roles meta/teams meta/positions meta/service-types meta/song-keys meta/keys
    meta/people-tags meta/custom-fields meta/settings meta/locations locations rooms resources groups group
    volunteers invites invitations requests logs activity history stats dashboard billing subscription plan license
    licenses planning-center pco import export attachments documents cuelist cuelists items elements service-items
    song/{song}/arrangements song/{song}/files service/{svc}/roles service/{svc}/people service/{svc}/items service/{svc}/files
    people/me user/me me profile account permissions""".split()
    svc = next((s.get("id") for s in services if s.get("songs")), "x")
    song = (songs[0].get("id") if songs else "x")
    for p in acct_paths:
        p2 = p.replace("{svc}", str(svc)).replace("{song}", str(song))
        st, body = raw_get(p2, {"rows": 2, "start": 0})
        n = ((body.get("response") or body) if isinstance(body, dict) else {}).get("numFound") if isinstance(body, dict) else None
        out(f"REST account/{{id}}/{p} -> {st} numFound={n} shape={shape(body, max_depth=2)[:600] if st < 400 else ''}")
    glob_paths = """me user users/me user/me account accounts account/{acct} config config/firebase firebase/token
    session auth/me profile settings notifications version status health ping public songs song ccli""".split()
    for p in glob_paths:
        st, body = raw_get(p.replace("{acct}", ACCOUNT), glob=True)
        out(f"REST /v1/{p} -> {st} shape={shape(body, max_depth=2)[:600] if st < 400 else ''}")

# ==================================================================== firestore
if "firestore" in SECTIONS:
    out("\n===== FIRESTORE =====")
    fb = step("firebase login", wt._firebase_login)
    if fb:
        import base64

        try:
            payload = fb["idToken"].split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            out("      idToken claim keys:", sorted(claims), "custom claims shape:", shape(claims.get("claims") or {k: v for k, v in claims.items() if k not in ("iss", "aud", "auth_time", "user_id", "sub", "iat", "exp", "email", "firebase", "uid", "name")}, max_depth=2))
        except Exception as e:
            out("      claims decode failed", e)
        cfg = wt._unwrap(wt.request("GET", "config/firebase"))
        out("      firebase config keys:", sorted(cfg) if isinstance(cfg, dict) else cfg)
        root = f"{FIRESTORE_ORIGIN}/v1/projects/{fb['projectId']}/databases/(default)/documents"
        AH = {"Authorization": f"Bearer {fb['idToken']}"}

        def list_ids(docpath):
            url = f"{root}/{docpath}:listCollectionIds" if docpath else f"{root}:listCollectionIds"
            r = wt._http.post(url, headers=AH, json={"pageSize": 100})
            return r.status_code, (r.json().get("collectionIds") if r.status_code == 200 else r.text[:150])

        def count(coll_path):
            parent, _, cid = coll_path.rpartition("/")
            url = f"{root}/{parent}:runAggregationQuery" if parent else f"{root}:runAggregationQuery"
            r = wt._http.post(url, headers=AH, json={"structuredAggregationQuery": {"structuredQuery": {"from": [{"collectionId": cid}]}, "aggregations": [{"alias": "n", "count": {}}]}})
            if r.status_code != 200:
                return r.status_code, None
            try:
                return 200, int(r.json()[0]["result"]["aggregateFields"]["n"]["integerValue"])
            except Exception:
                return 200, "?"

        def sample(coll_path, n=2):
            r = wt._http.get(f"{root}/{coll_path}", headers=AH, params={"pageSize": n})
            if r.status_code != 200:
                return r.status_code, None
            docs = r.json().get("documents") or []
            from worshiptools.client import decode_firestore_fields
            return 200, [decode_firestore_fields(d.get("fields", {})) for d in docs]

        st, ids = list_ids("")
        out(f"      root listCollectionIds -> {st} {ids}")
        st, ids = list_ids(f"accounts/{ACCOUNT}")
        out(f"      accounts/{{id}} listCollectionIds -> {st} {ids}")
        r = wt._http.get(f"{root}/accounts/{ACCOUNT}", headers=AH)
        out(f"      accounts/{{id}} doc -> {r.status_code}")
        if r.status_code == 200:
            from worshiptools.client import decode_firestore_fields
            out("      account doc shape:", shape(decode_firestore_fields(r.json().get("fields", {})), max_depth=2))
        candidates = list(ids) if isinstance(ids, list) else []
        candidates += [c for c in "cuelists songs people persons users members teams roles positions templates files media settings services events availability blockouts notifications messages chats tags arrangements setlists stages devices sessions presence logs".split() if c not in candidates]
        for c in candidates:
            sc, n = count(f"accounts/{ACCOUNT}/{c}")
            st, docs = sample(f"accounts/{ACCOUNT}/{c}")
            if st == 200 and docs:
                out(f"FS   accounts/{{id}}/{c}: count={n} doc shape={shape(docs[0], max_depth=2)[:900]}")
            else:
                out(f"FS   accounts/{{id}}/{c}: count={n} (aggr {sc}) list {st} {'empty' if docs == [] else ''}")
        # subcollections of a cuelist and a song
        if services:
            sid = next((s.get("id") for s in services if s.get("songs")), services[0].get("id"))
            out("      cuelist subcollections:", list_ids(f"accounts/{ACCOUNT}/cuelists/{sid}"))
        if songs:
            out("      song subcollections:", list_ids(f"accounts/{ACCOUNT}/songs/{songs[0].get('id')}"))
        for top in ("users", "accounts", "public", "config", "global", "songs", "presence"):
            st, docs = sample(top, 1)
            out(f"FS   /{top}: list {st} {shape(docs[0], max_depth=1)[:300] if docs else ''}")

# ====================================================== js2: request() catalogue
def _scan_literal(t, i):
    """t[i] is a quote/backtick; return (literal, end_index) with ${...} -> {}."""
    q = t[i]
    j, outp, depth = i + 1, [], 0
    while j < len(t):
        c = t[j]
        if depth == 0 and c == "\\":
            outp.append(t[j:j + 2])
            j += 2
            continue
        if q == "`" and depth == 0 and t.startswith("${", j):
            depth = 1
            j += 2
            outp.append("{}")
            continue
        if depth:
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            j += 1
            continue
        if c == q:
            return "".join(outp), j
        outp.append(c)
        j += 1
    return "".join(outp), j


def catalogue(alltxt):
    found = {}
    for m in re.finditer(r"""\bpath\s*:\s*(?=[`"'])""", alltxt):
        lit, end = _scan_literal(alltxt, m.end())
        if "/" not in lit or len(lit) > 200:
            continue
        win_b = alltxt[max(0, m.start() - 400): m.start()]
        win_a = alltxt[end: end + 300]
        meth = re.findall(r"""method\s*:\s*["'`](\w+)["'`]""", win_b[-200:] + win_a[:200])
        method = (meth[0] if meth else "GET?").upper()
        fn = re.findall(r"""(?:^|[;,}\s])(?:async\s+)?([A-Za-z_]\w{2,})\s*\([^()]{0,120}\)\s*\{""", win_b)
        keys = re.findall(r"""\b(params|data|query|body)\s*:""", win_a[:200])
        found.setdefault((method, lit), set()).update([f"fn={fn[-1]}" if fn else "fn=?"] + [f"has_{x}" for x in keys])
    return found


CHUNK_MAP = re.compile(r'\{((?:"[\w~-]+":"[0-9a-f]{8}",?){3,})\}')
JS_CAT = {}
if "js2" in SECTIONS:
    out("\n===== JS2: request catalogue =====")
    wt.login()
    r = wt._http.get(PLANNING_ORIGIN + "/app")
    queue = [str(r.url.join(m)) for m in re.findall(r"""(?:src|href)=["']([^"']+\.js)["']""", r.text)]
    seen, bundles = set(), {}
    while queue and len(seen) < 200:
        u = queue.pop(0)
        if u in seen or "worshiptools.com" not in u:
            continue
        seen.add(u)
        rr = wt._http.get(u)
        if rr.status_code != 200:
            continue
        bundles[u] = rr.text
        for mm in set(re.findall(r"""["'`]((?:\.{0,2}/)?[\w./-]*?[\w~-]+\.[0-9a-f]{6,}\.js)["'`]""", rr.text)):
            queue.append(str(rr.url.join(mm)))
        for mm in CHUNK_MAP.finditer(rr.text):
            for name, h in re.findall(r'"([\w~-]+)":"([0-9a-f]{8})"', mm.group(1)):
                queue.append(str(rr.url.join(f"/app/static/js/{name}.{h}.js")))
    out(f"      fetched {len(bundles)} js files")
    for u in bundles:
        out(f"        {httpx.URL(u).path}")
    alltxt = "\n".join(bundles.values())
    JS_CAT = catalogue(alltxt)
    for (meth, lit), info in sorted(JS_CAT.items(), key=lambda x: (x[0][1], x[0][0])):
        out(f"REQ  {meth:6} {lit}   [{', '.join(sorted(info))}]")
    out(f"      {len(JS_CAT)} distinct request paths")
    pats = (r"collection\(\s*[`\"'](threads|messages|users|lastRead|slides|devices|people)[`\"']",
            r"\bpast\s*:", r"\btoday\s*:", r"[`\"'][\w]+_(?:s|ss|i|is|dt|dts|b|t|l)\s+(?:asc|desc)[`\"']",
            r"calendarFeed", r"\.ics\b", r"fq\s*:")
    for pat in pats:
        hits = Counter()
        for m in re.finditer(pat, alltxt):
            hits[alltxt[max(0, m.start() - 160): m.end() + 160].replace("\n", " ")] += 1
        out(f"      pattern {pat!r}: {len(hits)} contexts")
        for h in list(hits)[:25]:
            out(f"PCTX {h}")

# ================================================ rest2: endpoints found in JS
if "rest2" in SECTIONS:
    out("\n===== REST2: GET endpoints found in the web app JS =====")
    from datetime import date, timedelta

    today = date.today().isoformat()
    st, user = raw_get("user", glob=True)
    uid = user.get("id") if isinstance(user, dict) else None
    st, accts = raw_get(f"account/{ACCOUNT}", glob=True)
    org = accts.get("org") if isinstance(accts, dict) else None
    out("      account.access shape:", shape((accts or {}).get("access"), max_depth=2), " product.plan len:", len(str(((accts or {}).get("product") or {}).get("name", ""))))
    out("      product flags:", {k: v for k, v in ((accts or {}).get("product") or {}).items() if isinstance(v, (bool, int)) and k != "id"})

    def show(label, path, params=None, glob=False, maxlen=900):
        st, body = raw_get(path, params, glob=glob)
        n = None
        if isinstance(body, dict):
            resp = body.get("response") if isinstance(body.get("response"), dict) else body
            n = resp.get("numFound")
        out(f"REST2 {label} -> {st} numFound={n} shape={shape(body, max_depth=3)[:maxlen] if st < 400 else str(body)[:120]}")
        return st, body

    # services: past handling and filters
    for past in (None, "include", "only", "hidden", "all"):
        p = {"rows": 1, "start": 0, "today": today}
        if past:
            p["past"] = past
        show(f"service past={past} (with today)", "service", p)
    show("service past=include, no today", "service", {"rows": 1, "past": "include"})
    tid = next(iter(types), "")
    show("service type=(id) past=include", "service", {"rows": 1, "past": "include", "type": f"({tid})"})
    d0, d1 = (date.today() - timedelta(days=60)).isoformat(), date.today().isoformat()
    show("service fq times_ss range past=include", "service", {"rows": 1, "past": "include", "fq": f"times_ss:[{d0} TO {d1} ]"})
    sid_song = (songs[0].get("id") if songs else "")
    used = next((s for s in songs if s.get("lastUsed")), None)
    if used:
        show("service song=<id> past=only (song uses)", "service", {"rows": 3, "past": "only", "today": today, "song": used["id"]})
    # songs: solr filters
    show("song sort=name_s asc", "song", {"rows": 1, "sort": "name_s asc"})
    show("song fq uses_ss last 90d", "song", {"rows": 3, "fq": f"uses_ss:[{(date.today() - timedelta(days=90)).isoformat()} TO {today}T23:59:59]"})
    show("song fq key_s:G", "song", {"rows": 1, "fq": "key_s:G"})
    show("song fq tempo_i:[60 TO 90]", "song", {"rows": 1, "fq": "tempo_i:[60 TO 90]"})
    show("song sort=lastUsed? (uses_ss desc)", "song", {"rows": 1, "sort": "uses_ss desc"})
    # people / dashboard / roles
    show("people", "people")
    show("people q=a", "people", {"q": "a"})
    show("user/planning/dashboard", "user/planning/dashboard", {"today": today}, glob=True)
    if uid:
        show("people/{me}/services", f"people/{uid}/services", {"today": today, "limit[past]": 3, "limit[future]": 3})
    show("user/meta/blockout-dates", "user/meta/blockout-dates", glob=True)
    show("meta/time-zone", "meta/time-zone")
    show("meta/roles", "meta/roles")
    svc = next((s.get("id") for s in services if s.get("songs")), None) or (services[0].get("id") if services else "x")
    show("service/{id}", f"service/{svc}", maxlen=1500)
    show("service/{id}/people (GET)", f"service/{svc}/people")
    show("bible", "bible")
    show("integration/loop", "integration/loop")
    if sid_song:
        show("song/{id} (REST)", f"song/{sid_song}")
        show("song/new (GET only)", "song/new")
    show("/org", "org", glob=True)
    show("/rights", "rights", glob=True)
    show("/config/ccli", "config/ccli", glob=True)
    if org:
        show("/org/{org}/account/{acct}/user", f"org/{org}/account/{ACCOUNT}/user", {"rows": 2}, glob=True)
        if uid:
            show("/org/{org}/account/{acct}/user/{me}", f"org/{org}/account/{ACCOUNT}/user/{uid}", glob=True)
        show("/org/{org}/account/{acct}/activity", f"org/{org}/account/{ACCOUNT}/activity", {"rows": 3}, glob=True, maxlen=1500)
        st, body = raw_get(f"org/{org}/account/{ACCOUNT}/activity", {"rows": 200}, glob=True)
        if st == 200 and isinstance(body, dict):
            docs = (body.get("response") or {}).get("docs") or []
            out("      activity app_s:", Counter(d.get("app_s") for d in docs), " type-ish fields:", {k: Counter(str(d.get(k)) for d in docs).most_common(12) for k in ("type_s", "doctype_s", "event_s", "action_s") if any(k in d for d in docs) and k != "action_s"})
    for g in ("persons", "songs", "integration/loop/search"):
        show(f"/{g}", g, {"q": "grace", "rows": 1}, glob=True)
    out("      SKIPPED (side effects or secrets): /org/{org}/integration/ccli (returns CCLI token), user/{id}/welcome (sends email), integration/rehearse/auth (mints token)")

    # Firestore read-only extras
    fb = wt._firebase_login()
    root = f"{FIRESTORE_ORIGIN}/v1/projects/{fb['projectId']}/databases/(default)/documents"
    AH = {"Authorization": f"Bearer {fb['idToken']}"}
    from worshiptools.client import decode_firestore_fields

    def fs_list(path, n=3):
        r = wt._http.get(f"{root}/{path}", headers=AH, params={"pageSize": n})
        docs = r.json().get("documents") or [] if r.status_code == 200 else []
        return r.status_code, [decode_firestore_fields(d.get("fields", {})) for d in docs]

    for s in [x for x in services if x.get("roleStatus", {}).get("accepted")][:1] + services[:1]:
        st, docs = fs_list(f"accounts/{ACCOUNT}/cuelists/{s['id']}/people", 50)
        out(f"FS2  cuelists/{{id}}/people -> {st} n={len(docs)} roleStatus={s.get('roleStatus')} shape={shape(docs[0], max_depth=2) if docs else ''}")
        if docs:
            out("      status values:", Counter(str(d.get("status")) for d in docs))
    if uid:
        r = wt._http.get(f"{root}/users/{uid}", headers=AH)
        out(f"FS2  users/{{me}} -> {r.status_code} {shape(decode_firestore_fields(r.json().get('fields', {})), max_depth=2) if r.status_code == 200 else ''}")
        q = {"structuredQuery": {"from": [{"collectionId": "threads"}], "where": {"compositeFilter": {"op": "AND", "filters": [
            {"fieldFilter": {"field": {"fieldPath": "users"}, "op": "ARRAY_CONTAINS", "value": {"stringValue": uid}}},
            {"fieldFilter": {"field": {"fieldPath": "account"}, "op": "EQUAL", "value": {"stringValue": ACCOUNT}}}]}}, "limit": 50}}
        r = wt._http.post(f"{root}:runQuery", headers=AH, json=q)
        rows = [x["document"] for x in r.json() if "document" in x] if r.status_code == 200 else []
        out(f"FS2  threads (my chats) runQuery -> {r.status_code} n={len(rows)} shape={shape(decode_firestore_fields(rows[0].get('fields', {})), max_depth=2) if rows else str(r.text)[:150]}")
    st, docs = fs_list(f"accounts/{ACCOUNT}/media", 300)
    if docs:
        out("      media types:", Counter((d.get("data") or {}).get("type") for d in docs), "tags:", Counter(t.get("tag") for d in docs for t in ((d.get("data") or {}).get("tags") or [])).most_common(15))
    st, docs = fs_list(f"accounts/{ACCOUNT}/templates", 50)
    if docs:
        out("      template types:", Counter(d.get("type") for d in docs), "names:", [d.get("name") for d in docs][:30])

# ============================================ verify: fixes + new client methods
if "verify" in SECTIONS:
    out("\n===== VERIFY: fixed behaviour and new read-only methods =====")
    allsvc = step("services(upcoming_only=False) [fixed]", lambda: wt.services(upcoming_only=False)) or []
    up = wt.services()
    check("all services > upcoming (past included)", len(allsvc) > len(up), f"all={len(allsvc)} upcoming={len(up)}")
    check("service_detail(bad) -> None [fixed]", wt.service_detail("doesnotexist000") is None)
    legacy = next((s for s in songs if not s.get("key")), None)
    if legacy:
        sd = wt.song_detail(legacy["id"])
        out(f"      legacy-ish song: charts={len(sd['chart_links'])} chord_pro={len(sd['chord_pro'])} slides={len(sd['slides'])}")
    n_chart = n_cp = 0
    for s in songs[:60]:
        sd = wt.song_detail(s["id"]) or {}
        n_chart += bool(sd.get("chart_links"))
        n_cp += bool(sd.get("chord_pro"))
    out(f"      of first 60 songs: with chart links={n_chart}, with chordPro={n_cp}")
    info = step("account_info", wt.account_info) or {}
    out("      account_info keys:", sorted(info))
    ppl = step("people", wt.people) or []
    out(f"      people={len(ppl)} with blockouts={sum(1 for p in ppl if p.get('blockoutDates'))}")
    rl = step("roles", wt.roles) or []
    out(f"      teams={len(rl)} roles={sum(len(t.get('roles') or []) for t in rl)} team names={[t.get('name') for t in rl]}")
    target = next((s for s in up if s.get("songs")), None)
    if target:
        sp = step("service_plan", lambda: wt.service_plan(target["id"])) or {}
        its = sp.get("items") or []
        out(f"      service_plan items={len(its)} with song={sum(1 for i in its if i.get('song'))} with key={sum(1 for i in its if i.get('key'))} types={Counter(i.get('type') for i in its)}")
        sd = wt.service_detail(target["id"])
        check("service_plan keys == service_detail keys", [i.get("key") for i in its if i.get("song")] == [i.get("key") for i in sd["items"] if i.get("song_id")],
              f"rest={[i.get('key') for i in its if i.get('song')]} fs={[i.get('key') for i in sd['items'] if i.get('song_id')]}")
    check("service_plan(bad) -> None", wt.service_plan("doesnotexist000") is None)
    for s_ in [x for x in up if x.get("songs")][:3]:
        sp = wt.service_plan(s_["id"]) or {}
        sd = wt.service_detail(s_["id"]) or {"items": []}
        rest = [(i.get("key"), (i.get("song") or {}).get("defaultKey")) for i in sp.get("items") or [] if i.get("song")]
        fs = [i.get("key") for i in sd["items"] if i.get("song_id")]
        out(f"      key check: rest(key,defaultKey)={rest} firestore override={fs}")
        check("REST key == Firestore override or song default", all(r[0] == (f or r[1]) for r, f in zip(rest, fs)))
    teamsvc = next((s for s in up if (s.get("roleStatus") or {}).get("accepted")), None)
    if teamsvc:
        tm = step("service_team", lambda: wt.service_team(teamsvc["id"])) or []
        rs = teamsvc["roleStatus"]
        check("service_team size == roleStatus total", len(tm) == sum(rs.values()), f"team={len(tm)} roleStatus={rs}")
        role_names = {r["id"]: r["name"] for t in rl for r in (t.get("roles") or [])}
        out("      roles on that service:", Counter(role_names.get(m.get("role"), "?") for m in tm))
    out("      upcoming services roster fill (accepted/declined/waiting):", [tuple((s.get("roleStatus") or {}).values()) for s in up])
    ms = step("my_schedule", wt.my_schedule) or []
    out(f"      my_schedule services={len(ms)} role statuses={Counter(r.get('status') for s in ms for r in s.get('roles') or [])}")
    if ppl:
        ps = step("person_services", lambda: wt.person_services(ppl[0]["id"], 3, 3)) or {}
        out(f"      person_services past={len(ps.get('past') or [])} future={len(ps.get('future') or [])}")
    act = step("activity", lambda: wt.activity(rows=100)) or {}
    out(f"      activity numFound={act.get('numFound')} actions={Counter(str(d.get('action_s'))[:20] for d in act.get('docs') or []).most_common(10)}")
    out("      activity changes_ss sample shape:", shape(next((d.get("changes_ss") for d in act.get("docs") or [] if d.get("changes_ss")), None), max_depth=1))
    md = step("media", wt.media) or []
    out(f"      media={len(md)}  (Firestore pagination ok if > 300)")
    tp = step("templates", wt.templates) or []
    out(f"      templates={len(tp)}")
    # Solr filters as arrays (the web app sends fq as a list)
    from datetime import date, timedelta

    t0 = (date.today() - timedelta(days=365)).isoformat()
    for label, params in (("fq list", [("fq", f"uses_ss:[{t0} TO {date.today().isoformat()}T23:59:59]")]),
                          ("fq[] list", [("fq[]", f"uses_ss:[{t0} TO {date.today().isoformat()}T23:59:59]")]),
                          ("fq[] key_s", [("fq[]", "key_s:G")]),
                          ("q=key:G", [("q", "G")])):
        st, body = raw_get("song", params + [("rows", "3"), ("sort", "name_s asc")])
        n = (body.get("response") or {}).get("numFound") if isinstance(body, dict) else None
        out(f"      song {label} -> {st} numFound={n}")
    st, body = raw_get("song", {"rows": 400})
    docs = (body.get("response") or {}).get("docs") or [] if isinstance(body, dict) else []
    yr = (date.today() - timedelta(days=365)).isoformat()
    out(f"      songs used in last 365d (from services map): {sum(1 for d in docs if any(t >= yr for v in (d.get('services') or {}).values() for t in v))}")
    out(f"      songs with tempo={sum(1 for d in docs if d.get('tempo'))} tags={sum(1 for d in docs if d.get('tags'))} chordpro={sum(1 for d in docs if d.get('hasChordPro'))} key={sum(1 for d in docs if d.get('key'))}")
    top = Counter({d.get("name"): sum(len(v) for v in (d.get("services") or {}).values()) for d in docs}).most_common(10)
    out("      top 10 songs by plays:", top)

out(f"\nSUMMARY pass={RESULTS['pass']} fail={RESULTS['fail']}")
