# C3 Destiny WorshipTools API

Our own REST API for WorshipTools. WorshipTools has no public API, so this signs in
as a normal user and calls the same private endpoints the WorshipTools web app uses.
Other tools (n8n, Discord bots, scripts, ProPresenter helpers) can then talk to our API
with a simple key.

> **Unofficial.** WorshipTools can change these endpoints at any time, and automated
> access may be against their terms. Use a dedicated WorshipTools login for it, and
> keep the server private.

## What works

| Our endpoint | What it gives you | WorshipTools source |
|---|---|---|
| `GET /services` | Upcoming services (name, type, times, song IDs) | `api.worship.tools/v1/account/{id}/service` |
| `GET /services/new` | Upcoming services we haven't reported before (for notifications) | same, plus a saved "seen" list |
| `GET /services/{id}` | The run sheet: items and songs in order, with the key for each song | Firestore `cuelists/{id}` |
| `GET /service-types` | Service type IDs to names | `.../meta/service-types` |
| `GET /songs` | Song library (name, artist, CCLI, key) | `.../song` |
| `GET /songs/{id}` | Full song document (chart data, default key) | Firestore `songs/{id}` |
| `POST /files` | Upload files into the WorshipTools file library | `.../files` |
| `GET /raw/{path}` | Passes any GET straight through, for exploring new endpoints | anything |

Every request except `/health` needs the header `X-API-Key: <API_KEY>`.
Once running, interactive docs are at `http://localhost:8000/docs`.

## Setup

```bash
cp .env.example .env          # fill in the WorshipTools login, account ID and an API key
python -m pip install -r requirements-dev.txt
python tools/check_login.py   # confirms the login works and prints the next services
uvicorn server:app --port 8000
```

Or with Docker: `docker compose up -d --build` (the "seen" list is kept in `./data`).

**Finding the account ID:** sign in at planning.worshiptools.com, open DevTools (F12) >
Network, and look at any request to `api.worship.tools/v1/account/<THIS PART>/...`.

## How it works

1. **Login.** Opening `planning.worshiptools.com/app` starts an OAuth flow. We post the
   email and password to `auth.worshiptools.com/login`, follow the redirects (only
   between WorshipTools hosts, and never resending the password), and keep the
   `weAuthToken` cookie. That cookie is the bearer token for `api.worship.tools`.
   On a 401 we sign in again once.
2. **Lists** (services, songs) come from `api.worship.tools/v1/account/{id}/...`, paged
   with `rows` and `start`, returning `{"response": {"docs": [...], "numFound": n}}`.
3. **Details** (run sheets, full songs) live in Google Firestore. We call
   `/v1/config/firebase` and `/v1/firebase/token`, exchange that for a Firebase ID
   token, then read `accounts/{id}/cuelists/{serviceId}` and `accounts/{id}/songs/{songId}`.

## Mapping more endpoints

To automate something we haven't mapped yet (rosters, availability, editing a service):

1. In Chrome, open planning.worshiptools.com, F12 > Network, tick **Preserve log**.
2. Do the thing in the web app.
3. Right-click the request list > **Save all as HAR**.
4. `python tools/har_endpoints.py recording.har` lists every WorshipTools call with its
   parameters and response fields, with IDs blanked out. Share that output, never the
   `.har` file (it contains your login cookie).
5. Try the endpoint through `/raw/...`, then give it a proper endpoint in `server.py`
   and a method in `worshiptools/client.py`.

## Live check on GitHub

The **Live WorshipTools check** workflow signs in to the real WorshipTools and tests each
part of the client. Add three repo secrets (Settings > Secrets and variables > Actions):
`WORSHIPTOOLS_EMAIL`, `WORSHIPTOOLS_PASSWORD`, `WORSHIPTOOLS_ACCOUNT_ID`. It then runs
whenever the client code changes, or by hand from the Actions tab. It skips until the
secrets exist.

## Status

- Tested against the real WorshipTools on 2026-10-19 via the live check: login, service
  types, upcoming services, the song library (384 songs), a run sheet (6 songs) and song
  detail (lyrics slides, key, CCLI) all work. File upload has not been tried live yet.
- Unit tests (`python -m pytest`) run against a simulated WorshipTools.
- Read-only apart from file upload. Nothing edits services or songs yet.

## Credits

Endpoint knowledge comes from two open-source projects:
[david-loe/worshiptool-churchtools-sync](https://github.com/david-loe/worshiptool-churchtools-sync)
(MIT licence) and
[thetechnikfreak/worshiptools-api](https://github.com/thetechnikfreak/worshiptools-api)
(no licence; studied only, no code copied). The code here is our own.
