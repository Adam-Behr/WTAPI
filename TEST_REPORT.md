# WorshipTools API: live test report

Date: 19 October 2026. Branch `api-probe`. Probe script: `tools/probe.py`. Workflow: `.github/workflows/probe.yml`.

## How it was tested

This sandbox can't reach WorshipTools, so every live check ran in GitHub Actions in `Adam-Behr/WTAPI` with the repo secrets. There were 8 probe runs plus 3 runs of the existing live check. Both went green on the final code.

- **Read-only.** The only POSTs sent were the login form, the Firebase `signInWithCustomToken` exchange, and Firestore read RPCs (`listCollectionIds`, `runQuery`, `runAggregationQuery`). Nothing was created, changed or deleted. File upload was **not** tested live.
- **Privacy.** The logs print only shapes (keys, types, string lengths), counts, status codes and non-personal labels such as song titles, service type, team and role names. No names, emails, phones, tokens or message text were printed. Secret values and the bearer token are scrubbed from every line.
- **Endpoint discovery.** I downloaded the web app's 30 JS bundles from `planning.worshiptools.com/app/static/js/` and pulled out every `request({method, path})` call (82 distinct paths), every Firestore `collection()` / `doc()` call, and the Solr query parameters. Then I sent GET requests to each read path and a list of guessed paths.
- **Unit tests.** `python3 -m pytest -q -p no:cacheprovider tests` now runs 18 tests and all pass. It was 11 before; all 11 originals still pass.

## Results summary

| Area | Checks | Result |
|---|---|---|
| Client methods (login, cache, forced re-login, bad credentials, service types, services, pagination, songs, service_detail, song_detail, 401 re-login, Firestore re-auth, unknown endpoint, path-segment guard) | ~45 | Pass after fixes (bugs 1, 2, 3 and 5 below) |
| Server endpoints (TestClient, live data) | 24 | Pass after fixes (2 failed before: unknown service gave 200, unknown raw path gave 502) |
| New read-only client methods | 13 | Pass |
| Endpoint discovery (REST GETs + Firestore collections) | ~150 paths | 25 working read endpoints/collections confirmed |

**Final live run (commit `74d2280`): 79 pass, 0 fail**, and the existing live check is green. Before the fixes, the same checks gave 3 failures in the first run (unknown service id returned 200, unknown raw path returned 502, and the bad-id signal check). Later runs also exposed bugs 1 and 5, which a pass/fail check alone did not catch.

## Bugs found and fixed (branch `api-probe`)

| # | Bug | Live evidence | Fix | Commit |
|---|---|---|---|---|
| 1 | `services(upcoming_only=False)` silently returned only upcoming services | 16 returned. `past=include` gives 109 (2024-01 to 2027-01) | Always send `past=hidden` or `past=include` plus `today` | `8d39fb4` |
| 2 | `/services/{id}` with an unknown id returned 200 and an empty shell | `{id, title:null, items:[]}` | `service_detail` returns `None`, server returns 404 | `8d39fb4` |
| 3 | Older-format songs lost chart links and ChordPro | "I Surrender All": `links` and `chordPro` sit at the document's top level, slides carry `slide_order` | Fallback to top-level `links`, new `chord_pro` field, slides sorted by `slide_order` | `8d39fb4` |
| 4 | Every upstream error became 502. WorshipTools answers **405** (not 404) for unknown paths | `/raw/not-a-thing` gave 502 | `WorshipToolsError.status_code`; the server maps upstream 404/405 to 404 | `8d39fb4` |
| 5 | `service_detail` reported `key: null` for most songs | Firestore `songMeta` only stores keys that differ from the song default (4 of 6 null) | Fill from the REST service view; add `key_override` | `74d2280` |
| - | `/songs` dropped useful list fields | the list includes `tempo`, `tags`, `lastUsed` | `/songs` now also returns `tempo`, `tags`, `last_used` | `8d39fb4` |

Probe commits: `58b90c5`, `e5ad4d4`, `9e2196d`, `23179a9`, `f160474`, `291a95d`, `74d2280`.

## Existing client methods: live results

