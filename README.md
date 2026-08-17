# 🧳 Trip Planner

A mobile-first, invite-only Streamlit app for planning a trip with a small
group: build a shared itinerary together, discuss it with photos and
comments, vote on what makes the cut, and export it to everyone's
calendar. Built as a v1 focused purely on **collaborative planning** —
no expense splitting yet (see Roadmap).

## What's new in this revision

1. **The "← My trips" button is a real tap target now.** It was the
   only button in the app missing `use_container_width=True`, leaving
   it hugging its own text at a narrow width inside an already-narrow
   column — genuinely small on a phone, not just visually modest. Fixed
   that specific button, and added a 44px minimum height (Apple's HIG
   minimum tap-target size) to every button app-wide as a baseline, so
   this class of bug is harder to reintroduce elsewhere by accident.
2. **Forms actually clear after you submit them.** Add an event, invite
   someone, join or create a trip — the form now visibly resets instead
   of sitting there still full of what you just typed, which read as
   "did that even work?" See "Forms clearing after submit" below for
   what this does and doesn't do (and an honest note on why "jump the
   screen to somewhere useful" has real limits in Streamlit).

<details>
<summary>Earlier revisions (links, photo uploads, visual redesign, photos/comments, voting, live updates, persistent login, mobile layout, GitHub backup) — click to expand</summary>

- **Links, with real preview cards.** Paste a URL onto an event and
  it's fetched server-side for its title/description/image (Open
  Graph data) and rendered as a clickable preview card that opens in a
  new tab — see "Links" below, including the SSRF protections that
  come with fetching a user-supplied URL from the server.
- **Upload any photo, any size — no manual resizing.** Streamlit's own
  upload cap is now a generous 40MB (`.streamlit/config.toml`), and
  `image_utils.py` automatically downscales and compresses whatever
  comes in, including full-resolution phone photos. iPhone HEIC photos
  work directly too, if `pillow-heif` is installed — see "Photo
  uploads" below.
- **A real visual redesign**, pushing native Streamlit + custom CSS as
  far as it reasonably goes: event cards are proper "post" cards
  (avatar, name, relative timestamp, category badge, then a light
  "action bar" for votes/comments/photos/links) instead of a single
  button with rows of bordered pills underneath — see "Visual design"
  below, including *why* this approach and not a custom component or a
  full rebuild.
- **Events feel like posts, not calendar rows.** Each card can carry
  photos and a comment thread, on top of vote counts — see "Photos and
  comments" below.
- **Tap the card to edit**, no separate ✏️/🗑️ icons — delete lives
  inside the edit form — see "Editing and deleting events" below.
- **Votes always fit in one row**, even on narrow phones.
- **See who voted** via a 👥 popover.
- **Live-ish updates** — Itinerary/Members auto-refresh every few
  seconds and interactions feel instant — see "Keeping everyone's view
  up to date" below.
- **Persistent login** — reloading no longer asks for your phone number
  again — see "Staying signed in" below.
- **Fluid mobile layout** — fixed a real overflow bug on narrow phones
  — see "Mobile layout" below.
- **GitHub-backed data persistence** for Streamlit Community Cloud —
  see "Deploying with persistent data" below.
- **👍 / 👎 voting** with live counters — see "Data model".

</details>

## Forms clearing after submit

Every "add something new" form (Add Event, Invite someone, Join a
trip, Create a trip) now visibly resets after a successful submit,
instead of sitting there full of what you just typed and leaving it
ambiguous whether the click registered.

**Why not just Streamlit's built-in `clear_on_submit=True`:** that
option clears a form on *any* submit — including a failed one. For a
multi-field form like Add Event, that means one small mistake (an
empty title, an end time before the start time) would wipe out
everything else you'd already filled in — category, date, location,
notes — forcing a full re-type over a one-field fix. Instead, `app.py`
has `form_key()` / `clear_form()`: each form's own Streamlit `key`
carries a generation counter that only increments after a *confirmed*
successful submit. Bumping a form's key makes Streamlit tear down and
recreate every widget inside it fresh (empty) on the next render,
without needing to individually re-key each field — but on a
validation failure, the key stays exactly the same, so whatever was
typed is still sitting right there to fix.

