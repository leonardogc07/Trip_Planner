"""styles.py — mobile-first, fluid CSS injected once at app start.

v3 notes — the "make it feel like Facebook/X" redesign: event cards
moved from a plain button to `st.container(border=True)` (an official,
documented Streamlit layout primitive) wrapping a proper post structure
— avatar, name, relative timestamp, category badge, then a ghost-style
action bar for votes/photos/comments. This replaces the old approach of
an invisible marker span + a CSS *sibling* selector to color-code a
bare button. That old technique worked, but it leaned on the exact
shape of st.markdown's generated HTML, which isn't part of Streamlit's
public API. The rule below instead keys off `stVerticalBlockBorderWrapper`
— the testid Streamlit itself uses for the `border=True` feature — so
it's tied to a documented feature rather than incidental DOM structure,
and should be materially more future-proof.

v2 notes (still true): the layout is fluid, not fixed-width, because a
real Streamlit quirk breaks narrow phones otherwise — see the "core
mobile-overflow fix" block below for why.
"""

CATEGORY_META = {
    "flight":    {"icon": "✈️", "color": "#4A90D9", "label": "Flight"},
    "hotel":     {"icon": "🏨", "color": "#9B59B6", "label": "Stay"},
    "food":      {"icon": "🍽️", "color": "#FF9F43", "label": "Food"},
    "activity":  {"icon": "🎟️", "color": "#26C6DA", "label": "Activity"},
    "transport": {"icon": "🚗", "color": "#66BB6A", "label": "Transport"},
    "other":     {"icon": "📌", "color": "#95A5A6", "label": "Other"},
}

# Used for the little colored initial-avatars next to names (events,
# comments) — a stable, deterministic pick per name (see app.py's
# avatar_html), not tied to category at all.
AVATAR_PALETTE = [
    "#FF6B6B", "#4ECDC4", "#FFA94D", "#748FFC",
    "#63E6BE", "#F783AC", "#94D82D", "#9775FA",
]

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Poppins:wght@600;700&family=Inter:wght@400;500;600&display=swap');

*, *::before, *::after { box-sizing: border-box; }
html, body { overflow-x: hidden; }
html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
h1, h2, h3 { font-family: 'Poppins', sans-serif; }

/* Fluid mobile-first column: fills narrow phones, caps out on desktop */
.block-container {
    max-width: 520px;
    width: 100%;
    padding-top: clamp(0.6rem, 3vw, 1.2rem);
    padding-bottom: 4rem;
    padding-left: clamp(0.6rem, 3vw, 1.2rem);
    padding-right: clamp(0.6rem, 3vw, 1.2rem);
    margin: 0 auto;
}

/* --- The core mobile-overflow fix ---
   Streamlit's columns/rows are flexbox; flex items default to
   min-width:auto and refuse to shrink, which is what breaks layouts
   on narrow phones. Letting them shrink (and wrap when truly out of
   room) is what makes the UI actually fluid instead of just "sized
   for one breakpoint". */
div[data-testid="stHorizontalBlock"] {
    flex-wrap: wrap;
    gap: 0.4rem;
}
div[data-testid="column"] {
    min-width: 0 !important;
}
div[data-testid="stVerticalBlock"] { width: 100%; min-width: 0; }

/* Inputs/selects/date-pickers should never force horizontal scroll */
div[data-baseweb="input"], div[data-baseweb="select"],
div[data-baseweb="textarea"], div[data-baseweb="datepicker"] {
    min-width: 0 !important;
    width: 100% !important;
}

/* Hide default Streamlit chrome for a cleaner app feel */
#MainMenu { visibility: hidden; }
footer { visibility: hidden; }
header[data-testid="stHeader"] { background: transparent; }