| Method | Result | Notes |
|---|---|---|
| `login()` | PASS | Cookies: `weAuthToken`, `weAuthRefresh`, `wtAuthLongSession`. Cached; `force=True` gets a new token. A wrong email or password raises `AuthError`. |
| `request()` 401 handling | PASS | A corrupted bearer gets a 401, the client logs in again and retries once. |
| `service_types()` | PASS | 8 types. Records have `{id, name, excludeAutoReporting, reminders, archived}`. |
| `services()` | PASS | 16 upcoming, sorted ascending, 1 with its own name, 1 with songs. Record: `{id, name, type, mod, archived, times[str], songs[id], roleStatus{accepted,declined,waiting}}`. |
| `services(upcoming_only=False)` | **FIXED** | 109 after the fix. |
| `paginate()` | PASS | page_size 7 returns the same set as 100, with no duplicates. |
| `songs()` | PASS | 384. Record: `{id, name, artist, ccli, key, length, time, tempo, tags, mod, lyricsPreview, hasChordPro, lastUsed{service,date}, services{serviceId:[dates]}}`. `tempo` and `tags` are empty for every song in this account; 149 songs have a key and 36 have ChordPro. |
| `service_detail()` | PASS (after fixes 2 and 5) | Cue `foreground.type` values seen: `text` (song), `g`, `slides`, empty. The song list on the service always matched the run-sheet songs. |
| `song_detail()` | PASS (after fix 3) | Two document formats exist. New format: `data.{defaultKey,text_artist,text_ccli,text_copyright,musicStandLinks,slides[{slide_id,slide_title,slide_content,slide_label,slide_label_id}],text_template}`. Old format: top-level `links`, `chordPro`, plus `data.text_*` styling and `slide_order`. |
| `document()` | PASS | `..` and `.` are rejected. A missing doc returns `None`. A bad idToken leads to re-auth. |
| `upload_files()` | **NOT TESTED LIVE** | This is a write. Only the 401 and 422 paths of `/files` were checked. |

## Server endpoints (FastAPI TestClient against live data)

| Endpoint | Result |
|---|---|
| `GET /health` | 200 |
| any endpoint, no key or wrong key | 401 |
| `GET /services`, `?upcoming_only=false&limit=500`, `?limit=abc` | 200 (16), 200 (109 after fix), 422 |
| `GET /services/new` twice, then drop one id from state | first_run 16, then 0, then 1 |
| `GET /services/{id}`, `?include_raw=true`, unknown id | 200, 200 with raw, **404 (was 200)** |
| `GET /service-types` | 200 (8) |
| `GET /songs` | 200 (384). Null counts: artist 3, ccli 239, key 234, tempo 384 |
| `GET /songs/{id}`, unknown | 200, 404 |
| `GET /raw/song?rows=1`, `/raw/config/firebase?global=1`, unknown path, `ENABLE_RAW=0` | 200, 200, **404 (was 502)**, 404 |
| `POST /files` (no body / no key) | 422 / 401. A live upload was not attempted. |

## Endpoint catalogue

Legend: **Confirmed** = GET called live and returned 200. **JS only** = seen in the web app code and not called, because it writes, has side effects, or returns secrets.

### REST `https://api.worship.tools/v1`. Read endpoints confirmed live

