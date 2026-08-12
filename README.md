# 🧳 Trip Planner

A mobile-first, invite-only Streamlit app for planning a trip with a small
group: build a shared itinerary together, vote on what makes the cut, and
export it to everyone's calendar. Built as a v1 focused purely on
**collaborative planning** — no chat, no expense splitting yet (see
Roadmap).

## What's new in this revision

1. **Live-ish updates.** The Itinerary and Members tabs now auto-refresh
   every few seconds and interactions feel instant — see "Keeping
   everyone's view up to date" below.
2. **Persistent login.** Reloading the page (or reopening a bookmarked
   link) no longer asks for your phone number again — see "Staying
   signed in" below.
3. **Fluid mobile layout.** Fixed a real overflow bug on narrow phones
   (iPhone SE/XR-class widths) caused by a Streamlit flexbox quirk —
   see "Mobile layout" below.
4. **GitHub-backed data persistence** for Streamlit Community Cloud
   deploys, so trip data survives redeploys/restarts — see "Deploying
   with persistent data" below.
5. **👍 / 👎 voting** on itinerary items, with live counters — see "Data
   model".

## Keeping everyone's view up to date

Streamlit apps don't push updates to other open tabs by default — each
browser only sees fresh data when *its own* script reruns. Two things
now make this feel collaborative instead of "refresh to see changes":

- **Auto-refresh.** The Itinerary and Members tabs are wrapped in
  `st.fragment(run_every=...)` (`AUTO_REFRESH_SECONDS` in `app.py`,
  currently 6s). Streamlit reruns *just that fragment* on that timer —
  not the whole page — so it re-queries the database and shows new
  events, votes, or members without a full reload, a scroll-position
  reset, or losing whatever you're typing in an open form elsewhere on
  the page.
- **Instant-feeling actions.** As a side effect of fragments, clicking
  vote/edit/delete/invite buttons inside those tabs only reruns that
  fragment too (not the full app), so your own actions show up
  immediately rather than waiting for the next full rerun.

This is polling, not a live push/websocket feed — with a 6s interval,
two people editing at the same instant could theoretically overwrite
each other's edit to the *same* event within that window (last write
wins; nothing merges). For a small group nudging an itinerary around,
that's an acceptable trade-off; it would not be for a high-contention
multi-writer app. Lower `AUTO_REFRESH_SECONDS` for snappier updates at
the cost of more database reads (and, if cloud backup is on, more
GitHub API calls from the writes those reads can trigger).

## Staying signed in

Previously, any full page reload (pull-to-refresh on mobile, reopening
the tab, the browser restoring the page) reset Streamlit's
`session_state` and asked for your phone number again — expected
Streamlit behavior, since `session_state` only lives as long as that
one browser connection, but a bad experience for an app you'd want to
leave open on your phone throughout a trip.

Now, right after you identify yourself, the app creates a random,
unguessable session token (`db.create_session`), stores it server-side,
and mirrors it into the page's URL as `?s=<token>` — the one piece of
state a browser *does* keep across a reload. The trip you have open is
mirrored the same way as `&t=<trip_id>`. On a fresh page load, the app
looks for that token, resolves it back to your phone number and name,
and restores your session automatically, without you exposing anything
more sensitive than an opaque token in the URL.

A few things worth knowing:
- **"Log out" clears it properly** — deletes the server-side token and
  strips the URL back down, so a stale/shared link can't be reused
  afterward.
- **Trip access is still re-checked every load**, not just trusted from
  the token — if an owner removes someone, that person's saved link
  stops opening the trip immediately even though their login itself
  still resolves (see the access-control notes above).
- **Bookmark it.** Since the login lives in the URL, bookmarking the
  page mid-session (with `?s=...&t=...` in the address bar) is what
  makes "reopen this later without re-entering my phone number" work,
  including after fully closing the browser — not just a same-tab
  reload.
- Sessions expire after 90 days of inactivity (`_SESSION_MAX_AGE_DAYS`
  in `db.py`) via light housekeeping that runs whenever a new one is
  created.

## Quick start

```bash
pip install -r requirements.txt
streamlit run app.py
```