**On "move the focus somewhere that makes sense" — the honest version:**
Streamlit doesn't expose a way to programmatically switch which tab is
active, and I didn't want to ship a `<script>`-based scroll/focus hack
either — content added via `unsafe_allow_html` goes through
`innerHTML`, and `<script>` tags inserted that way are well-established
to simply not execute in browsers, so that "fix" would likely do
nothing while looking like it does something. What's actually
implemented: adding an event (the one action that happens on a
*different* tab from where its effect shows up) now surfaces a
prominent success banner — via the same `flash()` mechanism already
used for "trip created"/"joined trip" — right above the tab bar, not a
small toast easy to miss, explicitly telling you to check the
Itinerary tab. Actions that happen inline on the same screen (inviting
someone, voting, commenting) use a toast with the specific name/title
in the message, which is the correct tool there since those actions
run inside an auto-refreshing fragment where `flash()` wouldn't
reliably show (a fragment-scoped rerun doesn't re-execute the part of
the page `flash()` renders into).

## Links

Pasting a link onto an event gets you a real preview card — image,
title, domain — that opens in a new tab, not just a raw URL sitting in
a text field.

**Why a dedicated attachment type instead of putting it in notes:**
notes is (deliberately) plain text rendered through `st.caption` —
embedding a rich preview card inside it would mean either regex-parsing
URLs out of free-form text (fragile: what if there's commentary *and* a
link in the same note?) or turning notes into raw HTML, which reopens
all the injection-escaping care that went into keeping it as plain text
in the first place. A dedicated `event_links` table — mirroring how
photos and comments already work — keeps notes as freeform text, lets
an event carry more than one link, and gives each one its own clean
card. Same permission model as photos/comments: anyone can add a link,
whoever added it (or the trip owner) can remove it.

**Fetching a URL server-side is a real security surface, so it's
treated like one.** Getting a title/description/image means the app
has to fetch whatever page the person pastes — which is a classic SSRF
(server-side request forgery) vector if done carelessly: someone could
paste an internal-looking address to probe whatever network the app
happens to be deployed on. `link_preview.py` defends against this
specifically:

- Only `http`/`https` URLs are ever fetched — `javascript:`, `file://`,
  `data:`, `ftp://`, etc. are rejected up front, checked *before* any
  URL normalization happens (an earlier draft of this only caught those
  by accident, because a scheme like `javascript:` would fail to
  resolve as a hostname later — that's relying on luck, not validation,
  and was fixed before shipping).
- Before every request — including each individual redirect hop, not
  just the first URL — the hostname is resolved and every IP it
  resolves to is checked against private/loopback/link-local/reserved/
  multicast ranges (this is what stops the notorious cloud metadata
  address `169.254.169.254`, among others). Redirects are followed
  manually, capped at 4 hops, specifically so each hop gets this same
  check — `requests`' automatic redirect-following would skip it
  entirely.
- Response size is capped while streaming, for both the page and any
  preview image, and a short timeout keeps one slow site from stalling
  the app for everyone else using it.
- A fetched OG image is run through the exact same `image_utils`
  compression as an uploaded photo — same size discipline, same
  storage format.
- Bad *input* (empty string, a disallowed scheme, a host that resolves
  somewhere private) raises a clear error meant for the person adding
  the link. Anything that goes wrong on the *network* side (timeout,
  404, a page with no Open Graph tags, not HTML at all) degrades
  gracefully to a plain clickable link instead of failing outright — a
  bare link is still useful even without a fancy preview.
- The preview card's own HTML is built from data that isn't fully
  trusted even after all of the above — a page's `og:title` is *that
  site's* content, not something the trip member typed — so it's
  escaped exactly as carefully as any user-typed text before being
  placed into the page, including inside the `href` attribute itself
  (tested specifically against a URL crafted to try to break out of
  that attribute with a stray quote character).

**Honest limitation:** this sandbox has no live network access, so
`link_preview.py`'s core logic (URL validation, the SSRF host-safety
checks, the Open Graph HTML parser, redirect handling, and the
escaping in the preview card itself) was tested thoroughly — including
against real adversarial inputs — using literal IP addresses and a
mocked `requests`/DNS layer rather than actual internet fetches. See
"Testing performed" below for specifics. Real-world sites' HTML in the
wild is messier than any fixture; worth a real test against a few
actual URLs before trusting this fully.

## Visual design: why Streamlit + CSS, not a custom component

The itinerary was pushed to look like a real social feed (avatars,
relative timestamps, category badges, a proper action bar) entirely
using native Streamlit widgets and layout primitives plus custom CSS —
deliberately, not a full custom Streamlit Component (a small embedded
React/JS app) or a rebuild on something like React/Next.js with its own
API backend.

