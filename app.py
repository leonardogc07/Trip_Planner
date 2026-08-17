"""
app.py — Trip Planner: mobile-first collaborative vacation planning.

Run locally:
    streamlit run app.py

v1 scope (see README.md for full notes / roadmap):
  * Collaborative itinerary planning for a trip (add/edit/delete events).
  * Invite-only access: an owner pre-authorizes phone numbers; a guest
    joins with the trip's invite code + a matching phone number.
  * Calendar "sync" via .ics export (per event and full itinerary) plus
    one-click "Add to Google Calendar" links.
"""

import datetime
import html
import base64

import streamlit as st

import db
import ics_utils
import cloud_sync
import image_utils
import link_preview
from styles import CATEGORY_META, AVATAR_PALETTE, inject as inject_css

st.set_page_config(
    page_title="Trip Planner",
    page_icon="🧳",
    layout="centered",
    initial_sidebar_state="collapsed",
)


@st.cache_resource
def _bootstrap():
    """
    Runs exactly once per server process (not per browser session, not
    per rerun) thanks to st.cache_resource. Restores the last GitHub-
    backed copy of the database — if cloud backup isn't configured this
    is a no-op and we just use whatever's on local disk.
    """
    cloud_sync.pull_db(db.DB_PATH)
    db.init_db()
    return True


_bootstrap()
inject_css(st)

AUTO_REFRESH_SECONDS = 6


# ==========================================================================
# Session state
# ==========================================================================

def _init_state():
    defaults = {
        "phone": None,          # normalized phone of the signed-in person
        "name": "",             # their display name
        "session_token": None,  # "remember me" token mirrored into the URL
        "trip_id": None,        # currently open trip
        "edit_event_id": None,  # event being edited, if any
        "confirm_delete_id": None,
        "flash": None,          # (level, message) shown once after a rerun
    }
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)


_init_state()


def _restore_session_from_url():
    """
    Streamlit's session_state lives only as long as the browser tab's
    connection to the server — a manual page reload starts a brand-new
    one and would normally force the person to re-enter their phone
    number every time. To make login "sticky" across reloads, the login
    token (and, while inside a trip, the trip id) are mirrored into the
    page's URL query params, which the browser *does* keep across a
    reload. On a fresh session with no session_state yet, we look for
    that token in the URL and use it to log the person back in
    automatically.
    """
    if st.session_state["phone"]:
        return  # already logged in this session — nothing to restore
    token = st.query_params.get("s")
    if not token:
        return
    sess = db.get_session(token)
    if not sess:
        st.query_params.clear()  # stale/invalid link — don't keep pointing at it
        return
    st.session_state["phone"] = sess["phone"]
    st.session_state["name"] = sess["name"]
    st.session_state["session_token"] = token

    trip_param = st.query_params.get("t")
    if trip_param:
        try:
            trip_id = int(trip_param)
        except ValueError:
            trip_id = None
        if trip_id and db.is_active_member(trip_id, sess["phone"]):
            st.session_state["trip_id"] = trip_id
        else:
            del st.query_params["t"]


def _sync_trip_url():
    """Keep the URL's trip id in sync with session_state so a reload reopens the same trip."""
    if st.session_state.get("trip_id"):
        st.query_params["t"] = str(st.session_state["trip_id"])
    elif "t" in st.query_params:
        del st.query_params["t"]


_restore_session_from_url()


def flash(level, message):
    st.session_state["flash"] = (level, message)


def show_flash():
    if st.session_state["flash"]:
        level, message = st.session_state["flash"]
        getattr(st, level)(message)
        st.session_state["flash"] = None


def form_key(base_name: str) -> str:
    """
    Generation-suffixed key for an st.form — the fix for forms staying
    visibly filled-out after a successful submit, which reads as "did
    that even work?" to the person using it. Streamlit's own
    `clear_on_submit=True` clears the form on ANY submit, including a
    failed validation — which would wipe out a mostly-filled-in form
    over one typo, forcing a full re-type. Bumping this form's own key
    (via clear_form, below) only after a *confirmed* success gets the
    same "ready for the next one" reset without that downside: every
    widget inside the form is torn down and recreated fresh the moment
    the form's own key changes, without needing to individually
    re-key each field.
    """
    gen = st.session_state.get(f"{base_name}_gen", 0)
    return f"{base_name}_{gen}"


def clear_form(base_name: str):
    """Call right before st.rerun() on a successful submit — see form_key."""
    gen_key = f"{base_name}_gen"
    st.session_state[gen_key] = st.session_state.get(gen_key, 0) + 1


# ==========================================================================
# Small helpers
# ==========================================================================

def fmt_time(iso_dt: str) -> str:
    t = datetime.datetime.fromisoformat(iso_dt)
    hour12 = t.strftime("%I").lstrip("0") or "12"
    return f"{hour12}:{t.strftime('%M %p')}"


def fmt_date_heading(d: datetime.date) -> str:
    day = str(d.day)
    return d.strftime(f"%A, %b {day}")


def parse_date_part(iso_dt: str) -> datetime.date:
    return datetime.datetime.fromisoformat(iso_dt).date()


def combine(date_val: datetime.date, time_val: datetime.time) -> str:
    return datetime.datetime.combine(date_val, time_val).isoformat(timespec="minutes")