/* Hero header — fluid padding/type instead of fixed px */
.tp-hero {
    background: linear-gradient(135deg, #FF6B6B 0%, #FF9F6B 45%, #4ECDC4 100%);
    border-radius: 20px;
    padding: clamp(16px, 5vw, 22px) clamp(14px, 4vw, 20px);
    color: white;
    margin-bottom: 1.1rem;
    box-shadow: 0 8px 24px rgba(255,107,107,0.25);
    overflow-wrap: break-word;
}
.tp-hero h1 {
    margin: 0 0 4px 0;
    font-size: clamp(1.15rem, 5.5vw, 1.5rem);
    color: white;
    line-height: 1.25;
}
.tp-hero p { margin: 0; opacity: 0.95; font-size: clamp(0.8rem, 3.2vw, 0.92rem); }
.tp-hero .tp-code {
    display: inline-block; margin-top: 10px; background: rgba(255,255,255,0.22);
    padding: 4px 10px; border-radius: 8px; font-weight: 600; letter-spacing: 1px;
    font-size: 0.85rem; word-break: break-all;
}

/* Photos on event cards/popovers — rounded to match the rest of the UI */
div[data-testid="stImage"] img {
    border-radius: 10px;
}

/* Generic card (used for the trip picker's "My Trips" list) */
.tp-card {
    background: #FFFFFF;
    border-radius: 16px;
    padding: 14px 16px;
    margin-bottom: 10px;
    box-shadow: 0 2px 10px rgba(20,20,43,0.06);
    border: 1px solid rgba(20,20,43,0.05);
    overflow-wrap: break-word;
}

/* --- Event "post cards" ---
   st.container(border=True) — an official Streamlit feature, not a
   hack — gives each event a real card boundary. This just refines its
   default styling (Streamlit's own border is a plain thin gray line)
   to match the rest of the app: rounded, soft shadow, a touch more
   breathing room. */
div[data-testid="stVerticalBlockBorderWrapper"] {
    border-radius: 16px !important;
    border-color: rgba(20,20,43,0.06) !important;
    box-shadow: 0 2px 10px rgba(20,20,43,0.05);
    margin-bottom: 12px;
}

/* The event title acts as the edit button — it's the one stButton
   that's a *direct* child of a bordered card's vertical block (every
   other button in a card — votes, photo/comment popovers — is nested
   one level deeper inside st.columns). That direct-child distinction
   is what lets this rule only ever touch the title, safely, using an
   official testid rather than incidental markup structure. */
div[data-testid="stVerticalBlockBorderWrapper"] > div[data-testid="stVerticalBlock"]
    > div[data-testid="stButton"] button {
    text-align: left;
    justify-content: flex-start;
    font-size: 1.02rem;
    font-weight: 700;
    padding-left: 0;
    padding-right: 0;
}

/* --- Ghost/text-button action bar ---
   Secondary buttons (votes when not yours, the photo/comment/voters
   popover triggers, Cancel, Remove, etc.) get a light, borderless,
   "app action bar" look instead of a heavy bordered pill — closer to
   how Facebook/X render Like/Comment/Share. Primary buttons (an
   active vote, Save, Add, Post) keep the filled gradient treatment
   below, so the one you *did* is still the visually loud one. */
div.stButton > button[kind="secondary"] {
    background: transparent;
    border: 1px solid transparent;
    color: #5A5A6E;
    box-shadow: none;
}
div.stButton > button[kind="secondary"]:hover {
    background: rgba(20,20,43,0.06);
    color: #14142B;
}
div.stButton > button[kind="secondary"]:active {
    background: rgba(20,20,43,0.12);
}

.tp-day-heading {
    font-family: 'Poppins', sans-serif;
    font-weight: 700;
    font-size: clamp(0.88rem, 3.6vw, 0.98rem);
    color: #14142B;
    margin: 18px 0 8px 2px;
    display: flex;
    align-items: center;
    gap: 8px;
}
.tp-day-heading .tp-day-line {
    flex: 1; height: 1px; background: rgba(20,20,43,0.10);
}

/* Pills / badges (member status, category tags on event cards) */
.tp-pill {
    display: inline-block;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 600;
    margin-right: 6px;
    white-space: nowrap;
}
.tp-pill-joined { background: #E3FBF3; color: #17A673; }
.tp-pill-invited { background: #FFF3E0; color: #C77700; }
.tp-pill-owner { background: #EFE6FF; color: #7B2FF7; }

/* Buttons — fluid padding/font so several across a row still fit narrow
   phones, with a minimum tap-target height (44px, Apple's Human
   Interface Guidelines minimum) regardless of how small the label text
   gets — a button that reads fine but is genuinely hard to hit with a
   thumb is a real usability bug, not just a cosmetic one. */
div.stButton > button, div.stDownloadButton > button, div.stLinkButton > a {
    border-radius: 12px;
    font-weight: 600;
    padding: 0.45rem clamp(0.35rem, 2.2vw, 1rem);
    font-size: clamp(0.76rem, 3.2vw, 0.95rem);
    white-space: normal;
    line-height: 1.2;
    min-height: 44px;
}
div.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #FF6B6B, #FF9F6B);
    border: none;
    box-shadow: 0 2px 8px rgba(255,107,107,0.25);
}

/* Tabs — scroll horizontally instead of squeezing/overflowing the page */
div[data-baseweb="tab-list"] {
    overflow-x: auto;
    flex-wrap: nowrap !important;
    scrollbar-width: none;
}
div[data-baseweb="tab-list"]::-webkit-scrollbar { display: none; }
button[data-baseweb="tab"] {
    font-weight: 600;
    font-size: clamp(0.78rem, 3.2vw, 0.95rem);
    padding: 0.4rem 0.6rem;
    white-space: nowrap;
}

/* Tighter, lighter dividers inside event cards (the default st.divider()
   is a bit heavy/spacious for separating "post content" from its
   action bar, or one comment from the next). */
div[data-testid="stVerticalBlockBorderWrapper"] hr {
    margin: 8px 0;
    opacity: 0.5;
}

/* Empty state */
.tp-empty {
    text-align: center;
    padding: 30px 16px;
    color: #8A8A9A;
}
.tp-empty .tp-empty-emoji { font-size: 2.2rem; display: block; margin-bottom: 8px; }

/* Extra headroom reduction on very narrow phones (iPhone SE and similar) */
@media (max-width: 380px) {
    .block-container { padding-left: 0.5rem; padding-right: 0.5rem; }
}
</style>
"""


def inject(st):
    st.markdown(CSS, unsafe_allow_html=True)