Open the local URL Streamlit prints (typically `http://localhost:8501`).
On a phone, view it at that URL over your LAN, or deploy it (e.g. to
[Streamlit Community Cloud](https://streamlit.io/cloud)) and open the
public link on your phone — the whole UI is designed around a narrow,
single-column mobile viewport, but it also works fine on desktop.

A SQLite file, `trips.db`, is created next to `app.py` on first run and
holds all trips, members, events, and votes. **Deployment note:** if you
host this somewhere with an ephemeral filesystem (Streamlit Community
Cloud wipes local disk on every redeploy/restart — see the next section
for the fix), point `DB_PATH` in `db.py` at a persistent volume instead,
or swap the storage layer for a hosted database — every read/write goes
through the functions in `db.py`, so that's the only file that needs to
change.

## Mobile layout

The UI is a fluid single column (`clamp()`-based type and spacing, not a
fixed size for one device) that scales continuously from small phones up
through desktop. The original version looked fine on desktop but
overflowed horizontally on real phones like the iPhone SE/XR — the cause
was a well-known Streamlit quirk, not a sizing mistake: Streamlit's
`st.columns()` are CSS flexbox, and flex children default to
`min-width: auto`, which means a row of a few buttons or inputs refuses
to shrink below its natural content width and forces the whole page
wider than the viewport instead of wrapping or compressing. `styles.py`
now forces those flex children (and the widgets inside them) to actually
respect the viewport (`min-width: 0`, `flex-wrap`, fluid `clamp()` type),
plus a horizontally-scrollable tab bar instead of squeezed/clipped tabs.
Re-test on an actual phone (or your browser's device toolbar set to
~375-414px wide) after any future UI changes — that flexbox behavior is
easy to accidentally reintroduce.

## Deploying with persistent data (GitHub-backed backup)

Streamlit Community Cloud's free tier has no attached database, and it
re-clones your repo from scratch on every redeploy/restart/sleep-wake —
so anything written to local disk at runtime (like `trips.db`) is lost.
`cloud_sync.py` works around this by treating a GitHub repo as the
durable store: after every write, the app commits the current `trips.db`
to a file in that repo; on startup, it pulls the latest committed copy
down before opening it.

**Setup (~2 minutes):**

1. Pick a GitHub repo to hold the data file — reusing the app's own repo
   is fine, or use a separate (private) one.
2. Create a GitHub **Personal Access Token** with write access to that
   repo's contents (a fine-grained PAT scoped to just that repo is
   safest).
3. In your Streamlit Cloud app → **Settings → Secrets**, add:

   ```toml
   [github]
   token = "ghp_xxxxxxxxxxxxxxxxxxxx"
   repo = "your-username/your-data-repo"
   branch = "main"
   path = "data/trips.db"
   ```

4. Redeploy. The *Sync* tab in the app shows a "Cloud data backup"
   status (connected / not configured) and a manual "Back up now"
   button.

If secrets aren't set, `cloud_sync` is a safe no-op everywhere it's
called — the app runs exactly as before on local-only SQLite, it just
won't survive a Streamlit Cloud redeploy. This is a backup/restore
mechanism, not a live multi-writer database — SQLite is still what's
actually queried while the app runs, and concurrent pushes are handled
with a get-sha → put → retry-once-on-409 dance (see the docstring in
`cloud_sync.py`), which is plenty for a handful of people editing one
trip, not a design for heavy concurrent write load.

## How access works (invite-only, v1)

There's no password and no SMS one-time-code in this version — the
"invite-only" gate works like this:

1. **Create a trip.** The creator becomes the trip's **owner** and is
   auto-joined with their phone number.
2. **Owner pre-authorizes guests.** In the *Members* tab, the owner adds
   each guest's phone number and name to the trip's invite list *before*
   the guest opens the app. This creates a `status = invited` row — the
   guest isn't in the trip yet, just allow-listed.
3. **Guest joins.** The guest enters the trip's 6-character invite code
   plus their own phone number. The app checks that phone number against
   the invite list for that specific trip. Only a match flips their
   status to `joined` and grants them read/write access to that trip.
4. **Every write is re-checked.** Adding, editing, or deleting an event
   (and inviting/removing members) all call `db.is_active_member(trip_id,
   phone)` server-side before touching the database — the UI hiding a
   button is never the only thing standing between a stranger and your
   itinerary.

**Honest limitation:** this is a *phone-number allow-list*, not phone
number *verification* — nothing here confirms the person typing a
number actually owns that phone (that requires a real SMS/OTP provider
like Twilio Verify). It stops randoms from stumbling into a trip via a
leaked invite code, and it's consistent with what you asked for v1, but
don't use it to guard anything sensitive. See Roadmap for how to harden
it.

Phone numbers are normalized before comparison (punctuation stripped,
a leading US/Canada "+1" country code ignored) so "(415) 555-0100",
"415-555-0100", and "+1 415 555 0100" are all treated as the same
number. Other countries: enter the number the same way every time
(either always with or always without the "+CC" prefix) when inviting
someone vs. when they log in.

## Calendar "sync" (v1: export, not live sync)

Real two-way sync with Google/Apple/Outlook calendars needs each
provider's OAuth API and a persistent server component. For v1 this app
does the practical, dependency-free version of "sync":

- **Full itinerary export** — one `.ics` file with every event, ready to
  import into Apple Calendar, Google Calendar, or Outlook. Re-download
  after changes to refresh.
- **Per-event export** — a `.ics` file for a single event, plus a
  one-click "Add to Google Calendar" link.

`.ics` generation is hand-rolled in `ics_utils.py` (pure stdlib, no
extra dependency) and follows RFC 5545.

## Data model

- `trips` — name, destination, dates, invite code, owner phone.
- `trip_members` — one row per (trip, phone): role (`owner`/`member`),
  status (`invited`/`joined`).
- `events` — title, category (flight/hotel/food/activity/transport/
  other), start/end datetime or all-day date, location, notes, who
  added it.
- `event_votes` — one row per (event, phone): `value` is `1` (👍) or
  `-1` (👎). Each member holds at most one vote per event; casting the
  opposite vote switches it, clicking the same direction again clears
  it (a toggle, handled in `db.set_vote`). Deleting an event cascades
  and removes its votes.
- `sessions` — token → phone/name, for the "stay signed in across a
  reload" feature above. Not tied to a specific trip.

In v1, any joined member can add, edit, delete, or vote on **any** event
on the trip (not just their own) — that matches how most small-group
trip planning actually works (whoever books the hotel adds it, but
everyone can fix a typo, move an activity, or vote it up/down). Only the
**owner** can manage the invite list, remove members, or edit the trip's
name/destination/dates.

## Project structure

```
app.py         Streamlit UI, screens, and page routing
db.py          SQLite schema + all data access / access-control checks
cloud_sync.py  Optional GitHub-backed backup/restore of trips.db
ics_utils.py   Calendar (.ics) file generation, Google Calendar links
styles.py      Fluid, mobile-first CSS + category colors/icons
requirements.txt
```

## Testing performed

Streamlit couldn't be installed in the sandbox this was built in (no
network egress), so testing was split:

