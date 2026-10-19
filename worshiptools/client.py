"""Client for the private WorshipTools web API.

WorshipTools has no public API. This client talks to the same endpoints the
WorshipTools web app (planning.worshiptools.com) uses, signing in with a normal
account email and password. Endpoints can change without notice.
"""

from __future__ import annotations

import threading
from typing import Any, Iterator, Mapping
from urllib.parse import quote

import httpx

PLANNING_ORIGIN = "https://planning.worshiptools.com"
AUTH_ORIGIN = "https://auth.worshiptools.com"
API_ORIGIN = "https://api.worship.tools"
FIRESTORE_ORIGIN = "https://firestore.googleapis.com"
FIREBASE_SIGN_IN = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken"

# Login redirects may only bounce between WorshipTools hosts.
_LOGIN_HOSTS = {"planning.worshiptools.com", "auth.worshiptools.com", "www.worshiptools.com", "api.worship.tools"}
_REDIRECTS = {301, 302, 303, 307, 308}
_MAX_REDIRECTS = 8
_MAX_PAGES = 200


class WorshipToolsError(Exception):
    """Something went wrong talking to WorshipTools."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AuthError(WorshipToolsError):
    """Login failed or the token was rejected."""


class WorshipToolsClient:
    def __init__(
        self,
        email: str,
        password: str,
        account_id: str,
        *,
        http: httpx.Client | None = None,
        timeout: float = 20.0,
    ) -> None:
        if not (email and password and account_id):
            raise ValueError("email, password and account_id are all required")
        self.email = email
        self._password = password
        self.account_id = account_id
        self._http = http or httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; C3DestinyTech/1.0)",
                "Accept": "application/json, text/plain, */*",
            },
        )
        self._token: str | None = None
        self._firebase: dict[str, str] | None = None  # {"projectId", "idToken"}
        self._lock = threading.Lock()

    def close(self) -> None:
        self._http.close()

    # ------------------------------------------------------------------ login

    def login(self, force: bool = False) -> str:
        """Sign in and return the API bearer token (the weAuthToken cookie)."""
        with self._lock:
            if self._token and not force:
                return self._token
            self._http.cookies.clear()
            self._firebase = None
            try:
                # Opening the app starts the OAuth flow and sets session cookies.
                self._follow("GET", f"{PLANNING_ORIGIN}/app")
                resp = self._follow(
                    "POST",
                    f"{AUTH_ORIGIN}/login",
                    data={"email": self.email, "password": self._password},
                )
            except httpx.HTTPError as exc:
                raise AuthError(f"login request failed: {exc}") from exc
            token = self._http.cookies.get("weAuthToken") or resp.cookies.get("weAuthToken")
            if not token:
                raise AuthError("login did not return a token; check email and password")
            self._token = token
            return token

    def _follow(self, method: str, url: str, data: Mapping[str, str] | None = None) -> httpx.Response:
        """Send a request and follow redirects, but only between WorshipTools hosts.

        The password is only ever sent to the first URL; it is never replayed
        to a redirect target.
        """
        current = httpx.URL(url)
        for _ in range(_MAX_REDIRECTS + 1):
            if current.scheme != "https" or current.host not in _LOGIN_HOSTS:
                raise AuthError(f"login redirected to an unexpected host: {current.host}")
            resp = self._http.request(method, current, data=data)
            if resp.status_code not in _REDIRECTS:
                return resp
            location = resp.headers.get("Location")
            if not location:
                raise AuthError("login redirect had no Location header")
            current = resp.url.join(location)
            if data is not None and resp.status_code in (307, 308):
                raise AuthError("refusing to resend the password to a redirect target")
            method, data = "GET", None
        raise AuthError("too many login redirects")

    # ----------------------------------------------------------- REST requests

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        """Call api.worship.tools/v1/<path>. Re-logs in once on a 401."""
        self.login()
        url = f"{API_ORIGIN}/v1/{path.lstrip('/')}"
        extra_headers = kwargs.pop("headers", {})
        for attempt in (1, 2):
            headers = {
                "Authorization": f"Bearer {self._token}",
                "Origin": PLANNING_ORIGIN,
                **extra_headers,
            }
            resp = self._http.request(method, url, headers=headers, **kwargs)
            if resp.status_code == 401 and attempt == 1:
                self.login(force=True)
                continue
            if resp.status_code == 401:
                raise AuthError("WorshipTools rejected the token after a fresh login")
            if resp.status_code >= 400:
                raise WorshipToolsError(
                    f"{method} /v1/{path} returned {resp.status_code}: {resp.text[:300]}", resp.status_code
                )
            if not resp.content:
                return None
            return resp.json()
        raise AssertionError("unreachable")

    def account_get(self, endpoint: str, params: Mapping[str, Any] | None = None) -> Any:
        """GET /v1/account/<account_id>/<endpoint>."""
        return self.request("GET", f"account/{self.account_id}/{endpoint.lstrip('/')}", params=params)

    @staticmethod
    def _unwrap(payload: Any) -> Any:
        # List responses come back as {"response": {"docs": [...], "numFound": n}}
        # or sometimes without the "response" wrapper.
        if isinstance(payload, dict) and isinstance(payload.get("response"), dict):
            return payload["response"]
        return payload

    def paginate(self, endpoint: str, params: Mapping[str, Any] | None = None, page_size: int = 100) -> Iterator[dict]:
        """Yield every item from a paged list endpoint (Solr-style rows/start)."""
        start = 0
        for _ in range(_MAX_PAGES):
            page = self._unwrap(self.account_get(endpoint, {**(params or {}), "rows": page_size, "start": start}))
            if isinstance(page, list):  # unpaged list
                yield from page
                return
            docs = page.get("docs") or page.get("data") or []
            yield from docs
            start += len(docs)
            total = page.get("numFound")
            if not docs or not isinstance(total, int) or start >= total:
                return
        raise WorshipToolsError(f"{endpoint}: stopped after {_MAX_PAGES} pages")

    # ------------------------------------------------------------- endpoints

    def services(self, *, upcoming_only: bool = True, today: str | None = None, limit: int | None = None) -> list[dict]:
        """List services (the planning "events"), soonest first.

        WorshipTools hides past services unless asked: with no "past" parameter
        the list only holds upcoming ones, so the full history needs past=include.
        """
        from datetime import date

        params: dict[str, Any] = {
            "sort": "times_ss asc",
            "past": "hidden" if upcoming_only else "include",
            "today": today or date.today().isoformat(),
        }
        out = []
        for item in self.paginate("service", params):
            out.append(item)
            if limit and len(out) >= limit:
                break
        return out

    def songs(self) -> list[dict]:
        """List every song in the account's library."""
        return list(self.paginate("song"))

    def service_types(self) -> dict[str, str]:
        """Return {service_type_id: name}."""
        payload = self._unwrap(self.account_get("meta/service-types"))
        if isinstance(payload, dict):
            payload = payload.get("docs") or payload.get("data") or []
        return {str(t["id"]): t.get("name", "") for t in payload if isinstance(t, dict) and "id" in t}

    def upload_files(self, files: list[tuple[str, bytes, str]], fields: Mapping[str, Any] | None = None) -> Any:
        """Upload files to the account's file library. files = [(name, bytes, mime)]."""
        if len(files) == 1:
            name, content, mime = files[0]
            multipart = [("file", (name, content, mime))]
        else:
            multipart = [("files[]", (n, c, m)) for n, c, m in files]
        return self.request("POST", f"account/{self.account_id}/files", files=multipart, data=dict(fields or {}))

    # ------------------------------------------- Firestore (service details)

    def _firebase_login(self) -> dict[str, str]:
        if self._firebase:
            return self._firebase
        config = self._unwrap(self.request("GET", "config/firebase"))
        custom = self._unwrap(self.request("GET", "firebase/token"))
        if not config.get("apiKey") or not config.get("projectId") or not custom.get("token"):
            raise WorshipToolsError("Firebase config or token missing from WorshipTools response")
        resp = self._http.post(
            FIREBASE_SIGN_IN,
            params={"key": config["apiKey"]},
            json={"token": custom["token"], "returnSecureToken": True},
        )
        if resp.status_code >= 400 or not resp.json().get("idToken"):
            raise AuthError(f"Firebase sign-in failed: {resp.status_code}")
        self._firebase = {"projectId": config["projectId"], "idToken": resp.json()["idToken"]}
        return self._firebase

    def document(self, collection: str, doc_id: str) -> dict | None:
        """Read accounts/<account>/<collection>/<doc_id> from Firestore, decoded to plain JSON."""
        for attempt in (1, 2):
            fb = self._firebase_login()
            url = (
                f"{FIRESTORE_ORIGIN}/v1/projects/{_seg(fb['projectId'])}/databases/(default)/documents/"
                f"accounts/{_seg(self.account_id)}/{_seg(collection)}/{_seg(doc_id)}"
            )
            resp = self._http.get(url, headers={"Authorization": f"Bearer {fb['idToken']}"})
            if resp.status_code == 404:
                return None
            if resp.status_code in (401, 403) and attempt == 1:
                self._firebase = None
                continue
            if resp.status_code >= 400:
                raise WorshipToolsError(f"Firestore {collection} returned {resp.status_code}", resp.status_code)
            return decode_firestore_fields(resp.json().get("fields", {}))
        raise AssertionError("unreachable")

    @staticmethod
    def _content(doc: dict) -> dict:
        # Firestore documents keep their content under "data", next to
        # bookkeeping fields (name, user, post, mod).
        return doc["data"] if isinstance(doc.get("data"), dict) else doc

    def service_detail(self, service_id: str) -> dict | None:
        """Run sheet for a service: its cues (items and songs in order) with per-song keys.

        Returns None when the service does not exist.
        """
        doc = self.document("cuelists", service_id)
        if doc is None:
            return None
        content = self._content(doc)
        meta = content.get("songMeta") or {}
        items = []
        for cue in content.get("cues") or []:
            fg = cue.get("cue_foreground") or {}
            entry = {
                "cue_id": cue.get("cue_id"),
                "type": fg.get("type") or cue.get("cue_type") or None,
                "title": cue.get("cue_name") or cue.get("displayName") or None,
            }
            if fg.get("type") == "text":  # song cues hold the song id in "text"
                entry["song_id"] = fg.get("text")
                override = (meta.get(str(cue.get("cue_id"))) or {}).get("key")
                entry["key"] = override
                entry["key_override"] = bool(override)
            items.append(entry)
        self._fill_default_keys(service_id, items)
        service = doc.get("service") or {}
        return {
            "id": service_id,
            "title": content.get("cuelist_title") or doc.get("name") or None,
            "notes": service.get("notes") or None,
            "times": service.get("times"),
            "items": items,
            "raw": doc,
        }

    def _fill_default_keys(self, service_id: str, items: list[dict]) -> None:
        # Firestore songMeta only stores a key when it differs from the song's
        # default; the REST service view resolves the planned key for every song.
        song_items = [i for i in items if i.get("song_id")]
        if not any(i.get("key") is None for i in song_items):
            return
        try:
            plan = self.service_plan(service_id) or {}
        except WorshipToolsError:
            return
        planned = [i for i in plan.get("items") or [] if i.get("song")]
        if len(planned) != len(song_items):
            return
        for item, p in zip(song_items, planned):
            if item.get("key") is None:
                item["key"] = p.get("key") or (p.get("song") or {}).get("defaultKey")

    def song_detail(self, song_id: str) -> dict | None:
        """Full song: name, artist, CCLI, copyright, default key, slides (lyrics) and chart links."""
        doc = self.document("songs", song_id)
        if doc is None:
            return None
        content = self._content(doc)
        return {
            "id": song_id,
            "name": doc.get("name") or content.get("name"),
            "artist": content.get("text_artist"),
            "ccli": content.get("text_ccli"),
            "copyright": content.get("text_copyright"),
            "default_key": content.get("defaultKey"),
            "order": content.get("order") or [],
            "slides": _sorted_slides(content.get("slides") or []),
            # Newer songs keep chart links in data.musicStandLinks, older ones in a top-level "links".
            "chart_links": content.get("musicStandLinks") or doc.get("links") or content.get("links") or [],
            "chord_pro": [c.get("chordPro") for c in (doc.get("chordPro") or content.get("chordPro") or []) if isinstance(c, dict)],
            "raw": doc,
        }


    # ------------------------------------- read-only endpoints found in probing
    # Confirmed working against the live service by tools/probe.py (read-only).

    def account_info(self) -> dict:
        """The account record: name, org id, plan/product flags, your access level."""
        return self.request("GET", f"account/{_seg(self.account_id)}")

    def people(self, query: str | None = None) -> list[dict]:
        """People in the account: id, firstName, lastName, avatar, blockoutDates."""
        return self.account_get("people", {"q": query} if query else None) or []

    def roles(self) -> list[dict]:
        """Teams and their roles: [{id, name, archived, roles: [{id, name, archived}]}]."""
        return self.account_get("meta/roles") or []

    def service_plan(self, service_id: str) -> dict | None:
        """Service via REST: items with the song (name, artist, ccli, defaultKey) and planned key.

        Simpler than service_detail (no Firestore) and resolves song names itself.
        """
        try:
            return self.account_get(f"service/{_seg(service_id)}")
        except WorshipToolsError as exc:
            if exc.status_code in (404, 405):
                return None
            raise

    def service_team(self, service_id: str) -> list[dict]:
        """Who is rostered on a service: [{user, role, status, addedBy, notified, ...}]."""
        return self.list_documents(f"cuelists/{_seg(service_id)}/people")

    def my_schedule(self, today: str | None = None) -> list[dict]:
        """Services the signed-in user is rostered on, with their roles and status."""
        from datetime import date

        payload = self.request("GET", "user/planning/dashboard", params={"today": today or date.today().isoformat()})
        return (payload or {}).get("docs") or []

    def person_services(self, person_id: str, past: int = 5, future: int = 5, today: str | None = None) -> dict:
        """A person's recent and upcoming services: {past: [...], future: [...]}, each with roles."""
        from datetime import date

        params = {"today": today or date.today().isoformat(), "limit[past]": past, "limit[future]": future}
        return self.account_get(f"people/{_seg(person_id)}/services", params) or {}

    def activity(self, rows: int = 50, start: int = 0) -> dict:
        """Account activity log (Solr): {numFound, docs: [{time_dt, action_s, type_s, app_s, user_s, ...}]}."""
        org = self.account_info().get("org")
        if not org:
            raise WorshipToolsError("account has no org id")
        payload = self.request(
            "GET", f"org/{_seg(org)}/account/{_seg(self.account_id)}/activity", params={"rows": rows, "start": start}
        )
        return self._unwrap(payload)

    def list_documents(self, collection_path: str, page_size: int = 300) -> list[dict]:
        """List every document in accounts/<account>/<collection_path> from Firestore (decoded).

        Each item gets an "_id" key with the document id.
        """
        out: list[dict] = []
        token = None
        for _ in range(_MAX_PAGES):
            fb = self._firebase_login()
            url = (
                f"{FIRESTORE_ORIGIN}/v1/projects/{_seg(fb['projectId'])}/databases/(default)/documents/"
                f"accounts/{_seg(self.account_id)}/{collection_path}"
            )
            params: dict[str, Any] = {"pageSize": page_size}
            if token:
                params["pageToken"] = token
            resp = self._http.get(url, headers={"Authorization": f"Bearer {fb['idToken']}"}, params=params)
            if resp.status_code in (401, 403) and self._firebase is not None and not out:
                self._firebase = None
                fb = self._firebase_login()
                resp = self._http.get(url, headers={"Authorization": f"Bearer {fb['idToken']}"}, params=params)
            if resp.status_code >= 400:
                raise WorshipToolsError(f"Firestore {collection_path} returned {resp.status_code}", resp.status_code)
            body = resp.json()
            for d in body.get("documents") or []:
                item = decode_firestore_fields(d.get("fields", {}))
                item["_id"] = d.get("name", "").rsplit("/", 1)[-1]
                out.append(item)
            token = body.get("nextPageToken")
            if not token:
                return out
        raise WorshipToolsError(f"{collection_path}: stopped after {_MAX_PAGES} pages")

    def media(self) -> list[dict]:
        """Media library entries (images/videos) with tags, size and duration."""
        return self.list_documents("media")

    def templates(self) -> list[dict]:
        """Presenter text/slide/scripture/countdown/stage templates."""
        return self.list_documents("templates")