def trip_date_range_label(trip: dict) -> str:
    s, e = trip.get("start_date"), trip.get("end_date")
    if s and e:
        return f"{s} → {e}"
    if s:
        return f"Starts {s}"
    return "Dates TBD"


def esc(text) -> str:
    """Escape user-supplied text before it goes into an unsafe_allow_html block."""
    return html.escape(str(text)) if text else ""


def _stable_color_index(name: str, n: int) -> int:
    """Deterministic (not Python's randomized hash()) so the same name
    always maps to the same avatar color, across reruns and restarts."""
    return sum(ord(c) for c in (name or "")) % n if n else 0


def avatar_html(name: str, size: int = 32) -> str:
    """A small colored circle with the person's initial — used next to
    names on event cards and comments, since we don't have real profile
    photos. Purely decorative HTML (no interactivity), so it doesn't
    need any of the CSS-hook tricks the clickable elements do."""
    clean = (name or "?").strip()
    initial = esc(clean[:1].upper()) if clean else "?"
    color = AVATAR_PALETTE[_stable_color_index(clean, len(AVATAR_PALETTE))]
    font_size = round(size * 0.42, 1)
    return (
        f'<span style="display:inline-flex;align-items:center;justify-content:center;'
        f'width:{size}px;height:{size}px;min-width:{size}px;border-radius:50%;'
        f'background:{color};color:#ffffff;font-weight:700;font-size:{font_size}px;'
        f'line-height:1;flex-shrink:0;">{initial}</span>'
    )


def category_badge_html(category: str) -> str:
    meta = CATEGORY_META.get(category, CATEGORY_META["other"])
    return (
        f'<span style="display:inline-flex;align-items:center;gap:4px;padding:3px 10px;'
        f'border-radius:999px;background:{meta["color"]}22;color:{meta["color"]};'
        f'font-size:0.72rem;font-weight:700;white-space:nowrap;flex-shrink:0;">'
        f'{meta["icon"]} {esc(meta["label"])}</span>'
    )


def link_preview_card_html(link: dict) -> str:
    """A clickable link-preview card (image + title + domain), a real
    <a target="_blank"> — not a Streamlit widget — since that's the
    correct, simplest tool for 'open this in a new tab' and doesn't
    need any of the CSS/rerun-scoping care the interactive elements do.
    Everything interpolated here can originate from a third-party
    website's own HTML (og:title etc.), not just the person who pasted
    the link, so it's escaped just as carefully as user-typed text."""
    title = esc(link.get("title") or link["url"])
    domain = esc(link.get("domain") or "")
    url = esc(link["url"])
    if link.get("image_b64"):
        img_html = (
            f'<img src="data:{esc(link.get("image_mime") or "image/jpeg")};base64,{link["image_b64"]}" '
            f'style="width:100%;height:140px;object-fit:cover;display:block;">'
        )
    else:
        img_html = ""
    return (
        f'<a href="{url}" target="_blank" rel="noopener noreferrer" '
        f'style="display:block;text-decoration:none;border:1px solid rgba(20,20,43,0.10);'
        f'border-radius:12px;overflow:hidden;margin:6px 0;background:#fff;">'
        f'{img_html}'
        f'<div style="padding:8px 10px;">'
        f'<div style="font-weight:600;font-size:0.85rem;color:#14142B;'
        f'overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{title}</div>'
        f'<div style="font-size:0.72rem;color:#8A8A9A;">🔗 {domain}</div>'
        f'</div></a>'
    )


def _short_month_day(dt: datetime.datetime) -> str:
    return f"{dt.strftime('%b')} {dt.day}"


def relative_time(iso_str: str) -> str:
    """'2h ago' / 'Yesterday' / 'Aug 12' style timestamp, Facebook/X-ish,
    for event and comment headers. Falls back to blank on bad input
    rather than raising — this is decorative, never worth crashing a
    card over."""
    if not iso_str:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(iso_str)
    except ValueError:
        return ""
    seconds = (datetime.datetime.utcnow() - dt).total_seconds()
    if seconds < 0:
        seconds = 0
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    if seconds < 86400 * 2:
        return "Yesterday"
    if seconds < 86400 * 7:
        return f"{int(seconds // 86400)}d ago"
    return _short_month_day(dt)


# ==========================================================================
# Screen: identify (phone + name gate)
# ==========================================================================

