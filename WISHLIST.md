# What the C3 Destiny tech team could build on the WorshipTools API

*A wishlist modelled on the ideas of Jake Gosselin and Churchfront.*

A note on the name: Churchfront's founder spells it **Jake Gosselin** ([About Churchfront](https://churchfront.com/about)). Churchfront is a church-only AV integrator and training company in Melbourne, Florida. Its YouTube channel, podcast and courses keep returning to the same few themes:

- **Volunteers first.** "Everything a volunteer might need to touch on a Sunday morning, on one page."
- **Test before Sunday.**
- **Automate the repetitive stuff.**
- **Culture before systems.**
- **Use AI and build your own tools**, because custom software has become cheap.

Each item below uses only data the probe confirmed (see `TEST_REPORT.md`).

**Status key**
- ✅ **confirmed**: called live and working, read-only.
- 🟡 **JS only**: the endpoint exists in the web app, but we haven't called it because it writes or has side effects.
- ❌ **not available**: WorshipTools doesn't expose the data.

**Effort**: S = an afternoon, M = a few evenings, L = a project.

## Data we can rely on

These are confirmed working:

- **Services and history.** 109 services back to January 2024, with service types, times and roster fill counts (`roleStatus`).
- **Run sheets.** Every item, songs with planned keys (`service_plan`), cue types and durations (`length`).
- **The roster.** Who has which role on each service and whether they've accepted (`service_team`). It also covers the 9 teams and 40 roles (`roles`), each person's qualified roles (org user list), and blockout dates for 48 people (`people`).
- **The song library.** 384 songs with CCLI numbers, keys, lyrics slides, ChordPro, chart links, and per-song play history (`services` map, `lastUsed`). Solr filters such as `uses_ss` date ranges and `key_s` work.
- **Media and templates.** 426 media items with tags, plus 30 presenter templates.
- **The activity log.** 784–791 edits, deletes and creates. It records who changed which service or song, and from which app (Presenter, Charts or Planning).
- **Personal views.** The signed-in user's schedule and blockouts, and the Loop Community / MultiTracks link status and catalogue search.

## Quick wins (S)

### 1. Sunday "ready check" digest
**What it does for the team:** On Thursday night it posts one message to the tech chat or email about this Sunday. It lists every run-sheet item in order and every song with its planned key. It flags songs missing a key, lyrics or a chart, and roles still waiting or unfilled.

