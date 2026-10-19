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
            return httpx.Response(404)
        return httpx.Response(599, text=f"unexpected {req.url}")

    def api(self, req):
        p = req.url.path
        q = req.url.params
        if p == "/v1/account/acct/service":
            start, rows = int(q["start"]), int(q["rows"])
            return httpx.Response(200, json={"response": {"docs": SERVICES[start:start + rows], "numFound": len(SERVICES)}})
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
        return httpx.Response(404)


def make(fake, password="pw"):
    return WorshipToolsClient("a@b.c", password, "acct", http=httpx.Client(transport=httpx.MockTransport(fake), follow_redirects=False))


def test_login_and_paginated_services():
    fake = FakeWT()
    client = make(fake)
    services = client.services(upcoming_only=False)
    assert [s["id"] for s in services] == [f"svc{i}" for i in range(5)]
    assert fake.logins == 1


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