That's a real trade-off, made explicitly rather than by default:

- A custom component or a full frontend rebuild has a **higher visual
  ceiling** — truly native-feeling gestures, animations, and layout
  freedom that CSS-on-top-of-Streamlit-widgets can't fully reach.
- But building either of those *correctly* needs a JS build toolchain
  (npm packages for React/TypeScript/a bundler) and, critically, a real
  browser to actually verify the result — neither of which was
  available in the environment this was built in (no network access
  for `npm install`, no way to launch a live browser). Shipping
  untested JavaScript for something this interactive would trade a
  known, verifiable UI for an unverifiable one.
- The approach actually used — real Streamlit layout primitives
  (`st.container(border=True)`, `st.columns`, `st.popover`) styled with
  CSS — is something every line of which could be reasoned about,
  tested via the existing backend suite, and reviewed with confidence
  in how Streamlit's documented features behave. See "Card structure"
  below for a specific example of choosing a documented feature over a
  DOM-structure-dependent hack for exactly this reason.

**If this app outgrows what CSS-on-Streamlit can do** — truly native
gestures, complex animation, drag-and-drop reordering — the next step
up is a custom Streamlit Component (still deployable via Streamlit
Cloud, moderate lift) before a full separate frontend (large lift, a
genuinely different product and deployment story). Worth revisiting if
the "not quite native" feeling becomes a real blocker rather than a
polish gap.

## Card structure

Event cards use `st.container(border=True)` — an official, documented
Streamlit layout feature — instead of the earlier approach of an
invisible marker span plus a CSS *sibling* selector to fake a colored,
left-aligned "card" out of a bare button. The new CSS targets
`div[data-testid="stVerticalBlockBorderWrapper"]`, the testid Streamlit
itself uses for the `border=True` feature, which is materially more
future-proof than keying off the incidental shape of `st.markdown`'s
generated HTML (which isn't part of Streamlit's public API and could
change). Concretely:

- The event **title button** is styled left-aligned/bold via a CSS rule
  that only matches a button that's a *direct child* of a bordered
  card's vertical block — every other button in a card (votes,
  photo/comment/voter popovers) is nested one level deeper inside
  `st.columns`, so this can't accidentally style them.
- **Category color** moved from a border-hack to a proper badge pill
  (icon + label, tinted with the category's color) in the card header
  — more legible, and no CSS trick required at all.
- **Secondary buttons app-wide** (not just on cards) got a lighter,
  borderless "ghost button" treatment — closer to how Facebook/X render
  Like/Comment/Share — while primary actions (an active vote, Save,
  Post, Add) keep the filled gradient look, so the thing you *did* is
  still the visually loud one.
- **Avatars** are small CSS-drawn colored circles with the person's
  initial (`avatar_html` in `app.py`), color picked deterministically
  from their name (a stable character-sum, not Python's `hash()`, which
  is randomized per-process and would give someone a different color
  every server restart) — not real photos, since there's no
  authentication step that would give us one.
- **Relative timestamps** ("2h ago", "Yesterday", "Aug 12") on events
  and comments, computed from the existing `created_at` timestamps —
  no schema change needed for this part.

## Photo uploads

People can upload a photo of any size or resolution — there's
deliberately no client-side "please resize your photo first" step,
since that would just make the app harder to use. Two things make this
work end to end:

- **`.streamlit/config.toml`** raises Streamlit's own upload limit
  (`maxUploadSize`) to 40MB — high enough that no realistic phone photo
  gets rejected before it even reaches the app's code, while still
  guarding against something pathological (an accidentally-selected
  video file, say) exhausting memory on a small hosting plan.
- **`image_utils.py`** then downscales and re-compresses whatever comes
  in — tested in this environment against a simulated 8000×6000 photo,
  which compressed down to a few KB in about 3 seconds, no user
  intervention needed at any point.
- **HEIC/HEIF (iPhone's default photo format)** support is optional and
  automatic: if `pillow-heif` is installed (it's in `requirements.txt`),
  `image_utils` registers it with Pillow on import and HEIC files just
  work; if it's ever missing for some reason, the app degrades
  gracefully to JPEG/PNG/WEBP-only rather than crashing, and the
  file-picker and error messages adjust themselves accordingly
  (`image_utils.HEIC_SUPPORTED`). **Honest caveat:** `pillow-heif`
  wasn't installable in this sandbox (no network access), so this
  specific path is implemented against its well-documented, stable API
  but not run end-to-end here — worth a real test upload from an iPhone
  before assuming it's flawless.

## Photos and comments

Every event card can now carry a small photo gallery and a comment
thread — the "Facebook post" feel this was explicitly redesigned
toward, rather than a plain calendar-entry look:

- **Collapsed by default, but not empty.** The card still shows just
  title/time/location/votes at a glance — but if there's a photo, its
  thumbnail shows inline, and if there are comments, the latest one
  previews as a caption (`💬 3 · Bianca: "Can't wait!"`). You don't have
  to open anything to see that a post has activity.
- **📷 and 💬 buttons** open a popover with the full photo gallery (up
  to `db.MAX_PHOTOS_PER_EVENT` = 6 per event) or the full comment
  thread. Any active trip member can add a photo or a comment from
  there.
- **Permissions**, matching what was asked for: you can always edit or
  delete your own comment; you cannot edit someone else's, but the
  **trip owner can delete anyone's** comment or photo (moderation,
  same as removing a member) — deleting your own photo/comment always
  works regardless of role.
- **Photos are resized and re-compressed** before they're stored (see
  `image_utils.py`) — downscaled to a max of 1280px on the long edge
  and re-encoded as JPEG (~72% quality), with EXIF orientation applied
  first so sideways/upside-down phone photos come out right-side-up.
  This is what keeps the database (and every GitHub backup push)
  reasonably sized — a raw phone photo can be 5-10MB; a compressed one
  is usually well under 100KB.

**Worth testing on a real device:** the 📷/💬 popovers are meant to stay
open while the itinerary's background auto-refresh fires (every
`AUTO_REFRESH_SECONDS`) — Streamlit's fragment model is designed not to
reset open popovers or in-progress typing when a fragment reruns itself
on a timer, and any text you've typed is safe either way since it lives
in server-side session state, not the popover's open/closed UI state.
I'm fairly confident this holds, but a live browser is the one thing
that couldn't be verified in the environment this was built in — if a
popover ever does snap shut mid-typing on your device, the fix is
raising `AUTO_REFRESH_SECONDS` or turning off auto-refresh while a
popover is open (not implemented here, but a small addition if needed).