**Churchfront idea:** "Test everything before service" is non-negotiable, and prep happens before Sunday ([ProPresenter Deep Dive for Church Volunteers](https://churchfront.com/2026/01/13/propresenter-deep-dive-for-church-volunteers/)).

**Data:** `services()`, `service_plan()` (keys and songs), `song_detail()` (slides, chart_links), `service_team()` + `roles()`.

**Status:** ✅ all confirmed.

**Effort:** S

### 2. Roster gap alarm
**What it does for the team:** Each Monday it lists every upcoming service where a key tech role (Sound, Media, Cameras) has nobody accepted, plus anyone still "waiting" within 7 days. Today only 2 of 16 upcoming services have anyone rostered (5 of 8 accepted, and 5 of 14).

**Churchfront idea:** Leaders who are "predictable, not impressive", and consistency builds trust ([Culture Is the Root, Systems Are the Fruit](https://churchfront.com/2026/10/15/culture-is-the-root-chris-kuti/)).

**Data:** `services()` → `roleStatus`, `service_team()`, `roles()`.

**Status:** ✅

**Effort:** S

### 3. New and changed service notifier
**What it does for the team:** It pings the team when a new service appears, or when a run sheet or song changes after Wednesday. This extends the existing `/services/new` with the activity log.

**Churchfront idea:** Cut down on booth scrambling and communication problems on Sunday ([Stream Deck walkthrough](https://churchfront.com/2025/12/18/streamline-your-service-with-stream-decks-full-church-stream-deck-walkthrough/)).

**Data:** `/services/new`, `activity()` (`type_s`=cuelist/song, `time_dt`, `service_times_ss`).

**Status:** ✅

**Effort:** S

### 4. Song usage and CCLI report
**What it does for the team:** It produces monthly and yearly play counts per song, ready for CCLI reporting and the worship pastor. For example, the top songs right now are Inhabit (17), Yahweh Great I AM (13) and Dwell (12).

**Churchfront idea:** Simplify the song bank so the congregation sings the same core truths ([Culture Is the Root](https://churchfront.com/2026/10/15/culture-is-the-root-chris-kuti/)).

**Data:** `songs()` → `services` map and `lastUsed`, and the `song?fq[]=uses_ss:[A TO B]` filter. `/org` shows whether WorshipTools' own auto-reporting is on.

**Status:** ✅

**Effort:** S

### 5. Library health check
**What it does for the team:** It lists songs with problems: no key (234 of 384), no CCLI number (239), no chart link, no ChordPro, old-format songs, or not used in the last 12 months (268; 266 never used).

**Churchfront idea:** Right-size the system and keep it maintainable for the people who run it ([About Churchfront](https://churchfront.com/about)).

**Data:** `songs()`, `song_detail()`.

**Status:** ✅

**Effort:** S

### 6. "My next serve" for each volunteer
**What it does for the team:** It sends each person a personal reminder with their service, role, call time and the songs, plus a link to their own calendar feed.

**Churchfront idea:** Monthly AI-drafted team check-ins so nobody slips through the cracks ([AI Workflows Every Church Production Leader Should Try](https://churchfront.com/2026/09/24/ai-workflows-church-production-leaders/)).

**Data:** `person_services(id)`, `my_schedule()`, `people()`. The `/user` `calendarFeed` field covers the signed-in user only.

**Status:** ✅ read. Sending messages *through WorshipTools* (`service/{id}/people/notify`) is 🟡 JS only, so use our own email or SMS.

**Effort:** S–M

## Bigger projects (M)

### 7. One-page Sunday dashboard (wall screen or iPad in the booth)
**What it does for the team:** It shows the current run sheet live, the next item and its key, item durations, who is on each role, and a countdown. It's the "single focused page" idea applied to information rather than buttons.

**Churchfront idea:** "Everything a volunteer might need to touch on a Sunday morning, on one page" ([The Stream Deck Layout I Wish Every Church Had](https://churchfront.com/2026/10/06/companion-stream-deck-church-control-surface/)).

**Data:** `service_plan()`, `service_detail()` (cue `length`, types), `service_team()`.

**Status:** ✅. Live "which slide is showing now" isn't exposed; ❌ it would need Presenter's own remote protocol.

**Effort:** M

### 8. Stream Deck / Companion key-change buttons fed by the run sheet
**What it does for the team:** A small endpoint, e.g. `/services/next/keys`, that Bitfocus Companion polls over HTTP. It labels the buttons with this Sunday's songs and keys, so the in-ear key-change bank (Waves Tune / SuperRack snapshots) matches the plan automatically.

**Churchfront idea:** Song-specific Waves Tune key presets recalled from a Stream Deck, with MIDI program changes routed through Companion ([Stream Deck walkthrough](https://churchfront.com/2025/12/18/streamline-your-service-with-stream-decks-full-church-stream-deck-walkthrough/); [Stream Deck layout](https://churchfront.com/2026/10/06/companion-stream-deck-church-control-surface/)).

**Data:** `service_plan()` keys (fixed so it's reliable for every song).

**Status:** ✅

**Effort:** M

### 9. Blockout-aware roster suggestions
**What it does for the team:** For each empty role, it suggests people who are qualified for it, not blocked out that week, and haven't served recently. Rotation stays fair and nobody burns out.

**Churchfront idea:** Develop people, not just positions; be slow to recruit out of desperation; keep up regular team check-ins ([Culture Is the Root](https://churchfront.com/2026/10/15/culture-is-the-root-chris-kuti/); [AI Workflows](https://churchfront.com/2026/09/24/ai-workflows-church-production-leaders/)).

**Data:** `people()` (blockoutDates), org user list (qualified `roles[]`), `person_services()` (recent serves), `roles()`.

**Status:** ✅ for suggestions. Actually assigning people (`POST service/{id}/people`) is 🟡 JS only, so this stays suggestion-only until we decide to allow writes.

**Effort:** M

### 10. Volunteer care report
**What it does for the team:** It shows who hasn't served in 8+ weeks, who has served 4 Sundays in a row, and who has declined a lot. Each Monday it drafts a "coffee?" message for the team leader to send.

**Churchfront idea:** The monthly AI check-in that flags people you haven't connected with and drafts the invitation ([AI Workflows](https://churchfront.com/2026/09/24/ai-workflows-church-production-leaders/)).

**Data:** `person_services()` across `people()`, and `service_team()` statuses.

**Status:** ✅

**Effort:** M

### 11. Rehearsal pack generator
**What it does for the team:** For each service it builds a PDF or web page with the song order, keys, lyrics, ChordPro charts and Loop / MultiTracks links, and sends it to the band on Tuesday.

**Churchfront idea:** Exporting rehearsal tracks and building the setlist ahead, from the Lead Worship with Ableton Live course ([course page](https://churchfront.com/?p=8808)).

**Data:** `service_plan()`, `song_detail()` (slides, chord_pro, chart_links), `integration/loop`, `/integration/loop/search`.

**Status:** ✅. Loop chart sections (`integration/loop/chart/{id}`) are 🟡 not yet called.

**Effort:** M

### 12. Change audit for Sunday morning
**What it does for the team:** It answers "who changed the run sheet at 8:40am?" by showing recent edits and deletes to this week's service and its songs. It also alerts when something is deleted near service time.

**Churchfront idea:** Predictable systems you can troubleshoot instead of panic over ([ProPresenter Deep Dive](https://churchfront.com/2026/01/13/propresenter-deep-dive-for-church-volunteers/)).

**Data:** `activity()` (`action_s`, `doc_s`, `user_s`, `app_s`, `changes_ss`).

**Status:** ✅

**Effort:** S–M

### 13. Media library tidy-up and finder
**What it does for the team:** It finds media by tag ("Song Slides-WATER", "Communion/Easter-IMAGES"), flags untagged or oversized videos, and finds duplicates.

**Churchfront idea:** AI-assisted file organisation, renaming and filing years of messy files ([AI Workflows](https://churchfront.com/2026/09/24/ai-workflows-church-production-leaders/)).

**Data:** `media()` (426 items: type, size, duration, tags), `templates()`.

**Status:** ✅ read. Renaming or retagging is a Firestore write: ❌ not allowed for now.

**Effort:** M

## Moonshots (L)

### 14. Ask-the-plan chat assistant
**What it does for the team:** A Claude-powered bot in the team chat, or a Claude connector, that answers questions like "What key is Dwell this Sunday?", "Who's on cameras on the 9th?", "When did we last do Inhabit?" or "What's still unfilled for Christmas?". It works from the read-only API.

**Churchfront idea:** A church chatbot that answers routine questions any time ([5 Game-Changing Ways Your Church Should Be Using AI](https://churchfront.com/?p=12423)); AI agents in the ministry workspace ([How Churches Can Use AI in Worship and Production](https://churchfront.com/2026/06/09/13821/)).

**Data:** all the ✅ endpoints. Our FastAPI server becomes the tool layer.

**Status:** ✅ data

**Effort:** L

### 15. Our own tech-team app, built with Claude Code
**What it does for the team:** A purpose-built C3 Destiny app for the booth or phone that brings together roster, run sheet, keys, checklists and a training log. It does exactly what our team needs instead of what a general product offers.

**Churchfront idea:** "I Built a Worship Tracks App With Zero Coding Experience". Custom tools fit a specific team, and Churchfront's AI-built tools save an estimated $50–60k a year ([article](https://churchfront.com/2026/10/02/i-built-a-worship-tracks-app-with-zero-coding-experience/)).

**Data:** everything ✅. Accept/decline from the app needs the 🟡 `PUT service/{id}/people/{id}`.

**Effort:** L

### 16. Run sheet → ProPresenter / Companion / lighting cue automation
**What it does for the team:** It turns the WorshipTools run sheet into a cue list. That list drives Companion pages and lighting looks (sermon, worship, house lights) and pre-builds the playlist with header sections and colours.

**Churchfront idea:** Automating ProPresenter, lighting and MIDI from the setlist (Ableton course [lessons](https://churchfront.com/?p=8808)); one-button sermon lighting and clearing "eye candy" ([Stream Deck walkthrough](https://churchfront.com/2025/12/18/streamline-your-service-with-stream-decks-full-church-stream-deck-walkthrough/)).

**Data:** `service_detail()` cue types and lengths, `service_plan()`, and the account doc's `midiCommands` and `slideLabels`.

**Status:** ✅ read side. The ProPresenter and Companion side is outside WorshipTools.

**Effort:** L

### 17. Two-way sync with a shared calendar and the church website
**What it does for the team:** It publishes public services, such as "CAROLS in the PARK", to the website and a shared Google Calendar. Team members get role-specific calendar entries.

**Churchfront idea:** A website chatbot and content that answers service times automatically ([5 ways to use AI](https://churchfront.com/?p=12423)).

**Data:** `services()`, `service_types()`, `person_services()`.

**Status:** ✅ read. The `/user` iCal feed is ✅ but covers one user only.

**Effort:** M–L

### 18. Auto-roster with invites
**What it does for the team:** It goes beyond item 9: it fills the roster and sends WorshipTools' own invites once a person approves.

**Churchfront idea:** The same team-care theme, plus "systems are the fruit" ([Culture Is the Root](https://churchfront.com/2026/10/15/culture-is-the-root-chris-kuti/)).

**Data:** `POST service/{id}/people`, `POST service/{id}/people/notify`.

**Status:** 🟡 JS only. This needs an explicit decision to allow writes, and a test account first.

**Effort:** L

## Not possible with what's exposed (❌)
- Live presenter state (current slide or cue) through this API.
- Per-song tempo and tags. The fields exist, but every song in our library has them empty, so the team would need to fill them in WorshipTools first.
- Listing Firestore collections we don't already know about: security rules block it.
- CCLI SongSelect import without writes (`integration/ccli/import` is a POST).

## Suggested order
1, 2 and 4 this week, since they're the quick wins with the most value. Then 8, the Companion key buttons, which is the most "Churchfront" item and very visible on a Sunday. Then 7 and 9. Treat 14 as the long-term "front door" to all of it.