| Path | Shape | Use |
|---|---|---|
| `GET /user` | `{id, email, firstName, lastName, org, phone, locale, created, lastLogin, avatar, calendarFeed, emailVerified, …}` | Signed-in user. `calendarFeed` is a personal iCal URL. |
| `GET /account` | `[{id, org, name, status, plan, product{…flags}, access{access,orgRole,serviceTypes,apps{presenter,musicstand,planning,community}}, …}]` | Accounts you belong to |
| `GET /account/{acct}` | same as one item above, plus `quota` | Plan flags, e.g. `serviceHistory: 120`, `rehearse`, `loopConnect` |
| `GET /org` | `[{id, name, autoReportingEnabled}]` | Org and the CCLI auto-reporting flag |
| `GET /ping` | `{status}` | Health check |
| `GET /config/firebase` | `{apiKey, authDomain, projectId, storageBucket, uploadBucket}` | |
| `GET /firebase/token` | `{token}` | Custom token for Firebase |
| `GET /config/ccli` | `{client_id, scope, redirect_uri, root, identity_root}` | CCLI OAuth config (public) |
| `GET /account/{acct}/service` | Solr: `{responseHeader, response{numFound,start,numFoundExact,docs}}` | Params: `past=hidden\|only\|include` (also `all`), `today`, `sort=times_ss asc\|desc`, `rows`, `start`, `type=(id OR id)`, `fq=times_ss:[A TO B ]`, `song=<id>`, `q` |
| `GET /account/{acct}/service/{id}` | `{name, user, service{notes, type{id,name,…}, times}, items[{id, type, displayName, song{name,artist,copyright,defaultKey,ccli}, key, apps}]}` | **Best run-sheet source**: resolves songs and planned keys without Firestore |
| `GET /account/{acct}/song` | Solr; see `songs()` | `sort=name_s asc` works (`name asc` gives 500). Filters must be sent as **`fq[]=`** (plain `fq=` gives 500): `uses_ss:[A TO B]` (113 songs used in the last 12 months), `key_s:G`, `tempo_i:[a TO b]`. |
| `GET /account/{acct}/meta/service-types` | list | |
| `GET /account/{acct}/meta/roles` | `[{id, name, archived, roles[{id,name,archived}]}]` | 9 teams, 40 roles (Tech Team, Worship Team, Kids Team, Welcome Team, …) |
| `GET /account/{acct}/meta/time-zone` | `{timeZone}` | |
| `GET /account/{acct}/people` | `[{id, firstName, lastName, avatar, blockoutDates[{start,end,reason}], emailVerified}]` | 48 people, 11 with blockouts. Supports `q`. |
| `GET /account/{acct}/people/{personId}/services?today=&limit[past]=&limit[future]=` | `{past[], future[]}`, each item has `{id, account, name, type{…}, times, rehearsals, roles[{id,name,requestId,status}]}` | Per-person serving history |
| `GET /user/planning/dashboard?today=` | `{numFound, docs[same as above]}` | "My schedule" for the signed-in user |
| `GET /user/meta/blockout-dates` | `[{start, end, reason, accounts}]` | Your own blockouts |
| `GET /org/{org}/account/{acct}/user` | `[{level, access, orgRole, apps, roles[roleId], serviceTypes, data{id,email,firstName,lastName,avatar}}]` | Admin view: each person's **qualified roles** and app access |
| `GET /org/{org}/account/{acct}/user/{id}` | one of the above | |
| `GET /org/{org}/account/{acct}/activity` | Solr. Docs: `{account_s, doc_s, time_dt, action_s, type_s, service_times_ss, app_s, user_s, changes_ss}` | **Audit log**: 791 entries. app_s: Presenter, Charts, Planning. type_s: cuelist, song, media. action_s: edit, delete, create. |
| `GET /account/{acct}/bible` | `{CODE: {id,name,addon,lang,download}}` | Available Bible translations |
| `GET /account/{acct}/integration/loop` | `{data{active_subscription, permanent_access_multitrack_ids, team_users_limit}}` | Loop Community / MultiTracks link status |
| `GET /integration/loop/search?q=` | `{data[{song_title, artist_name, ccli_number, key, multitrack_type, chord_chart_published, …}], meta}` | Multitracks catalogue search |