## Editing and deleting events

Each event in the Itinerary tab is now a single tappable "card" (really
a full-width button styled to look like one) — tap the title/time/
location area anywhere and it opens straight into edit mode, no
separate Edit icon needed. The category emoji and a colored left accent
bar (matching the category color) still show at a glance without
opening anything.

Delete moved from its own icon into the edit form: open an event, and
"🗑️ Delete" sits next to Save/Cancel. Clicking it doesn't delete
immediately — it shows the same "are you sure?" confirmation as before,
just inside the edit view instead of inline in the list.

**Implementation note, since this is a slightly unusual technique:**
Streamlit buttons can't contain arbitrary rich HTML in their label, so
the "styled card" look (colored left border, left-aligned text) is
achieved with a small CSS trick in `styles.py`: an invisible marker
`<span data-cat="...">` is rendered via `st.markdown` immediately
before the event's `st.button`, and a CSS *sibling* selector
(`div[data-testid="stMarkdown"]:has(.tp-card-marker) + div[data-testid="stButton"] button`)
styles the button that immediately follows it. It's a sibling selector
specifically (not an ancestor `:has()` match) so it can only ever touch
that one button, not accidentally style unrelated buttons elsewhere on
the page. If a future Streamlit version renames these internal
`data-testid` attributes, the worst case is a graceful visual
degradation to a plain rounded button — not a functional break; the
click-to-edit behavior itself doesn't depend on this CSS at all.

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