- `db.py` and `ics_utils.py` are pure stdlib and were exercised with
  scripted tests covering: phone normalization across formats, blocked
  join attempts (wrong code, non-invited phone), successful invite →
  join flow, access-controlled add/update/delete of events, multi-trip
  membership lookups, `.ics`/Google Calendar link generation for timed
  and all-day events, and the vote toggle/switch/undo logic including
  cascade-delete of votes when an event is removed.
- `cloud_sync.py` was tested against a mocked GitHub Contents API
  (fake `requests`/`streamlit.secrets`) covering: first-run pull with no
  remote file yet, create-then-pull round-trip byte-for-byte, update
  with the correct `sha`, one retry-then-succeed on a simulated 409
  conflict, and a safe no-op with secrets unset.
- An end-to-end test wired `db.py` to the mocked GitHub API, performed
  real writes (create trip, add event, cast a vote), **deleted the local
  database file entirely** to simulate a Streamlit Cloud redeploy, then
  restored it via `cloud_sync.pull_db` and confirmed the trip/event/vote
  data came back intact.
- `db.create_session` / `get_session` / `delete_session` were tested
  directly: token issued → resolves back to phone/name; unknown/empty
  token → `None`; deleted token stops resolving; and a scenario where a
  removed member's session token still resolves their *identity* but
  `is_active_member` correctly denies trip access — confirming access
  control is re-checked live and not just trusted from a saved login.
- `app.py` was syntax-checked (`py_compile`) and reviewed line-by-line
  for Streamlit API correctness, session-state handling across reruns,
  and an HTML-injection risk in the styled cards (fixed by escaping all
  user-supplied text before it's interpolated into `unsafe_allow_html`
  blocks).
- Please still smoke-test `streamlit run app.py` yourself on a real
  phone before relying on this for a real trip — an actual browser
  render is the one thing that couldn't be done here.

## Roadmap (out of scope for v1)

- Real phone verification via SMS OTP (e.g. Twilio Verify) instead of
  an allow-list.
- True two-way calendar sync via Google/Microsoft OAuth (auto-updates
  instead of re-exporting).
- A proper hosted database (Postgres/Turso/etc.) instead of the
  GitHub-as-storage workaround, once usage outgrows a small group.
- A real push/websocket update channel instead of the fragment polling
  described above, if latency below a few seconds or safe concurrent
  co-editing of the same event ever matters.
- Comments/reactions on events, a packing list, expense splitting,
  polls for undecided plans, push/SMS notifications for itinerary
  changes.