def render_identify():
    st.markdown(
        """
        <div class="tp-hero">
            <h1>🧳 Trip Planner</h1>
            <p>Plan trips together — invite-only, no chaos.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    show_flash()

    st.markdown("##### Who's this?")
    st.caption(
        "Enter your phone number so we can check it against trips you've "
        "been invited to — this is how the app keeps trips private to your group."
    )
    with st.form("identify_form", clear_on_submit=False):
        phone = st.text_input("Phone number", placeholder="e.g. (415) 555-0100")
        name = st.text_input("Your name", placeholder="e.g. Alex")
        submitted = st.form_submit_button("Continue", type="primary", use_container_width=True)

    if submitted:
        if not db.is_valid_phone(phone):
            st.error("Please enter a valid phone number.")
        elif not name.strip():
            st.error("Please enter your name.")
        else:
            norm_phone = db.normalize_phone(phone)
            clean_name = name.strip()
            st.session_state["phone"] = norm_phone
            st.session_state["name"] = clean_name
            token = db.create_session(norm_phone, clean_name)
            st.session_state["session_token"] = token
            st.query_params["s"] = token
            st.rerun()


# ==========================================================================
# Screen: trip picker (my trips / join / create)
# ==========================================================================

def render_trip_picker():
    trips = db.get_trips_for_phone(st.session_state["phone"])

    st.markdown(
        f"""
        <div class="tp-hero">
            <h1>👋 Hi, {esc(st.session_state['name'])}</h1>
            <p>Here's your trip planner.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    show_flash()

    top = st.columns([3, 1])
    with top[1]:
        if st.button("Log out", use_container_width=True):
            db.delete_session(st.session_state.get("session_token"))
            st.session_state["phone"] = None
            st.session_state["name"] = ""
            st.session_state["session_token"] = None
            st.session_state["trip_id"] = None
            st.query_params.clear()
            st.rerun()

    tab_labels = ["My Trips", "Join a Trip", "Start a Trip"]
    tabs = st.tabs(tab_labels)

    with tabs[0]:
        if not trips:
            st.markdown(
                """
                <div class="tp-empty">
                    <span class="tp-empty-emoji">🗺️</span>
                    No trips yet. Join one with an invite code, or start your own.
                </div>
                """,
                unsafe_allow_html=True,
            )
        for trip in trips:
            with st.container():
                st.markdown('<div class="tp-card">', unsafe_allow_html=True)
                cols = st.columns([4, 2])
                with cols[0]:
                    st.markdown(f"**{trip['name']}**")
                    sub = trip.get("destination") or ""
                    st.caption(f"{sub + ' · ' if sub else ''}{trip_date_range_label(trip)}")
                    role_class = "tp-pill-owner" if trip["role"] == "owner" else "tp-pill-joined"
                    role_label = "Owner" if trip["role"] == "owner" else "Member"
                    st.markdown(
                        f'<span class="tp-pill {role_class}">{role_label}</span>',
                        unsafe_allow_html=True,
                    )
                with cols[1]:
                    if st.button("Open →", key=f"open_{trip['id']}", use_container_width=True):
                        st.session_state["trip_id"] = trip["id"]
                        _sync_trip_url()
                        st.rerun()
                st.markdown("</div>", unsafe_allow_html=True)

    with tabs[1]:
        st.caption("Got an invite code from your trip organizer? Enter it below.")
        with st.form(form_key("join_form")):
            code = st.text_input("Invite code", placeholder="e.g. F2HN6K").upper()
            join_submit = st.form_submit_button("Join trip", type="primary", use_container_width=True)
        if join_submit:
            ok, msg, trip_id = db.join_trip(code, st.session_state["phone"], st.session_state["name"])
            if ok:
                clear_form("join_form")
                st.session_state["trip_id"] = trip_id
                _sync_trip_url()
                flash("success", msg)
                st.rerun()
            else:
                st.error(msg)

    with tabs[2]:
        st.caption("Create a new trip and invite your travel crew.")
        with st.form(form_key("create_form")):
            name_ = st.text_input("Trip name", placeholder="e.g. Lisbon Getaway")
            destination = st.text_input("Destination (optional)", placeholder="e.g. Lisbon, Portugal")
            dcols = st.columns(2)
            with dcols[0]:
                start_date = st.date_input("Start date", value=None, format="YYYY-MM-DD")
            with dcols[1]:
                end_date = st.date_input("End date", value=None, format="YYYY-MM-DD")
            create_submit = st.form_submit_button("Create trip", type="primary", use_container_width=True)
        if create_submit:
            if not name_.strip():
                st.error("Give your trip a name.")
            elif start_date and end_date and end_date < start_date:
                st.error("End date can't be before the start date.")
            else:
                trip_id, code = db.create_trip(
                    name_, destination,
                    start_date.isoformat() if start_date else None,
                    end_date.isoformat() if end_date else None,
                    st.session_state["phone"], st.session_state["name"],
                )
                clear_form("create_form")
                st.session_state["trip_id"] = trip_id
                _sync_trip_url()
                flash("success", f"Trip created! Invite code: {code}")
                st.rerun()


# ==========================================================================
# Trip workspace
# ==========================================================================

def render_event_form(trip_id, existing=None):
    """Shared add/edit form. `existing` is an event dict when editing."""
    is_edit = existing is not None
    cats = list(CATEGORY_META.keys())
    cat_labels = [f"{CATEGORY_META[c]['icon']} {CATEGORY_META[c]['label']}" for c in cats]

    default_cat_idx = cats.index(existing["category"]) if is_edit else 0
    default_title = existing["title"] if is_edit else ""
    default_location = existing.get("location") or "" if is_edit else ""
    default_notes = existing.get("notes") or "" if is_edit else ""
    default_all_day = bool(existing["all_day"]) if is_edit else False

    if is_edit:
        s_dt = datetime.datetime.fromisoformat(existing["start_dt"])
        default_start_date, default_start_time = s_dt.date(), s_dt.time()
        if existing.get("end_dt"):
            e_dt = datetime.datetime.fromisoformat(existing["end_dt"])
            default_end_date, default_end_time = e_dt.date(), e_dt.time()
        else:
            default_end_date, default_end_time = None, None
    else:
        default_start_date, default_start_time = datetime.date.today(), datetime.time(9, 0)
        default_end_date, default_end_time = None, None

    form_widget_key = f"event_form_{existing['id']}" if is_edit else form_key("event_form_new")
    with st.form(form_widget_key):
        title = st.text_input("What is it?", value=default_title, placeholder="e.g. Flight to Lisbon")
        cat_idx = st.selectbox("Category", range(len(cats)), format_func=lambda i: cat_labels[i], index=default_cat_idx)
        category = cats[cat_idx]

        all_day = st.checkbox("All-day / multi-day (no specific time)", value=default_all_day)

        if all_day:
            start_date = st.date_input("Start date", value=default_start_date)
            end_date = st.date_input("End date (optional)", value=default_end_date)
            start_time = end_time = None
        else:
            c1, c2 = st.columns(2)
            with c1:
                start_date = st.date_input("Date", value=default_start_date)
                start_time = st.time_input("Start time", value=default_start_time)
            with c2:
                include_end = st.checkbox("Add an end time", value=existing is not None and existing.get("end_dt") is not None)
                end_time = st.time_input("End time", value=default_end_time or datetime.time(10, 0)) if include_end else None
            end_date = start_date

        location = st.text_input("Location (optional)", value=default_location, placeholder="e.g. JFK Airport")
        notes = st.text_area("Notes (optional)", value=default_notes, placeholder="Confirmation #, notes for the group…")

        cols = st.columns(3) if is_edit else [None]
        if is_edit:
            with cols[0]:
                save = st.form_submit_button("💾 Save", type="primary", use_container_width=True)
            with cols[1]:
                cancel = st.form_submit_button("Cancel", use_container_width=True)
            with cols[2]:
                delete_clicked = st.form_submit_button("🗑️ Delete", use_container_width=True)
        else:
            save = st.form_submit_button("Add to itinerary", type="primary", use_container_width=True)
            cancel = False
            delete_clicked = False

    if cancel:
        st.session_state["edit_event_id"] = None
        st.session_state["confirm_delete_id"] = None
        st.rerun()

    if delete_clicked:
        # Don't delete on this click — flag it for the confirm step the
        # caller (render_itinerary_tab) renders right below the form.
        st.session_state["confirm_delete_id"] = existing["id"]
        st.rerun()

    if save:
        if not title.strip():
            st.error("Give this event a title.")
            return

        if all_day:
            start_iso = datetime.datetime.combine(start_date, datetime.time(0, 0)).isoformat(timespec="minutes")
            end_iso = None
            if end_date:
                if end_date < start_date:
                    st.error("End date can't be before the start date.")
                    return
                end_iso = datetime.datetime.combine(end_date, datetime.time(0, 0)).isoformat(timespec="minutes")
        else:
            start_iso = combine(start_date, start_time)
            end_iso = combine(end_date, end_time) if end_time else None
            if end_iso and end_iso <= start_iso:
                st.error("End time should be after the start time.")
                return

        actor = st.session_state["phone"]
        if is_edit:
            ok, msg = db.update_event(
                existing["id"], trip_id, actor, title, category, start_iso, end_iso,
                all_day, location, notes,
            )
            if ok:
                st.session_state["edit_event_id"] = None
                st.session_state["confirm_delete_id"] = None
                st.toast(f"Saved '{title}'.", icon="✅")
            else:
                st.error(msg)
        else:
            ok, msg, _ = db.add_event(
                trip_id, actor, title, category, start_iso, end_iso, all_day,
                location, notes, st.session_state["name"],
            )
            if ok:
                clear_form("event_form_new")
                # Not inside a fragment (unlike most other actions in this
                # app) — flash() shows as a prominent banner at the very
                # top of the page on the next render, which is the closest
                # this app can get to "direct the person's attention
                # somewhere useful" without a working way to jump them to
                # the Itinerary tab: Streamlit doesn't expose programmatic
                # control over which tab is active, and a <script>-injected
                # scroll/focus call wouldn't reliably run either — content
                # set via unsafe_allow_html is inserted through innerHTML,
                # and <script> tags inserted that way are well-established
                # to not execute in browsers. Rather than ship a "fix" that
                # likely silently does nothing, this sticks to what's
                # actually verifiable: a clear, hard-to-miss confirmation
                # plus a form that's visibly ready for the next entry.
                flash("success", f"✅ Added '{title}' to the itinerary — see it in the Itinerary tab.")
            else:
                st.error(msg)
        st.rerun()


@st.fragment(run_every=AUTO_REFRESH_SECONDS)
def render_itinerary_tab(trip_id):
    """
    Wrapped in a fragment so it:
      (a) auto-reruns every AUTO_REFRESH_SECONDS to pick up events/votes
          added by other people, without reloading the whole page or
          resetting scroll position, and
      (b) makes votes/edits/deletes feel instant, since a click inside a
          fragment only reruns the fragment, not the entire app.
    """
    events = db.get_events(trip_id)
    votes = db.get_vote_summary(trip_id, st.session_state["phone"])
    my_phone = db.normalize_phone(st.session_state["phone"])
    is_owner = db.get_member(trip_id, st.session_state["phone"])["role"] == "owner"

    if st.session_state["edit_event_id"]:
        existing = db.get_event(st.session_state["edit_event_id"], trip_id)
        if existing:
            st.markdown("##### ✏️ Edit event")
            render_event_form(trip_id, existing=existing)

            if st.session_state["confirm_delete_id"] == existing["id"]:
                st.warning(f"Delete **{existing['title']}**? This can't be undone.")
                cc1, cc2 = st.columns(2)
                with cc1:
                    if st.button("Yes, delete", key="confirm_del_edit", type="primary", use_container_width=True):
                        ok, msg = db.delete_event(existing["id"], trip_id, st.session_state["phone"])
                        st.session_state["edit_event_id"] = None
                        st.session_state["confirm_delete_id"] = None
                        st.toast(msg, icon="✅" if ok else "⚠️")
                        st.rerun()
                with cc2:
                    if st.button("Cancel", key="cancel_del_edit", use_container_width=True):
                        st.session_state["confirm_delete_id"] = None
                        st.rerun()

            st.divider()
        else:
            st.session_state["edit_event_id"] = None
            st.session_state["confirm_delete_id"] = None

    top_row = st.columns([3, 1])
    with top_row[0]:
        st.caption(f"🔄 Updates automatically every {AUTO_REFRESH_SECONDS}s")
    with top_row[1]:
        st.button("↻", key="manual_refresh", help="Refresh now", use_container_width=True)
        # No handler needed: any click inside this fragment reruns it immediately.

    if not events:
        st.markdown(
            """
            <div class="tp-empty">
                <span class="tp-empty-emoji">📭</span>
                Nothing on the itinerary yet. Add your first event in the
                <b>Add Event</b> tab.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    grouped = {}
    for e in events:
        d = parse_date_part(e["start_dt"])
        grouped.setdefault(d, []).append(e)

    for d in sorted(grouped.keys()):
        st.markdown(
            f'<div class="tp-day-heading">{fmt_date_heading(d)}<span class="tp-day-line"></span></div>',
            unsafe_allow_html=True,
        )
        for e in grouped[d]:
            if e["all_day"]:
                when = "All day"
                if e.get("end_dt"):
                    end_d = parse_date_part(e["end_dt"])
                    if end_d != d:
                        when = f"All day → {end_d.strftime('%b')} {end_d.day}"
            else:
                when = fmt_time(e["start_dt"])
                if e.get("end_dt"):
                    when += f" – {fmt_time(e['end_dt'])}"
            if e.get("location"):
                when += f" · 📍 {e['location']}"

            v = votes.get(e["id"], {"up": 0, "down": 0, "my_vote": 0})
            photos = db.get_photos(e["id"])
            comments = db.get_comments(e["id"])
            links = db.get_links(e["id"])

            with st.container(border=True):
                header_html = (
                    '<div style="display:flex;align-items:center;gap:8px;margin-bottom:8px;">'
                    + avatar_html(e.get("created_by_name") or "?")
                    + '<div style="flex:1;min-width:0;">'
                    + f'<div style="font-weight:600;font-size:0.85rem;color:#14142B;">{esc(e.get("created_by_name") or "Someone")}</div>'
                    + f'<div style="font-size:0.72rem;color:#8A8A9A;">{esc(relative_time(e["created_at"]))}</div>'
                    + '</div>'
                    + category_badge_html(e["category"])
                    + '</div>'
                )
                st.markdown(header_html, unsafe_allow_html=True)

                if st.button(e["title"], key=f"card_{e['id']}", use_container_width=True):
                    st.session_state["edit_event_id"] = e["id"]
                    st.session_state["confirm_delete_id"] = None
                    st.rerun()
                st.caption(when)
                if e.get("notes"):
                    notes_preview = e["notes"] if len(e["notes"]) <= 140 else e["notes"][:140] + "…"
                    st.caption(f"📝 {notes_preview}")

                if photos:
                    st.image(base64.b64decode(photos[0]["data_b64"]), width=200)
                    if len(photos) > 1:
                        st.caption(f"+{len(photos) - 1} more photo(s) — tap 📷 below")

                if links:
                    st.markdown(link_preview_card_html(links[0]), unsafe_allow_html=True)
                    if len(links) > 1:
                        st.caption(f"+{len(links) - 1} more link(s) — tap 🔗 below")

                if comments:
                    last = comments[-1]
                    preview = last["text"] if len(last["text"]) <= 60 else last["text"][:60] + "…"
                    st.caption(f"💬 {len(comments)} · {last['name']}: “{preview}”")

                st.divider()

                vote_cols = st.columns(2)
                with vote_cols[0]:
                    up_type = "primary" if v["my_vote"] == 1 else "secondary"
                    if st.button(f"👍 {v['up']}", key=f"up_{e['id']}", type=up_type, use_container_width=True):
                        next_val = 0 if v["my_vote"] == 1 else 1
                        ok, msg = db.set_vote(e["id"], trip_id, st.session_state["phone"], next_val)
                        if not ok:
                            st.toast(msg, icon="⚠️")
                        st.rerun()
                with vote_cols[1]:
                    down_type = "primary" if v["my_vote"] == -1 else "secondary"
                    if st.button(f"👎 {v['down']}", key=f"down_{e['id']}", type=down_type, use_container_width=True):
                        next_val = 0 if v["my_vote"] == -1 else -1
                        ok, msg = db.set_vote(e["id"], trip_id, st.session_state["phone"], next_val)
                        if not ok:
                            st.toast(msg, icon="⚠️")
                        st.rerun()

                meta_cols = st.columns(4)
                with meta_cols[0]:
                    comment_label = f"💬 {len(comments)}" if comments else "💬"
                    with st.popover(comment_label, use_container_width=True, help="Comments"):
                        render_comments_popover(e["id"], trip_id, comments, my_phone, is_owner)
                with meta_cols[1]:
                    photo_label = f"📷 {len(photos)}" if photos else "📷"
                    with st.popover(photo_label, use_container_width=True, help="Photos"):
                        render_photos_popover(e["id"], trip_id, photos, my_phone, is_owner)
                with meta_cols[2]:
                    link_label = f"🔗 {len(links)}" if links else "🔗"
                    with st.popover(link_label, use_container_width=True, help="Links"):
                        render_links_popover(e["id"], trip_id, links, my_phone, is_owner)
                with meta_cols[3]:
                    with st.popover("👥", use_container_width=True, help="Who voted"):
                        voters = db.get_event_voters(e["id"])
                        ups = [x["name"] for x in voters if x["value"] == 1]
                        downs = [x["name"] for x in voters if x["value"] == -1]
                        if not ups and not downs:
                            st.caption("No votes yet.")
                        if ups:
                            st.markdown("**👍 Up**")
                            for n in ups:
                                st.write(n)
                        if downs:
                            st.markdown("**👎 Down**")
                            for n in downs:
                                st.write(n)


def render_photos_popover(event_id, trip_id, photos, my_phone, is_owner):
    if not photos:
        st.caption("No photos yet.")
    else:
        pcols = st.columns(3)
        for i, p in enumerate(photos):
            with pcols[i % 3]:
                st.image(base64.b64decode(p["data_b64"]), use_container_width=True)
                can_delete = p["phone"] == my_phone or is_owner
                if can_delete and st.button("🗑️", key=f"delphoto_{p['id']}", use_container_width=True):
                    ok, msg = db.delete_photo(p["id"], event_id, trip_id, st.session_state["phone"])
                    st.toast(msg, icon="✅" if ok else "⚠️")
                    st.rerun()

    st.divider()
    if len(photos) >= db.MAX_PHOTOS_PER_EVENT:
        st.caption(f"Max {db.MAX_PHOTOS_PER_EVENT} photos reached for this event.")
        return

    # The generation counter is how we "clear" the uploader after a
    # successful add — st.file_uploader doesn't empty itself on rerun,
    # so without this the same photo would sit there ready to be
    # re-submitted (or worse, silently re-added) on the next click.
    gen_key = f"photo_gen_{event_id}"
    gen = st.session_state.get(gen_key, 0)
    accepted_types = ["jpg", "jpeg", "png", "webp"] + (["heic", "heif"] if image_utils.HEIC_SUPPORTED else [])
    uploaded = st.file_uploader(
        "Add a photo — any size or resolution, we'll shrink it automatically",
        type=accepted_types,
        key=f"upload_{event_id}_{gen}",
    )
    if uploaded is not None:
        if st.button("Add this photo", key=f"addphoto_{event_id}", type="primary", use_container_width=True):
            with st.spinner("Compressing photo…"):
                try:
                    b64, mime = image_utils.compress_image_to_b64(uploaded.getvalue())
                except image_utils.UnsupportedImageError as exc:
                    st.error(str(exc))
                    return
            ok, msg, _ = db.add_photo(event_id, trip_id, st.session_state["phone"], st.session_state["name"], b64, mime)
            st.toast(msg, icon="✅" if ok else "⚠️")
            if ok:
                st.session_state[gen_key] = gen + 1
                st.rerun()


def render_links_popover(event_id, trip_id, links, my_phone, is_owner):
    if not links:
        st.caption("No links yet.")
    else:
        for link in links:
            st.markdown(link_preview_card_html(link), unsafe_allow_html=True)
            can_delete = link["phone"] == my_phone or is_owner
            if can_delete and st.button("🗑️ Remove", key=f"dellink_{link['id']}", use_container_width=True):
                ok, msg = db.delete_link(link["id"], event_id, trip_id, st.session_state["phone"])
                st.toast(msg, icon="✅" if ok else "⚠️")
                st.rerun()

    st.divider()
    if len(links) >= db.MAX_LINKS_PER_EVENT:
        st.caption(f"Max {db.MAX_LINKS_PER_EVENT} links reached for this event.")
        return

    # Same "generation counter" trick as the photo uploader — clears the
    # text input after a successful add instead of leaving the old URL
    # sitting there looking like nothing happened.
    gen_key = f"link_gen_{event_id}"
    gen = st.session_state.get(gen_key, 0)
    new_url = st.text_input(
        "Add a link", key=f"newlink_{event_id}_{gen}", placeholder="Paste a link — e.g. tripadvisor.com/…",
    )
    if st.button("Add this link", key=f"addlink_{event_id}", type="primary", use_container_width=True):
        with st.spinner("Fetching preview…"):
            try:
                preview = link_preview.fetch_preview(new_url)
            except link_preview.LinkPreviewError as exc:
                st.error(str(exc))
                return
            image_b64, image_mime = None, None
            if preview["image_bytes"]:
                try:
                    image_b64, image_mime = image_utils.compress_image_to_b64(preview["image_bytes"])
                except image_utils.UnsupportedImageError:
                    pass  # preview page's og:image wasn't a real/readable image — link still saves fine without one
        ok, msg, _ = db.add_link(
            event_id, trip_id, st.session_state["phone"], st.session_state["name"],
            preview["url"], preview["title"], preview["description"], preview["domain"],
            image_b64, image_mime,
        )
        st.toast(msg, icon="✅" if ok else "⚠️")
        if ok:
            st.session_state[gen_key] = gen + 1
            st.rerun()


def render_comments_popover(event_id, trip_id, comments, my_phone, is_owner):
    if not comments:
        st.caption("No comments yet — be the first!")
    for c in comments:
        is_mine = c["phone"] == my_phone
        editing_key = f"editing_comment_{c['id']}"

        header_html = (
            '<div style="display:flex;align-items:center;gap:6px;margin-bottom:2px;">'
            + avatar_html(c["name"], size=24)
            + f'<span style="font-weight:600;font-size:0.85rem;">{esc(c["name"])}</span>'
            + f'<span style="font-size:0.72rem;color:#8A8A9A;">· {esc(relative_time(c["created_at"]))}</span>'
            + '</div>'
        )
        st.markdown(header_html, unsafe_allow_html=True)

        if st.session_state.get(editing_key):
            new_text = st.text_area(
                "Edit comment", value=c["text"], key=f"edittext_{c['id']}", label_visibility="collapsed"
            )
            ec1, ec2 = st.columns(2)
            with ec1:
                if st.button("Save", key=f"savecomment_{c['id']}", type="primary", use_container_width=True):
                    ok, msg = db.update_comment(c["id"], event_id, trip_id, st.session_state["phone"], new_text)
                    if ok:
                        st.session_state[editing_key] = False
                    st.toast(msg, icon="✅" if ok else "⚠️")
                    st.rerun()
            with ec2:
                if st.button("Cancel", key=f"cancelcomment_{c['id']}", use_container_width=True):
                    st.session_state[editing_key] = False
                    st.rerun()
        else:
            st.write(c["text"])
            if is_mine or is_owner:
                cc1, cc2 = st.columns(2)
                with cc1:
                    if is_mine and st.button("Edit", key=f"editbtn_{c['id']}", use_container_width=True):
                        st.session_state[editing_key] = True
                        st.rerun()
                with cc2:
                    if st.button("Delete", key=f"delcomment_{c['id']}", use_container_width=True):
                        ok, msg = db.delete_comment(c["id"], event_id, trip_id, st.session_state["phone"])
                        st.toast(msg, icon="✅" if ok else "⚠️")
                        st.rerun()
        st.divider()

    gen_key = f"comment_gen_{event_id}"
    gen = st.session_state.get(gen_key, 0)
    new_comment = st.text_area(
        "Add a comment", key=f"newcomment_{event_id}_{gen}",
        label_visibility="collapsed", placeholder="Write a comment…",
    )
    if st.button("Post comment", key=f"postcomment_{event_id}", type="primary", use_container_width=True):
        ok, msg, _ = db.add_comment(event_id, trip_id, st.session_state["phone"], st.session_state["name"], new_comment)
        st.toast(msg, icon="✅" if ok else "⚠️")
        if ok:
            st.session_state[gen_key] = gen + 1
            st.rerun()


def render_add_tab(trip_id):
    st.markdown("##### Add something to the itinerary")
    render_event_form(trip_id)


@st.fragment(run_every=AUTO_REFRESH_SECONDS)
def render_members_tab(trip_id):
    # Fetched fresh on every call (not passed in from the outer script) —
    # required for a fragment, since its auto-refresh reruns only this
    # function, not the outer script that would otherwise re-fetch these.
    trip = db.get_trip(trip_id)
    if not trip:
        return
    is_owner = db.get_member(trip_id, st.session_state["phone"])["role"] == "owner"
    members = db.get_members(trip_id)

    st.markdown("##### Invite code")
    st.code(trip["invite_code"], language=None)
    st.caption("Share this code with people already on your invite list — they'll enter it plus their phone number to join.")

    st.markdown("##### Who's on this trip")
    for m in members:
        cols = st.columns([3, 1.4, 1])
        with cols[0]:
            st.markdown(f"**{m['name']}**")
            st.caption(m["phone"])
        with cols[1]:
            if m["role"] == "owner":
                st.markdown('<span class="tp-pill tp-pill-owner">Owner</span>', unsafe_allow_html=True)
            elif m["status"] == "joined":
                st.markdown('<span class="tp-pill tp-pill-joined">Joined</span>', unsafe_allow_html=True)
            else:
                st.markdown('<span class="tp-pill tp-pill-invited">Invited</span>', unsafe_allow_html=True)
        with cols[2]:
            if is_owner and m["role"] != "owner":
                if st.button("Remove", key=f"rm_{m['id']}", use_container_width=True):
                    db.remove_member(trip_id, m["phone"])
                    st.toast(f"Removed {m['name']}.", icon="✅")
                    st.rerun()

    if is_owner:
        st.divider()
        st.markdown("##### Invite someone")
        st.caption("Add their phone number now — they'll be able to join with the invite code once you've added them.")
        with st.form(form_key("invite_form")):
            new_phone = st.text_input("Their phone number")
            new_name = st.text_input("Their name")
            invite_submit = st.form_submit_button("Add to invite list", type="primary", use_container_width=True)
        if invite_submit:
            if not db.is_valid_phone(new_phone):
                st.error("Enter a valid phone number.")
            elif not new_name.strip():
                st.error("Enter a name.")
            else:
                ok, msg = db.invite_member(trip_id, new_phone, new_name)
                if ok:
                    clear_form("invite_form")
                    st.toast(f"Invited {new_name.strip()}! They'll see the trip once they join.", icon="✅")
                else:
                    st.error(msg)
                st.rerun()

        st.divider()
        with st.expander("⚙️ Trip settings"):
            with st.form("trip_settings_form"):
                t_name = st.text_input("Trip name", value=trip["name"])
                t_dest = st.text_input("Destination", value=trip.get("destination") or "")
                c1, c2 = st.columns(2)
                with c1:
                    t_start = st.date_input(
                        "Start date",
                        value=datetime.date.fromisoformat(trip["start_date"]) if trip.get("start_date") else None,
                    )
                with c2:
                    t_end = st.date_input(
                        "End date",
                        value=datetime.date.fromisoformat(trip["end_date"]) if trip.get("end_date") else None,
                    )
                save_settings = st.form_submit_button("Save", type="primary", use_container_width=True)
            if save_settings:
                if not t_name.strip():
                    st.error("Trip name can't be empty.")
                elif t_start and t_end and t_end < t_start:
                    st.error("End date can't be before the start date.")
                else:
                    db.update_trip(
                        trip_id, t_name, t_dest,
                        t_start.isoformat() if t_start else None,
                        t_end.isoformat() if t_end else None,
                    )
                    st.toast("Trip details updated.", icon="✅")
                    st.rerun()


def render_sync_tab(trip_id, trip):
    events = db.get_events(trip_id)
    st.markdown("##### Sync to your calendar")
    st.caption(
        "Export the full itinerary as a calendar file you can import into "
        "Apple Calendar, Google Calendar, or Outlook. Re-download anytime "
        "to pick up new changes."
    )

    if events:
        full_ics = ics_utils.build_ics(events, calendar_name=trip["name"])
        st.download_button(
            "⬇️ Download full itinerary (.ics)",
            data=full_ics,
            file_name=f"{trip['name'].strip().replace(' ', '_') or 'trip'}_itinerary.ics",
            mime="text/calendar",
            type="primary",
            use_container_width=True,
        )

        st.divider()
        st.markdown("##### Or sync one event at a time")
        for e in events:
            meta = CATEGORY_META.get(e["category"], CATEGORY_META["other"])
            with st.container():
                st.markdown(f"**{meta['icon']} {e['title']}**")
                single_ics = ics_utils.build_ics([e], calendar_name=e["title"])
                c1, c2 = st.columns(2)
                with c1:
                    st.download_button(
                        ".ics file", data=single_ics,
                        file_name=f"{e['title'].strip().replace(' ', '_') or 'event'}.ics",
                        mime="text/calendar", key=f"ics_{e['id']}", use_container_width=True,
                    )
                with c2:
                    st.link_button(
                        "Google Calendar", ics_utils.google_calendar_link(e),
                        use_container_width=True,
                    )
                st.write("")
    else:
        st.info("Add some events first, then export them here.")

    st.divider()
    render_cloud_backup_section()


def render_cloud_backup_section():
    st.markdown("##### Cloud data backup")
    if cloud_sync.enabled():
        last_ok = cloud_sync.last_backup_ok_flag()
        if last_ok is True:
            st.success("☁️ Connected — your changes are being backed up to GitHub.")
        elif last_ok is False:
            st.warning("☁️ Connected, but the last backup attempt failed. Your data is still safe locally.")
        else:
            st.info("☁️ Connected to GitHub backup.")
        if st.button("Back up now", use_container_width=True):
            ok = cloud_sync.push_db(db.DB_PATH, message="Manual backup", force=True)
            cloud_sync.last_backup_ok_flag(ok)
            flash("success" if ok else "error", "Backup saved to GitHub." if ok else "Backup failed — see logs.")
            st.rerun()
    else:
        st.caption(
            "Not configured. On Streamlit Community Cloud, local data is lost on "
            "redeploy unless you connect a GitHub-backed backup — see README.md "
            "for the two-minute setup (a repo + a token in your app's Secrets)."
        )


def render_trip_workspace():
    trip_id = st.session_state["trip_id"]
    trip = db.get_trip(trip_id)

    if not trip or not db.is_active_member(trip_id, st.session_state["phone"]):
        st.session_state["trip_id"] = None
        _sync_trip_url()
        flash("warning", "You no longer have access to that trip.")
        st.rerun()
        return

    back_col, _ = st.columns([2, 3])
    with back_col:
        if st.button("← My trips", key="back_to_trips", use_container_width=True):
            st.session_state["trip_id"] = None
            st.session_state["edit_event_id"] = None
            st.session_state["confirm_delete_id"] = None
            _sync_trip_url()
            st.rerun()

    dest = f" · {esc(trip['destination'])}" if trip.get("destination") else ""
    st.markdown(
        f"""
        <div class="tp-hero">
            <h1>🧭 {esc(trip['name'])}</h1>
            <p>{esc(trip_date_range_label(trip))}{dest}</p>
            <span class="tp-code">Invite code: {esc(trip['invite_code'])}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    show_flash()

    tabs = st.tabs(["📋 Itinerary", "➕ Add", "👥 Members", "📅 Sync"])
    with tabs[0]:
        render_itinerary_tab(trip_id)
    with tabs[1]:
        render_add_tab(trip_id)
    with tabs[2]:
        render_members_tab(trip_id)
    with tabs[3]:
        render_sync_tab(trip_id, trip)


# ==========================================================================
# Router
# ==========================================================================

if not st.session_state["phone"]:
    render_identify()
elif not st.session_state["trip_id"]:
    render_trip_picker()
else:
    render_trip_workspace()