**Photos make this heavier.** The whole `trips.db` file is re-uploaded
on every backup push — fine for a text-only trip, but photos (even
compressed, see "Photos and comments" above) add real size. `push_db`
debounces automatic pushes to at most once every
`_MIN_PUSH_INTERVAL_SECONDS` (5s), so a burst of edits — like adding
several photos in a row — triggers one upload, not one per photo. This
only affects backup timing, never what people see live in the app
(that's always read straight from the local SQLite file). The "Back up
now" button always forces an immediate real push regardless of the
debounce.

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
  and removes its votes. `db.get_event_voters` resolves votes back to
  member names for the "who voted" popover — votes aren't anonymous
  within a trip, by design, for a small-group planning tool.
- `event_photos` — one row per photo: event, uploader phone/name, the
  compressed image as base64 text, mime type, timestamp. Capped at
  `db.MAX_PHOTOS_PER_EVENT` (6) per event. Cascades on event delete.
- `event_comments` — one row per comment: event, author phone/name,
  text, created/updated timestamps. Flat, no reply-threading. Cascades
  on event delete. Editing is author-only; deleting is author-or-owner.
- `event_links` — one row per link: event, adder phone/name, the URL,
  and whatever `link_preview.py` could resolve for it (title,
  description, domain, a compressed preview image). Capped at
  `db.MAX_LINKS_PER_EVENT` (5) per event. Cascades on event delete.
  Deleting is adder-or-owner, same pattern as photos.
- `sessions` — token → phone/name, for the "stay signed in across a
  reload" feature above. Not tied to a specific trip.

In v1, any joined member can add, edit, delete, or vote on **any** event
on the trip (not just their own), and can add photos/comments/links to
any event — that matches how most small-group trip planning actually
works (whoever books the hotel adds it, but everyone can fix a typo,
move an activity, vote it up/down, or drop in a photo or a link). The
two exceptions are narrower: only the comment's own author can edit its
text, and only the **trip owner** can manage the invite list, remove
members, edit the
trip's name/destination/dates, or moderate (delete) someone else's
photo/comment.

## Project structure

```
app.py                  Streamlit UI, screens, and page routing
db.py                   SQLite schema + all data access / access-control checks
cloud_sync.py           Optional GitHub-backed backup/restore of trips.db
image_utils.py          Photo resize/compression before storage
link_preview.py         SSRF-safe Open Graph link preview fetching
ics_utils.py            Calendar (.ics) file generation, Google Calendar links
styles.py               Fluid, mobile-first CSS + category/avatar colors
.streamlit/config.toml  Raises Streamlit's upload size limit
requirements.txt
```

## Testing performed

Streamlit couldn't be installed in the sandbox this was built in (no
network egress), so testing was split. Pillow happened to already be
present, though, so the photo pipeline could be tested for real rather
than just reviewed:

- `db.py` and `ics_utils.py` are pure stdlib and were exercised with
  scripted tests covering: phone normalization across formats, blocked
  join attempts (wrong code, non-invited phone), successful invite →
  join flow, access-controlled add/update/delete of events, multi-trip
  membership lookups, `.ics`/Google Calendar link generation for timed
  and all-day events, and the vote toggle/switch/undo logic including
  cascade-delete of votes when an event is removed.
- `image_utils.compress_image_to_b64` was tested with real generated
  images (via Pillow, actually installed in this sandbox): a large JPEG
  gets downscaled and shrinks meaningfully in byte size; a PNG with an
  alpha channel correctly flattens to RGB; a small image is *not*
  upscaled; a photo with EXIF orientation metadata comes out correctly
  rotated (a very common real bug with phone camera uploads); and
  non-image bytes raise a clean `UnsupportedImageError` instead of
  crashing.
- `db.add_photo` / `get_photos` / `delete_photo` and `db.add_comment` /
  `get_comments` / `update_comment` / `delete_comment` were tested
  directly: the photo cap (`MAX_PHOTOS_PER_EVENT`) is enforced; only the
  uploader or the trip owner can delete a photo; only a comment's own
  author can edit it; the trip owner can delete anyone's comment but
  not edit it; non-members are blocked from all of the above; and
  deleting an event cascades away its photos and comments.
- `cloud_sync.py` was tested against a mocked GitHub Contents API
  (fake `requests`/`streamlit.secrets`) covering: first-run pull with no
  remote file yet, create-then-pull round-trip byte-for-byte, update
  with the correct `sha`, one retry-then-succeed on a simulated 409
  conflict, a safe no-op with secrets unset, and the new push debounce
  (5 rapid automatic pushes collapse into 1 real network call; `force=
  True` always bypasses it; a push after the debounce window elapses
  goes through normally).
- An end-to-end test wired `db.py` to the mocked GitHub API, performed
  real writes (create trip, add event, cast a vote, add a photo, post a
  comment), **deleted the local database file entirely** to simulate a
  Streamlit Cloud redeploy, then restored it via `cloud_sync.pull_db`
  and confirmed the trip/event/vote/photo/comment data came back
  intact.
- `db.create_session` / `get_session` / `delete_session` were tested
  directly: token issued → resolves back to phone/name; unknown/empty
  token → `None`; deleted token stops resolving; and a scenario where a
  removed member's session token still resolves their *identity* but
  `is_active_member` correctly denies trip access — confirming access
  control is re-checked live and not just trusted from a saved login.