Guessed paths that returned **405** (they don't exist): person(s), user(s), member(s), team(s), role(s), position(s), roster, schedule(s), availability, blockout(s), files (GET), folder(s), media, tags, templates, song/{id}, songs, services, arrangements, keys, setlists, report(s), usage, ccli, notifications, settings, integrations, chat, messages, calendar, ical, events, cuelist(s), and others. `/v1/me`, `/v1/settings`, `/v1/status` and `/v1/health` also gave 405. Under `meta/`, the guesses other than roles, service-types and time-zone gave 404.

### REST. Seen in JS only (not called)

| Method + path | What the app uses it for | Why not called |
|---|---|---|
| `POST /account/{acct}/files` | upload to file library | write |
| `PUT /account/{acct}/meta/service-types` | edit service types | write |
| `POST`/`PUT /account/{acct}/meta/time-zone` | set time zone | write |
| `POST /account/{acct}/service/{id}/people` | add a person to a service role | write |
| `POST /account/{acct}/service/{id}/people/notify` | **send roster invites** | write, sends email/SMS |
| `PUT /account/{acct}/service/{id}/people/{personId}` | accept or decline a role | write |
| `POST /account/{acct}/service/{id}/people/{personId}` | remove a person from a service | write |
| `PUT /account/{acct}/people/{id}/services` | accept or decline from a person view | write |
| `POST /services/` | save a service | write |
| `POST /account/{acct}/message/thread` | create a chat thread | write |
| `POST /account/{acct}/integration/ccli/import/{id}` | import a song from SongSelect | write |
| `GET /account/{acct}/integration/loop/chart/{id}` | song sections from a Loop chart | needs a chart id; not attempted |
| `GET /account/{acct}/integration/rehearse/auth` | mint a Rehearse token | creates a token |
| `GET`/`PUT /org/{org}/integration/ccli` | CCLI token | returns a secret |
| `PUT`/`DELETE /org/{org}/account/{acct}/user/{id}`, `PUT …/meta/blockout-dates`, `GET …/welcome` | edit, delete or re-invite people; set someone's blockouts | write; `welcome` sends email |
| `PUT /org/{org}/user/{id}`, `PATCH /org/` | org permissions, auto-reporting toggle | write |
| `PATCH`/`PUT /user`, `PUT /user/meta/blockout-dates`, `PUT /user/meta/{spotify,apple-music}` | profile, own blockouts, music tokens | write |
| `POST /user/account/{id}/join` | accept an account invite | write |
| `PUT /bible/` | Bible passage lookup | it's a PUT, so skipped |
| `GET /user/meta/{spotify,apple-music}` | stored music-service tokens | secrets |

### Firestore (`accounts/{acct}/…`, via the Firebase custom token)

The ID token claims are `accounts{read[], write[]}` and `serviceTypes[]`. Security rules allow only specific paths: `listCollectionIds` at root and on the account returned 403, so collection names came from the JS.

| Path | Status | Shape / count |
|---|---|---|
| `accounts/{acct}` (doc) | **Confirmed** | Presenter defaults: `slideLabels[60]{id,hex,hotkey,name}`, `midiCommands{Next Slide,…}`, default templates and Bible translation, … |
| `accounts/{acct}/cuelists` | **Confirmed** | 109 (one per service). Cues, `songMeta{cueId:{key,tempo,notes}}`, service times and notes |
| `accounts/{acct}/cuelists/{id}/people` | **Confirmed** | **Service roster**: `{user, role, status, addedBy, notifiedBy, notified, mod}`. The count matches `roleStatus`. Status is `accepted` or missing (= waiting). |
| `accounts/{acct}/songs` | **Confirmed** | 384 |
| `accounts/{acct}/media` | **Confirmed** | 426 (videos and images): `{name, data{type v/i, size, width, height, duration, tags[{tag}], cloudKey}}`. Tags like "Song Slides-WATER", "Communion/Easter-IMAGES". |
| `accounts/{acct}/templates` | **Confirmed** | 30: slide 11, text 8, scripture 4, countdown 4, stage 2, alert 1 |
| `threads` (runQuery `users array-contains me AND account == acct`) | **Confirmed** | 6 chat threads: `{name, account, users[], locked, createdBy, latestMessage{content,created,name,user}}` |
| `threads/{id}/messages`, `/users`, `/lastRead` | JS only | Chat messages, mute settings, read receipts. Not read, for privacy. |
| `users/{uid}` | 404 for my user | `mutedNotifications` (JS) |
| people, teams, roles, files, settings, events, availability, tags, setlists, devices, … under accounts | 403 | They don't exist, or rules block them |

## Could not test, and why

- **Every write**, including file upload, roster changes, invites, song import, chat send, and blockout or time-zone edits. The brief forbids writes; these are mapped from JS only.
- **CCLI token, Rehearse auth, Spotify / Apple Music tokens**: they return or create secrets.
- **The `welcome` endpoint**: it sends a real email.
- **Chat message contents**: personal. Only thread counts and shapes were read.
- **Firestore collection listing**: blocked by security rules (403).
- **Loop chart sections**: no Loop chart ids were found in the sampled songs.
- **iCal `calendarFeed`**: the field exists on `/user`, but the feed URL was not fetched because it is a personal secret link.
