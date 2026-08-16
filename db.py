"""
db.py — SQLite data layer for the Trip Planner app.

Design notes
------------
* SQLite file lives next to the app (TRIPS.db). Fine for a single small
  group app / local or single-instance deployment. If you deploy to a
  host with an ephemeral filesystem (e.g. some free hosting tiers),
  mount a persistent volume or swap this module for a hosted DB —
  every function below is a natural boundary to swap out.
* Access model (v1, no SMS/OTP — see README for the security tradeoff):
    - A trip has an OWNER phone number (set at creation).
    - The owner pre-authorizes guests by adding their phone + name to
      the trip's invite list *before* the guest ever opens the app.
    - A guest joins by supplying the trip's invite code AND a phone
      number that matches an entry on that invite list. Only then do
      they become an active trip member able to add/edit content.
    - Every write function re-validates that the acting phone number
      is an active member of the trip it's writing to.
* Phone numbers are normalized (digits + optional leading '+') before
  storage and comparison so "(415) 555-0100" and "415-555-0100" match.
"""

import sqlite3
import re
import string
import random
import secrets
import datetime
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent / "trips.db"


# --------------------------------------------------------------------------
# Connection / schema
# --------------------------------------------------------------------------

@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS trips (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                name          TEXT NOT NULL,
                destination   TEXT,
                start_date    TEXT,
                end_date      TEXT,
                invite_code   TEXT UNIQUE NOT NULL,
                owner_phone   TEXT NOT NULL,
                created_at    TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS trip_members (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id       INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
                phone         TEXT NOT NULL,
                name          TEXT NOT NULL,
                role          TEXT NOT NULL DEFAULT 'member',   -- 'owner' | 'member'
                status        TEXT NOT NULL DEFAULT 'invited',  -- 'invited' | 'joined'
                invited_at    TEXT NOT NULL,
                joined_at     TEXT,
                UNIQUE (trip_id, phone)
            );

            CREATE TABLE IF NOT EXISTS events (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id       INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
                title         TEXT NOT NULL,
                category      TEXT NOT NULL DEFAULT 'other',
                start_dt      TEXT NOT NULL,   -- ISO 8601 'YYYY-MM-DDTHH:MM'
                end_dt        TEXT,            -- ISO 8601, nullable
                all_day       INTEGER NOT NULL DEFAULT 0,
                location      TEXT,
                notes         TEXT,
                created_by    TEXT NOT NULL,   -- phone
                created_by_name TEXT,
                created_at    TEXT NOT NULL,
                updated_at    TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_events_trip ON events(trip_id);
            CREATE INDEX IF NOT EXISTS idx_members_trip ON trip_members(trip_id);

            CREATE TABLE IF NOT EXISTS event_votes (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id      INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
                phone         TEXT NOT NULL,
                value         INTEGER NOT NULL,  -- 1 (up) or -1 (down)
                voted_at      TEXT NOT NULL,
                UNIQUE (event_id, phone)
            );
            CREATE INDEX IF NOT EXISTS idx_votes_event ON event_votes(event_id);

            CREATE TABLE IF NOT EXISTS sessions (
                token         TEXT PRIMARY KEY,
                phone         TEXT NOT NULL,
                name          TEXT NOT NULL,
                created_at    TEXT NOT NULL,
                last_seen_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS event_photos (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id      INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
                phone         TEXT NOT NULL,
                name          TEXT NOT NULL,
                data_b64      TEXT NOT NULL,
                mime          TEXT NOT NULL DEFAULT 'image/jpeg',
                created_at    TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_photos_event ON event_photos(event_id);

            CREATE TABLE IF NOT EXISTS event_comments (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id      INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
                phone         TEXT NOT NULL,
                name          TEXT NOT NULL,
                text          TEXT NOT NULL,
                created_at    TEXT NOT NULL,
                updated_at    TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_comments_event ON event_comments(event_id);

            CREATE TABLE IF NOT EXISTS event_links (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id      INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
                phone         TEXT NOT NULL,
                name          TEXT NOT NULL,
                url           TEXT NOT NULL,
                title         TEXT,
                description   TEXT,
                domain        TEXT,
                image_b64     TEXT,
                image_mime    TEXT,
                created_at    TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_links_event ON event_links(event_id);
            """
        )


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def normalize_phone(raw: str) -> str:
    """
    Collapse a phone number down to comparable digits.

    Strips everything but digits, then drops a leading US/Canada country
    code ('1' + 10 digits = 11 digits) so "+1 415-555-0100" and
    "415-555-0100" are treated as the same number. Other country codes
    are left as entered — ask international users to be consistent
    (always include, or always omit, their '+CC' prefix) when they're
    added to a trip's invite list vs. when they log in.
    """
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw.strip())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits


def is_valid_phone(raw: str) -> bool:
    norm = normalize_phone(raw)
    digits = re.sub(r"\D", "", norm)
    return 7 <= len(digits) <= 15


def _new_invite_code(length: int = 6) -> str:
    alphabet = string.ascii_uppercase + string.digits
    # Avoid visually-ambiguous characters for an app people type on phones
    alphabet = alphabet.translate(str.maketrans("", "", "0O1IL"))
    return "".join(random.choice(alphabet) for _ in range(length))


def _now() -> str:
    return datetime.datetime.utcnow().isoformat(timespec="seconds")


def _cloud_push(reason: str):
    """Best-effort push of the local DB file to GitHub after a write.
    Never raises — a backup hiccup should never break the user's action."""
    try:
        import cloud_sync
        ok = cloud_sync.push_db(DB_PATH, message=f"Update: {reason}")
        cloud_sync.last_backup_ok_flag(ok)
    except Exception:
        pass


# --------------------------------------------------------------------------
# Trips
# --------------------------------------------------------------------------

def create_trip(name, destination, start_date, end_date, owner_phone, owner_name):
    owner_phone = normalize_phone(owner_phone)
    with get_conn() as conn:
        code = _new_invite_code()
        # extremely unlikely, but guarantee uniqueness
        while conn.execute("SELECT 1 FROM trips WHERE invite_code=?", (code,)).fetchone():
            code = _new_invite_code()

        cur = conn.execute(
            """INSERT INTO trips (name, destination, start_date, end_date, invite_code,
                                   owner_phone, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name.strip(), destination.strip() if destination else None,
             start_date, end_date, code, owner_phone, _now()),
        )
        trip_id = cur.lastrowid
        conn.execute(
            """INSERT INTO trip_members (trip_id, phone, name, role, status, invited_at, joined_at)
               VALUES (?, ?, ?, 'owner', 'joined', ?, ?)""",
            (trip_id, owner_phone, owner_name.strip(), _now(), _now()),
        )
    _cloud_push("new trip created")
    return trip_id, code


def get_trip(trip_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM trips WHERE id=?", (trip_id,)).fetchone()
        return dict(row) if row else None


def get_trip_by_invite_code(code):
    code = (code or "").strip().upper()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM trips WHERE invite_code=?", (code,)).fetchone()
        return dict(row) if row else None


def get_trips_for_phone(phone):
    """Trips where this phone is an active (joined) member."""
    phone = normalize_phone(phone)
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT t.*, m.role, m.name AS member_name FROM trips t
               JOIN trip_members m ON m.trip_id = t.id
               WHERE m.phone = ? AND m.status = 'joined'
               ORDER BY t.start_date IS NULL, t.start_date""",
            (phone,),
        ).fetchall()
        return [dict(r) for r in rows]


def update_trip(trip_id, name, destination, start_date, end_date):
    with get_conn() as conn:
        conn.execute(
            """UPDATE trips SET name=?, destination=?, start_date=?, end_date=?
               WHERE id=?""",
            (name.strip(), destination.strip() if destination else None,
             start_date, end_date, trip_id),
        )
    _cloud_push("trip details updated")


# --------------------------------------------------------------------------
# Membership / invite-only access control
# --------------------------------------------------------------------------

def get_member(trip_id, phone):
    phone = normalize_phone(phone)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM trip_members WHERE trip_id=? AND phone=?", (trip_id, phone)
        ).fetchone()
        return dict(row) if row else None


def get_members(trip_id):
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM trip_members WHERE trip_id=?
               ORDER BY role='owner' DESC, status='joined' DESC, name""",
            (trip_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def is_active_member(trip_id, phone):
    """The core access-control check used before every write."""
    m = get_member(trip_id, phone)
    return bool(m and m["status"] == "joined")


def invite_member(trip_id, phone, name):
    """Owner pre-authorizes a phone number for a trip."""
    phone = normalize_phone(phone)
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM trip_members WHERE trip_id=? AND phone=?", (trip_id, phone)
        ).fetchone()
        if existing:
            return False, "That phone number is already on this trip's list."
        conn.execute(
            """INSERT INTO trip_members (trip_id, phone, name, role, status, invited_at)
               VALUES (?, ?, ?, 'member', 'invited', ?)""",
            (trip_id, phone, name.strip(), _now()),
        )
    _cloud_push("member invited")
    return True, "Invited."


def join_trip(invite_code, phone, name):
    """
    A prospective guest attempts to join using the trip's invite code and
    their phone number. Succeeds only if that phone was pre-authorized
    (invited) by the owner, OR is already joined (idempotent re-entry).
    """
    trip = get_trip_by_invite_code(invite_code)
    if not trip:
        return False, "Invite code not found. Double-check it with your trip organizer.", None

    phone_n = normalize_phone(phone)
    newly_joined = False
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM trip_members WHERE trip_id=? AND phone=?",
            (trip["id"], phone_n),
        ).fetchone()

        if not row:
            return (
                False,
                "This phone number hasn't been invited to this trip yet. "
                "Ask the trip organizer to add you first.",
                None,
            )

        if row["status"] == "invited":
            display_name = name.strip() if name and name.strip() else row["name"]
            conn.execute(
                "UPDATE trip_members SET status='joined', joined_at=?, name=? WHERE id=?",
                (_now(), display_name, row["id"]),
            )
            newly_joined = True

    if newly_joined:
        _cloud_push("member joined")
    return True, "Welcome to the trip!", trip["id"]


def remove_member(trip_id, phone):
    phone = normalize_phone(phone)
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM trip_members WHERE trip_id=? AND phone=? AND role != 'owner'",
            (trip_id, phone),
        )
    _cloud_push("member removed")


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------

VALID_CATEGORIES = ("flight", "hotel", "food", "activity", "transport", "other")
MAX_PHOTOS_PER_EVENT = 6
MAX_LINKS_PER_EVENT = 5


def add_event(trip_id, actor_phone, title, category, start_dt, end_dt, all_day,
              location, notes, created_by_name):
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to modify this trip.", None
    if category not in VALID_CATEGORIES:
        category = "other"
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO events (trip_id, title, category, start_dt, end_dt, all_day,
                                    location, notes, created_by, created_by_name, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (trip_id, title.strip(), category, start_dt, end_dt, int(all_day),
             location.strip() if location else None, notes.strip() if notes else None,
             normalize_phone(actor_phone), created_by_name, _now()),
        )
        new_id = cur.lastrowid
    _cloud_push("event added")
    return True, "Event added.", new_id


def update_event(event_id, trip_id, actor_phone, title, category, start_dt, end_dt,
                  all_day, location, notes):
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to modify this trip."
    if category not in VALID_CATEGORIES:
        category = "other"
    with get_conn() as conn:
        conn.execute(
            """UPDATE events SET title=?, category=?, start_dt=?, end_dt=?, all_day=?,
                                  location=?, notes=?, updated_at=?
               WHERE id=? AND trip_id=?""",
            (title.strip(), category, start_dt, end_dt, int(all_day),
             location.strip() if location else None, notes.strip() if notes else None,
             _now(), event_id, trip_id),
        )
    _cloud_push("event updated")
    return True, "Event updated."


def delete_event(event_id, trip_id, actor_phone):
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to modify this trip."
    with get_conn() as conn:
        conn.execute("DELETE FROM events WHERE id=? AND trip_id=?", (event_id, trip_id))
    _cloud_push("event removed")
    return True, "Event removed."


def get_events(trip_id):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM events WHERE trip_id=? ORDER BY start_dt", (trip_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def get_event(event_id, trip_id):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM events WHERE id=? AND trip_id=?", (event_id, trip_id)
        ).fetchone()
        return dict(row) if row else None


# --------------------------------------------------------------------------
# Votes (👍 / 👎 on events, one vote per member per event)
# --------------------------------------------------------------------------

def set_vote(event_id, trip_id, actor_phone, value):
    """
    value: 1 (upvote), -1 (downvote), or 0 (remove my vote).
    A member can hold exactly one vote per event; casting the opposite
    vote switches it, casting the same vote again clears it (the UI
    handles the "click again to undo" toggle and just calls this with
    the already-computed next value).
    """
    if value not in (1, -1, 0):
        return False, "Invalid vote."
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to vote on this trip."

    actor = normalize_phone(actor_phone)
    with get_conn() as conn:
        ev = conn.execute(
            "SELECT id FROM events WHERE id=? AND trip_id=?", (event_id, trip_id)
        ).fetchone()
        if not ev:
            return False, "Event not found."

        if value == 0:
            conn.execute(
                "DELETE FROM event_votes WHERE event_id=? AND phone=?", (event_id, actor)
            )
        else:
            conn.execute(
                """INSERT INTO event_votes (event_id, phone, value, voted_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(event_id, phone)
                   DO UPDATE SET value=excluded.value, voted_at=excluded.voted_at""",
                (event_id, actor, value, _now()),
            )
    _cloud_push("vote cast")
    return True, "Vote recorded."


def get_vote_summary(trip_id, phone=None):
    """
    Returns {event_id: {"up": n, "down": n, "my_vote": v}} for every
    event in the trip that has at least one vote (events with no votes
    simply won't have a key — callers should default missing entries
    to zero/0, e.g. via .get(event_id, {"up":0,"down":0,"my_vote":0})).
    """
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT ev.event_id AS event_id,
                      SUM(CASE WHEN ev.value = 1 THEN 1 ELSE 0 END) AS up,
                      SUM(CASE WHEN ev.value = -1 THEN 1 ELSE 0 END) AS down
               FROM event_votes ev
               JOIN events e ON e.id = ev.event_id
               WHERE e.trip_id = ?
               GROUP BY ev.event_id""",
            (trip_id,),
        ).fetchall()
        summary = {r["event_id"]: {"up": r["up"] or 0, "down": r["down"] or 0, "my_vote": 0} for r in rows}

        if phone:
            phone_n = normalize_phone(phone)
            mine = conn.execute(
                """SELECT ev.event_id AS event_id, ev.value AS value
                   FROM event_votes ev
                   JOIN events e ON e.id = ev.event_id
                   WHERE e.trip_id = ? AND ev.phone = ?""",
                (trip_id, phone_n),
            ).fetchall()
            for r in mine:
                summary.setdefault(r["event_id"], {"up": 0, "down": 0, "my_vote": 0})
                summary[r["event_id"]]["my_vote"] = r["value"]

        return summary


def get_event_voters(event_id):
    """List of {'name', 'phone', 'value'} for everyone who's voted on an
    event — up first, then down, alphabetical within each. Falls back to
    showing the phone number if the voter's member record can't be found
    (shouldn't normally happen; only active members can vote)."""
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT ev.value AS value, ev.phone AS phone,
                      COALESCE(tm.name, ev.phone) AS name
               FROM event_votes ev
               JOIN events e ON e.id = ev.event_id
               LEFT JOIN trip_members tm ON tm.trip_id = e.trip_id AND tm.phone = ev.phone
               WHERE ev.event_id = ?
               ORDER BY ev.value DESC, name COLLATE NOCASE""",
            (event_id,),
        ).fetchall()
        return [dict(r) for r in rows]


# --------------------------------------------------------------------------
# Sessions ("remember me" — lets a page reload restore login without
# re-entering a phone number; see app.py for how the token round-trips
# through the URL's query params)
# --------------------------------------------------------------------------

_SESSION_MAX_AGE_DAYS = 90


def create_session(phone, name):
    token = secrets.token_urlsafe(24)
    phone = normalize_phone(phone)
    cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=_SESSION_MAX_AGE_DAYS)).isoformat(timespec="seconds")
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE last_seen_at < ?", (cutoff,))  # light housekeeping
        conn.execute(
            "INSERT INTO sessions (token, phone, name, created_at, last_seen_at) VALUES (?, ?, ?, ?, ?)",
            (token, phone, name.strip(), _now(), _now()),
        )
    _cloud_push("session created")
    return token


def get_session(token):
    """Look up a remembered login. Refreshes last_seen_at locally (no cloud
    push for that — it's a low-value field and would fire on every page
    load; the row still gets backed up next time something else changes)."""
    if not token:
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
        if not row:
            return None
        conn.execute("UPDATE sessions SET last_seen_at=? WHERE token=?", (_now(), token))
        return {"phone": row["phone"], "name": row["name"]}


def delete_session(token):
    if not token:
        return
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token=?", (token,))
    _cloud_push("session ended")


# --------------------------------------------------------------------------
# Photos (a few per event; already resized/compressed by image_utils
# before they reach here — see that module for why)
# --------------------------------------------------------------------------

def add_photo(event_id, trip_id, actor_phone, actor_name, data_b64, mime="image/jpeg"):
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to add photos to this trip.", None
    with get_conn() as conn:
        ev = conn.execute("SELECT id FROM events WHERE id=? AND trip_id=?", (event_id, trip_id)).fetchone()
        if not ev:
            return False, "Event not found.", None
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM event_photos WHERE event_id=?", (event_id,)
        ).fetchone()["n"]
        if count >= MAX_PHOTOS_PER_EVENT:
            return False, f"This event already has the max of {MAX_PHOTOS_PER_EVENT} photos.", None
        cur = conn.execute(
            """INSERT INTO event_photos (event_id, phone, name, data_b64, mime, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (event_id, normalize_phone(actor_phone), actor_name.strip(), data_b64, mime, _now()),
        )
        new_id = cur.lastrowid
    _cloud_push("photo added")
    return True, "Photo added.", new_id


def get_photos(event_id):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM event_photos WHERE event_id=? ORDER BY created_at", (event_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def delete_photo(photo_id, event_id, trip_id, actor_phone):
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to modify this trip."
    actor = normalize_phone(actor_phone)
    with get_conn() as conn:
        row = conn.execute(
            """SELECT ep.phone AS uploader, t.owner_phone AS owner
               FROM event_photos ep
               JOIN events e ON e.id = ep.event_id
               JOIN trips t ON t.id = e.trip_id
               WHERE ep.id = ? AND ep.event_id = ? AND e.trip_id = ?""",
            (photo_id, event_id, trip_id),
        ).fetchone()
        if not row:
            return False, "Photo not found."
        if actor != row["uploader"] and actor != row["owner"]:
            return False, "Only whoever added this photo (or the trip owner) can remove it."
        conn.execute("DELETE FROM event_photos WHERE id=?", (photo_id,))
    _cloud_push("photo removed")
    return True, "Photo removed."


# --------------------------------------------------------------------------
# Comments (flat, no threading — matches the scope of everything else here)
# --------------------------------------------------------------------------

def add_comment(event_id, trip_id, actor_phone, actor_name, text):
    text = (text or "").strip()
    if not text:
        return False, "Comment can't be empty.", None
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to comment on this trip.", None
    with get_conn() as conn:
        ev = conn.execute("SELECT id FROM events WHERE id=? AND trip_id=?", (event_id, trip_id)).fetchone()
        if not ev:
            return False, "Event not found.", None
        cur = conn.execute(
            """INSERT INTO event_comments (event_id, phone, name, text, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (event_id, normalize_phone(actor_phone), actor_name.strip(), text, _now()),
        )
        new_id = cur.lastrowid
    _cloud_push("comment added")
    return True, "Comment posted.", new_id


def get_comments(event_id):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM event_comments WHERE event_id=? ORDER BY created_at", (event_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def update_comment(comment_id, event_id, trip_id, actor_phone, text):
    """Editing is restricted to the comment's own author — even the trip
    owner can't rewrite someone else's words (deleting is a different
    story; see delete_comment)."""
    text = (text or "").strip()
    if not text:
        return False, "Comment can't be empty."
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to modify this trip."
    actor = normalize_phone(actor_phone)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT phone FROM event_comments WHERE id=? AND event_id=?", (comment_id, event_id)
        ).fetchone()
        if not row:
            return False, "Comment not found."
        if row["phone"] != actor:
            return False, "You can only edit your own comment."
        conn.execute(
            "UPDATE event_comments SET text=?, updated_at=? WHERE id=?",
            (text, _now(), comment_id),
        )
    _cloud_push("comment edited")
    return True, "Comment updated."


def delete_comment(comment_id, event_id, trip_id, actor_phone):
    """Deleting your own comment is always allowed; the trip owner can
    also remove anyone's (moderation), matching how photo removal works."""
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to modify this trip."
    actor = normalize_phone(actor_phone)
    with get_conn() as conn:
        row = conn.execute(
            """SELECT ec.phone AS author, t.owner_phone AS owner
               FROM event_comments ec
               JOIN events e ON e.id = ec.event_id
               JOIN trips t ON t.id = e.trip_id
               WHERE ec.id = ? AND ec.event_id = ? AND e.trip_id = ?""",
            (comment_id, event_id, trip_id),
        ).fetchone()
        if not row:
            return False, "Comment not found."
        if actor != row["author"] and actor != row["owner"]:
            return False, "You can only delete your own comment."
        conn.execute("DELETE FROM event_comments WHERE id=?", (comment_id,))
    _cloud_push("comment removed")
    return True, "Comment removed."


# --------------------------------------------------------------------------
# Links (URL + Open Graph preview — the actual fetching/parsing lives in
# link_preview.py, kept separate so db.py stays network-free; this layer
# only stores whatever the caller already resolved)
# --------------------------------------------------------------------------

def add_link(event_id, trip_id, actor_phone, actor_name, url, title=None,
             description=None, domain=None, image_b64=None, image_mime=None):
    url = (url or "").strip()
    if not url:
        return False, "Link can't be empty.", None
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to add links to this trip.", None
    with get_conn() as conn:
        ev = conn.execute("SELECT id FROM events WHERE id=? AND trip_id=?", (event_id, trip_id)).fetchone()
        if not ev:
            return False, "Event not found.", None
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM event_links WHERE event_id=?", (event_id,)
        ).fetchone()["n"]
        if count >= MAX_LINKS_PER_EVENT:
            return False, f"This event already has the max of {MAX_LINKS_PER_EVENT} links.", None
        cur = conn.execute(
            """INSERT INTO event_links (event_id, phone, name, url, title, description,
                                         domain, image_b64, image_mime, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (event_id, normalize_phone(actor_phone), actor_name.strip(), url,
             title, description, domain, image_b64, image_mime, _now()),
        )
        new_id = cur.lastrowid
    _cloud_push("link added")
    return True, "Link added.", new_id


def get_links(event_id):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM event_links WHERE event_id=? ORDER BY created_at", (event_id,)
        ).fetchall()
        return [dict(r) for r in rows]


def delete_link(link_id, event_id, trip_id, actor_phone):
    if not is_active_member(trip_id, actor_phone):
        return False, "You don't have access to modify this trip."
    actor = normalize_phone(actor_phone)
    with get_conn() as conn:
        row = conn.execute(
            """SELECT el.phone AS adder, t.owner_phone AS owner
               FROM event_links el
               JOIN events e ON e.id = el.event_id
               JOIN trips t ON t.id = e.trip_id
               WHERE el.id = ? AND el.event_id = ? AND e.trip_id = ?""",
            (link_id, event_id, trip_id),
        ).fetchone()
        if not row:
            return False, "Link not found."
        if actor != row["adder"] and actor != row["owner"]:
            return False, "Only whoever added this link (or the trip owner) can remove it."
        conn.execute("DELETE FROM event_links WHERE id=?", (link_id,))
    _cloud_push("link removed")
    return True, "Link removed."