def _sorted_slides(slides: list) -> list:
    # Older songs number their slides with slide_order; keep the stored order otherwise.
    if slides and all(isinstance(s, dict) and isinstance(s.get("slide_order"), int) for s in slides):
        return sorted(slides, key=lambda s: s["slide_order"])
    return slides


def _seg(value: str) -> str:
    if not value or value in (".", ".."):
        raise ValueError("invalid path segment")
    return quote(str(value), safe="")


def decode_firestore_fields(fields: Mapping[str, Any]) -> dict:
    return {k: decode_firestore_value(v) for k, v in fields.items()}


def decode_firestore_value(value: Mapping[str, Any], depth: int = 0) -> Any:
    """Turn Firestore's typed JSON ({"stringValue": "x"}) into plain values."""
    if depth > 32:
        raise WorshipToolsError("Firestore document nested too deeply")
    if "mapValue" in value:
        return {k: decode_firestore_value(v, depth + 1) for k, v in value["mapValue"].get("fields", {}).items()}
    if "arrayValue" in value:
        return [decode_firestore_value(v, depth + 1) for v in value["arrayValue"].get("values", [])]
    if "integerValue" in value:
        return int(value["integerValue"])
    if "nullValue" in value:
        return None
    for key in ("stringValue", "booleanValue", "doubleValue", "timestampValue", "referenceValue", "bytesValue", "geoPointValue"):
        if key in value:
            return value[key]
    raise WorshipToolsError(f"unknown Firestore value type: {list(value)}")
