"""List the WorshipTools API calls recorded in a browser HAR file.

How to record one:
  1. Open planning.worshiptools.com in Chrome and sign in.
  2. Open DevTools (F12) > Network, tick "Preserve log".
  3. Click around the parts of WorshipTools you want to automate.
  4. Right-click the request list > "Save all as HAR".
  5. python tools/har_endpoints.py recording.har

The output lists each endpoint once with its method, query parameters and the
top-level keys of its response, with tokens and account IDs blanked out.
It is safe to share the output; do NOT share the .har file itself, because it
contains your login cookies.
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from urllib.parse import parse_qsl, urlparse

HOSTS = ("api.worship.tools", "firestore.googleapis.com", "auth.worshiptools.com")
ID_LIKE = re.compile(r"^(?=.*\d)[A-Za-z0-9_-]{12,}$")


def normalise(path: str) -> str:
    return "/".join(":id" if ID_LIKE.match(part) else part for part in path.split("/"))


def response_keys(entry: dict) -> list[str]:
    text = entry.get("response", {}).get("content", {}).get("text") or ""
    try:
        body = json.loads(text)
    except ValueError:
        return []
    if isinstance(body, dict) and isinstance(body.get("response"), dict):
        body = body["response"]
    if isinstance(body, dict):
        keys = sorted(body)
        docs = body.get("docs")
        if isinstance(docs, list) and docs and isinstance(docs[0], dict):
            keys.append("docs[]: " + ", ".join(sorted(docs[0])))
        return keys
    return [f"<{type(body).__name__}>"]


def main(path: str) -> None:
    with open(path, encoding="utf-8") as fh:
        har = json.load(fh)
    found: dict[tuple[str, str, str], dict] = defaultdict(lambda: {"params": set(), "status": set(), "keys": []})
    for entry in har["log"]["entries"]:
        req = entry["request"]
        url = urlparse(req["url"])
        if url.hostname not in HOSTS:
            continue
        key = (req["method"], url.hostname, normalise(url.path))
        info = found[key]
        info["params"].update(k for k, _ in parse_qsl(url.query))
        info["status"].add(entry["response"]["status"])
        if not info["keys"]:
            info["keys"] = response_keys(entry)
    for (method, host, p), info in sorted(found.items(), key=lambda kv: (kv[0][1], kv[0][2])):
        print(f"{method:6} {host}{p}")
        if info["params"]:
            print(f"       params: {', '.join(sorted(info['params']))}")
        print(f"       status: {', '.join(map(str, sorted(info['status'])))}")
        if info["keys"]:
            print(f"       returns: {'; '.join(info['keys'])[:400]}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python tools/har_endpoints.py recording.har")
    main(sys.argv[1])