- `db.get_event_voters` was tested for correct up/down grouping and
  ordering, that deleting an unrelated event leaves other events' votes
  untouched, and that deleting the voted-on event itself cascades its
  votes away — same regression suite re-run clean after the click-to-
  edit/delete-in-form UI refactor and again after adding photos/comments.
- `app.py` was syntax-checked (`py_compile`) and reviewed line-by-line
  for Streamlit API correctness, session-state handling across reruns,
  the file-uploader/comment-box "clear after submit" pattern (a real
  Streamlit gotcha — widgets don't self-clear on rerun, which without
  the generation-counter trick used here would silently re-add the same
  photo on a second click), and an HTML-injection risk in the styled
  cards (fixed by escaping all user-supplied text before it's
  interpolated into `unsafe_allow_html` blocks).
- The new HTML-generating helpers (`avatar_html`, `category_badge_html`,
  `relative_time`, `_stable_color_index`) were exercised directly:
  correct output for normal names, a deliberate XSS-style name
  (`<script>...`) confirmed to never leak an unescaped tag into the
  page (the avatar only ever renders one truncated-then-escaped
  character, so there's no way for a full injected tag to survive
  regardless), unknown categories falling back to "Other", deterministic
  color assignment across repeated calls, and `relative_time` checked
  across every bucket (just now / minutes / hours / yesterday / days /
  older) plus edge cases — empty input, unparseable input, and a
  future timestamp from clock skew, which correctly clamps to "just
  now" instead of a negative or garbled value.
- A simulated 8000×6000 (very large, deliberately larger than a typical
  phone photo) JPEG was run through `image_utils.compress_image_to_b64`
  end to end to confirm the "no manual resizing" claim actually holds
  under a worst-case input, not just a small test image.
- `link_preview.py`'s URL validation was tested against real adversarial
  input — `javascript:`, `file://`, `data:`, `ftp://`, mixed-case scheme
  tricks — confirming each is rejected *before* any normalization
  happens (not relying on a malformed hostname simply failing to
  resolve, which is what an earlier draft accidentally depended on).
  The SSRF host-safety check was tested directly against literal
  addresses across every blocked range (loopback, RFC1918 private,
  link-local — including the specific cloud-metadata address
  `169.254.169.254` — reserved, multicast, both IPv4 and IPv6) versus
  legitimate public IPs, without needing real network access since
  literal IPs skip DNS entirely. The Open Graph HTML parser was tested
  against realistic fixtures: full tag extraction, falling back to
  `<title>` when there's no OG data, malformed/unclosed HTML not
  crashing it, relative image URLs resolving correctly, and duplicate
  meta tags keeping the first value. `fetch_preview` was tested
  end-to-end against a mocked `requests` + DNS layer covering: a normal
  successful fetch, a redirect chain being followed correctly, **a
  redirect specifically aimed at the cloud metadata address being
  blocked and that address never actually being requested**, a
  non-HTML content type falling back gracefully, a connection error not
  crashing anything, a redirect loop capped at `MAX_REDIRECTS` rather
  than looping forever, and a 404 response falling back gracefully. The
  preview card's HTML was tested against a page supplying a malicious
  `og:title`/`og:description` (a `<script>` tag) and a URL crafted to
  try to break out of the `href` attribute with a stray quote character
  — both confirmed to end up as inert, escaped text.
- `form_key`/`clear_form`'s generation-counter logic was tested against
  a simulated `session_state`: the key stays identical across a failed
  submit (confirming input would be preserved), changes after a
  confirmed success (confirming Streamlit would render fresh empty
  widgets), and per-form counters were confirmed independent of each
  other (clearing one form's generation doesn't touch another's).
- Please still smoke-test `streamlit run app.py` yourself on a real
  phone before relying on this for a real trip — an actual browser
  render, especially of the new card layout, the popover-during-auto-
  refresh behavior noted above, a real HEIC upload from an iPhone,
  `link_preview.py` against real websites (their HTML is messier than
  any test fixture), and the flash-banner/form-clearing behavior in a
  live browser (the generation-counter logic is verified in isolation,
  but Streamlit's actual widget-teardown-on-key-change behavior — the
  mechanism this whole fix leans on — is documented behavior I'm
  confident in, not something re-verifiable without a real browser
  here), is the one thing that couldn't be done here.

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
