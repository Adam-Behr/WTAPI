"""Tests against a fake WorshipTools, built from the response shapes seen in the wild."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from worshiptools import AuthError, WorshipToolsClient
from worshiptools.client import decode_firestore_value

SERVICES = [
    {"id": f"svc{i}", "name": f"Sunday {i}", "type": "t1", "times": [f"2026-10-{20 + i}T09:00:00"], "songs": ["song1"]}
    for i in range(5)
]
PAST_SERVICES = [
    {"id": f"old{i}", "name": "", "type": "t1", "times": [f"2026-09-{10 + i}T09:00:00"], "songs": []} for i in range(3)
]


class FakeWT:
    def __init__(self, password="pw", expire_first_token=False):
        self.password = password
        self.expire_first_token = expire_first_token
        self.logins = 0
        self.calls = []

    def token(self):
        return f"tok{self.logins}"

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, str(req.url)))
        host, path = req.url.host, req.url.path
        if host == "planning.worshiptools.com" and path == "/app":
            return httpx.Response(302, headers={"Location": "https://auth.worshiptools.com/authorize?state=x"})
        if host == "auth.worshiptools.com" and path == "/authorize":
            return httpx.Response(200, text="<form>")
        if host == "auth.worshiptools.com" and path == "/login":
            form = dict(httpx.QueryParams(req.content.decode()))
            if form.get("password") != self.password:
                return httpx.Response(200, text="bad password")
            return httpx.Response(302, headers={"Location": "https://planning.worshiptools.com/auth/callback?code=c"})
        if host == "planning.worshiptools.com" and path == "/auth/callback":
            self.logins += 1
            return httpx.Response(302, headers={"Location": "/app", "Set-Cookie": f"weAuthToken={self.token()}; Path=/; Domain=worshiptools.com"})
        if host == "api.worship.tools":
            if req.headers.get("Authorization") != f"Bearer {self.token()}" or (self.expire_first_token and self.logins == 1):
                if self.expire_first_token and self.logins == 1:
                    self.expire_first_token = False
                return httpx.Response(401)
            return self.api(req)
        if host == "identitytoolkit.googleapis.com":
            assert json.loads(req.content)["token"] == "custom"
            return httpx.Response(200, json={"idToken": "fbid"})
        if host == "firestore.googleapis.com":
            assert req.headers["Authorization"] == "Bearer fbid"
            if path.endswith("/cuelists/svc0"):
                return httpx.Response(200, json={"name": "x", "fields": {
                    "name": {"stringValue": ""},
                    "service": {"mapValue": {"fields": {"notes": {"stringValue": "Bring capos"}}}},
                    "data": {"mapValue": {"fields": {
                    "cuelist_title": {"stringValue": "Sunday AM"},
                    "cues": {"arrayValue": {"values": [
                        {"mapValue": {"fields": {"cue_id": {"stringValue": "c1"}, "cue_name": {"stringValue": "Welcome"},
                                                 "cue_foreground": {"mapValue": {"fields": {"type": {"stringValue": "item"}}}}}}},
                        {"mapValue": {"fields": {"cue_id": {"stringValue": "c2"},
                                                 "cue_foreground": {"mapValue": {"fields": {"type": {"stringValue": "text"}, "text": {"stringValue": "song1"}}}}}}},
                    ]}},
                    "songMeta": {"mapValue": {"fields": {"c2": {"mapValue": {"fields": {"key": {"stringValue": "G"}}}}}}},
                    }}},
                }})
            if path.endswith("/cuelists/svc1"):
                return httpx.Response(200, json={"name": "x", "fields": {"data": {"mapValue": {"fields": {
                    "cues": {"arrayValue": {"values": [{"mapValue": {"fields": {"cue_id": {"stringValue": "c5"},
                        "cue_foreground": {"mapValue": {"fields": {"type": {"stringValue": "text"}, "text": {"stringValue": "song1"}}}}}}}]}},
                    "songMeta": {"mapValue": {"fields": {}}}}}}}})
            if path.endswith("/cuelists/blank"):
                return httpx.Response(200, json={"name": "x", "fields": {"data": {"mapValue": {"fields": {
                    "cues": {"arrayValue": {"values": [{"mapValue": {"fields": {
                        "cue_id": {"stringValue": "c9"}, "cue_name": {"stringValue": ""}, "displayName": {"stringValue": "Element"},
                        "cue_foreground": {"mapValue": {"fields": {"type": {"stringValue": ""}}}}}}}]}}}}}}})
            if path.endswith("/songs/song1"):
                return httpx.Response(200, json={"name": "x", "fields": {
                    "name": {"stringValue": "Way Maker"},
                    "data": {"mapValue": {"fields": {
                        "text_artist": {"stringValue": "Sinach"}, "text_ccli": {"stringValue": "7115744"},
                        "defaultKey": {"stringValue": "E"},
                        "slides": {"arrayValue": {"values": [{"mapValue": {"fields": {"text": {"stringValue": "You are here"}}}}]}},
                    }}},
                }})
            if path.endswith("/songs/legacy"):
                return httpx.Response(200, json={"name": "x", "fields": {
                    "name": {"stringValue": "I Surrender All"},
                    "links": {"arrayValue": {"values": [{"mapValue": {"fields": {"type": {"stringValue": "loop"}}}}]}},
                    "chordPro": {"arrayValue": {"values": [{"mapValue": {"fields": {"chordPro": {"stringValue": "[C]All"}}}}]}},
                    "data": {"mapValue": {"fields": {"slides": {"arrayValue": {"values": [
                        {"mapValue": {"fields": {"slide_order": {"integerValue": "2"}, "slide_content": {"stringValue": "b"}}}},
                        {"mapValue": {"fields": {"slide_order": {"integerValue": "1"}, "slide_content": {"stringValue": "a"}}}},
                    ]}}}}},
                }})
            if path.endswith("/cuelists/svc0/people"):
                page = req.url.params.get("pageToken")
                doc = {"name": f"projects/p/databases/(default)/documents/accounts/acct/cuelists/svc0/people/{'p2' if page else 'p1'}",
                       "fields": {"role": {"stringValue": "r1"}, "status": {"stringValue": "accepted" if page else "waiting"}}}
                return httpx.Response(200, json={"documents": [doc], **({} if page else {"nextPageToken": "n"})})
            return httpx.Response(404)
        return httpx.Response(599, text=f"unexpected {req.url}")

    def api(self, req):
        p = req.url.path
        q = req.url.params
        if p == "/v1/account/acct/service":
            # Like WorshipTools: past services are hidden unless past=include/only.
            past = q.get("past", "hidden")
            pool = {"hidden": SERVICES, "include": PAST_SERVICES + SERVICES, "only": PAST_SERVICES}[past]
            start, rows = int(q["start"]), int(q["rows"])
            return httpx.Response(200, json={"response": {"docs": pool[start:start + rows], "numFound": len(pool)}})
        if p == "/v1/account/acct/service/svc0":
            return httpx.Response(200, json={"name": "Sunday AM", "items": [{"type": "text", "song": {"name": "Way Maker"}, "key": "G"}]})
        if p == "/v1/account/acct/service/svc1":
            return httpx.Response(200, json={"items": [{"type": "song", "song": {"name": "Way Maker", "defaultKey": "E"}, "key": "E"}]})
        if p == "/v1/account/acct/people":
            return httpx.Response(200, json=[{"id": "u1", "firstName": "A", "lastName": "B", "blockoutDates": []}])
        if p == "/v1/account/acct/meta/roles":
            return httpx.Response(200, json=[{"id": "team1", "name": "Tech", "roles": [{"id": "r1", "name": "Sound"}]}])
        if p == "/v1/user/planning/dashboard":
            assert "today" in q
            return httpx.Response(200, json={"numFound": 1, "docs": [{"id": "svc0", "roles": [{"name": "Sound", "status": "accepted"}]}]})
        if p == "/v1/account/acct/people/u1/services":
            assert q["limit[past]"] == "2"
            return httpx.Response(200, json={"past": [], "future": [{"id": "svc0"}]})
        if p == "/v1/account/acct":
            return httpx.Response(200, json={"id": "acct", "org": "org1"})
        if p == "/v1/org/org1/account/acct/activity":
            return httpx.Response(200, json={"response": {"numFound": 1, "docs": [{"type_s": "song", "app_s": "Presenter"}]}})
        if p == "/v1/account/acct/song":
            return httpx.Response(200, json={"response": {"docs": [{"id": "song1", "name": "Way Maker", "artist": "Sinach", "key": "E"}], "numFound": 1}})
        if p == "/v1/account/acct/meta/service-types":
            return httpx.Response(200, json=[{"id": "t1", "name": "Sunday Service"}])
        if p == "/v1/account/acct/files":
            assert b"hello" in req.content
            return httpx.Response(200, json={"ok": True})
        if p == "/v1/config/firebase":
            return httpx.Response(200, json={"apiKey": "k", "projectId": "proj"})
        if p == "/v1/firebase/token":
            return httpx.Response(200, json={"token": "custom"})
        return httpx.Response(405)


def make(fake, password="pw"):
    return WorshipToolsClient("a@b.c", password, "acct", http=httpx.Client(transport=httpx.MockTransport(fake), follow_redirects=False))


def test_login_and_paginated_services():
    fake = FakeWT()
    client = make(fake)
    services = client.services()
    assert [s["id"] for s in services] == [f"svc{i}" for i in range(5)]
    assert fake.logins == 1


def test_all_services_include_past():
    # Live probe: without past=include WorshipTools returned 16 of 109 services.
    services = make(FakeWT()).services(upcoming_only=False)
    assert [s["id"] for s in services] == [f"old{i}" for i in range(3)] + [f"svc{i}" for i in range(5)]


def test_password_only_sent_to_login_url():
    fake = FakeWT()
    make(fake).login()
    login_posts = [c for c in fake.calls if c[0] == "POST"]
    assert login_posts == [("POST", "https://auth.worshiptools.com/login")]


def test_wrong_password_raises():
    with pytest.raises(AuthError):
        make(FakeWT(), password="nope").login()


def test_relogin_on_expired_token():
    fake = FakeWT(expire_first_token=True)
    assert make(fake).songs()[0]["name"] == "Way Maker"
    assert fake.logins == 2


def test_redirect_to_foreign_host_rejected():
    def handler(req):
        if req.url.host == "planning.worshiptools.com":
            return httpx.Response(302, headers={"Location": "https://evil.example/steal"})
        raise AssertionError("followed a foreign redirect")

    client = WorshipToolsClient("a@b.c", "pw", "acct", http=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(AuthError):
        client.login()


def test_service_types_and_detail():
    client = make(FakeWT())
    assert client.service_types() == {"t1": "Sunday Service"}
    detail = client.service_detail("svc0")
    assert detail["title"] == "Sunday AM" and detail["notes"] == "Bring capos"
    assert detail["items"][0] == {"cue_id": "c1", "type": "item", "title": "Welcome"}
    assert detail["items"][1]["song_id"] == "song1" and detail["items"][1]["key"] == "G"
    blank = client.service_detail("blank")
    assert blank["items"] == [{"cue_id": "c9", "type": None, "title": "Element"}]
    song = client.song_detail("song1")
    assert (song["name"], song["artist"], song["ccli"], song["default_key"]) == ("Way Maker", "Sinach", "7115744", "E")
    assert song["slides"] == [{"text": "You are here"}]
    assert client.song_detail("missing") is None
    assert client.service_detail("missing") is None


def test_service_detail_fills_default_key():
    # Live probe: songMeta only holds overridden keys; REST gives the planned key for every song.
    client = make(FakeWT())
    item = client.service_detail("svc1")["items"][0]
    assert item["key"] == "E" and item["key_override"] is False
    assert client.service_detail("svc0")["items"][1]["key_override"] is True


def test_legacy_song_format():
    song = make(FakeWT()).song_detail("legacy")
    assert song["chart_links"] == [{"type": "loop"}]
    assert song["chord_pro"] == ["[C]All"]
    assert [s["slide_content"] for s in song["slides"]] == ["a", "b"]


def test_error_carries_status():
    from worshiptools import WorshipToolsError

    with pytest.raises(WorshipToolsError) as exc:
        make(FakeWT()).account_get("nope")
    assert exc.value.status_code == 405


def test_read_only_extras():
    client = make(FakeWT())
    assert client.people()[0]["id"] == "u1"
    assert client.roles()[0]["roles"][0]["name"] == "Sound"
    assert client.service_plan("svc0")["items"][0]["song"]["name"] == "Way Maker"
    assert client.service_plan("nope") is None
    assert client.my_schedule()[0]["roles"][0]["status"] == "accepted"
    assert client.person_services("u1", past=2)["future"][0]["id"] == "svc0"
    assert client.activity()["docs"][0]["type_s"] == "song"
    team = client.service_team("svc0")
    assert [(m["_id"], m["status"]) for m in team] == [("p1", "waiting"), ("p2", "accepted")]


def test_upload():
    assert make(FakeWT()).upload_files([("a.txt", b"hello", "text/plain")]) == {"ok": True}


def test_firestore_decoding():
    assert decode_firestore_value({"integerValue": "3"}) == 3
    assert decode_firestore_value({"arrayValue": {}}) == []
    assert decode_firestore_value({"nullValue": None}) is None


@pytest.fixture
def api(monkeypatch, tmp_path):
    import server

    monkeypatch.setenv("API_KEY", "secret")
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    monkeypatch.setattr(server, "STATE_FILE", tmp_path / "state.json")
    client = make(FakeWT())
    monkeypatch.setattr(server, "wt", lambda: client)
    return TestClient(server.app)


def test_server_requires_key(api):
    assert api.get("/services").status_code == 401
    assert api.get("/health").status_code == 200


def test_server_new_services_remembers_seen(api, monkeypatch):
    h = {"X-API-Key": "secret"}
    first = api.get("/services/new", headers=h).json()
    assert first["first_run"] is True and first["count"] == 5
    assert first["services"][0]["type"] == "Sunday Service"
    assert first["services"][0]["name"] == "Sunday 0"
    second = api.get("/services/new", headers=h).json()
    assert second["count"] == 0 and second["first_run"] is False


def test_server_raw_passthrough(api):
    r = api.get("/raw/song?rows=1&start=0", headers={"X-API-Key": "secret"})
    assert r.json()["response"]["docs"][0]["id"] == "song1"
    r = api.get("/raw/config/firebase?global=1", headers={"X-API-Key": "secret"})
    assert r.json()["projectId"] == "proj"
    assert api.get("/raw/not-a-thing", headers={"X-API-Key": "secret"}).status_code == 404


def test_server_unknown_service_is_404(api):
    h = {"X-API-Key": "secret"}
    assert api.get("/services/missing", headers=h).status_code == 404
    assert api.get("/services/svc0", headers=h).json()["title"] == "Sunday AM"


def test_server_all_services_and_song_fields(api):
    h = {"X-API-Key": "secret"}
    assert api.get("/services?upcoming_only=false", headers=h).json()["count"] == 8
    song = api.get("/songs", headers=h).json()["songs"][0]
    assert song["name"] == "Way Maker" and "last_used" in song
