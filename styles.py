"""styles.py — mobile-first, fluid CSS injected once at app start.

v2 notes: the original version fit fine on desktop but overflowed
horizontally on real narrow phones (iPhone SE/XR, ~375-414 logical px).
The root cause is a well-known Streamlit quirk: its column layout is
CSS flexbox, and flex children default to `min-width: auto`, which
means they refuse to shrink below their content's natural width — so
a row of a few buttons/inputs can force the whole page wider than the
viewport instead of wrapping or compressing. The fixes below force
those flex children (and the widgets inside them) to actually respect
the viewport, and use `clamp()` for fluid type/spacing instead of
fixed px so the UI scales continuously with screen width rather than
just "fitting" one target device.
"""

CATEGORY_META = {
    "flight":    {"icon": "✈️", "color": "#4A90D9", "label": "Flight"},
    "hotel":     {"icon": "🏨", "color": "#9B59B6", "label": "Stay"},
    "food":      {"icon": "🍽️", "color": "#FF9F43", "label": "Food"},
    "activity":  {"icon": "🎟️", "color": "#26C6DA", "label": "Activity"},
    "transport": {"icon": "🚗", "color": "#66BB6A", "label": "Transport"},
    "other":     {"icon": "📌", "color": "#95A5A6", "label": "Other"},
}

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

/* Generic card */
.tp-card {
    background: #FFFFFF;
    border-radius: 16px;
    padding: 14px 16px;
    margin-bottom: 10px;
    box-shadow: 0 2px 10px rgba(20,20,43,0.06);
    border: 1px solid rgba(20,20,43,0.05);
    overflow-wrap: break-word;
}

/* Event card with a colored left accent bar per category */
.tp-event {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    background: #FFFFFF;
    border-radius: 14px;
    padding: 12px 14px;
    margin-bottom: 6px;
    box-shadow: 0 2px 8px rgba(20,20,43,0.06);
    border-left: 5px solid var(--tp-cat-color, #95A5A6);
    overflow-wrap: break-word;
}
.tp-event .tp-emoji { font-size: 1.3rem; line-height: 1.3; flex-shrink: 0; }
.tp-event .tp-body { flex: 1; min-width: 0; }
.tp-event .tp-title { font-weight: 600; font-size: 0.96rem; color: #14142B; }
.tp-event .tp-meta { font-size: 0.8rem; color: #6B6B80; margin-top: 2px; }
.tp-event .tp-notes { font-size: 0.8rem; color: #4A4A5A; margin-top: 4px; }

/* Vote row directly under an event card */
.tp-vote-row {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 2px 0 10px 2px;
    font-size: 0.78rem;
    color: #6B6B80;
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

/* Pills / badges */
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

/* Buttons — fluid padding/font so 3-4 across a row still fit narrow phones */
div.stButton > button, div.stDownloadButton > button, div.stLinkButton > a {
    border-radius: 12px;
    font-weight: 600;
    padding: 0.45rem clamp(0.4rem, 2.5vw, 1rem);
    font-size: clamp(0.78rem, 3.4vw, 0.95rem);
    white-space: normal;
    line-height: 1.2;
}
div.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #FF6B6B, #FF9F6B);
    border: none;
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
    .tp-event { padding: 10px 11px; gap: 8px; }
}
</style>
"""


def inject(st):
    st.markdown(CSS, unsafe_allow_html=True)
