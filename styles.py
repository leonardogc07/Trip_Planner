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

/* Photos on event cards/popovers — rounded to match the rest of the UI */
div[data-testid="stImage"] img {
    border-radius: 10px;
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

/* --- Clickable event "cards" ---
   These are just st.button now (not a raw HTML card) so tapping one
   reliably opens edit mode on every browser/device — no fragile
   click-overlay hacks. The invisible .tp-card-marker span rendered
   right before each button, in the same st.container(), is how we
   still get a colored left accent bar per category and left-aligned
   text — without needing raw HTML inside the button label itself
   (which Streamlit doesn't support).

   Deliberately a *sibling* selector (stMarkdown-with-marker + the
   very next stButton), not an ancestor :has() match — an ancestor
   match would also match every vertical block further up the tree
   (the whole tab panel, etc.), which could style buttons far outside
   this one event's card. The sibling form only ever touches exactly
   the one button immediately following this one marker. */
.tp-card-marker { display: none; }

div[data-testid="stMarkdown"]:has(.tp-card-marker) + div[data-testid="stButton"] button {
    text-align: left;
    justify-content: flex-start;
    box-shadow: 0 2px 8px rgba(20,20,43,0.06);
    border-left: 5px solid #95A5A6; /* fallback; overridden per category below */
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
}
</style>
"""

# Per-category left-border color on the clickable event card-button —
# generated from CATEGORY_META so the two stay in sync automatically.
_CATEGORY_BORDER_CSS = "<style>\n" + "\n".join(
    f'div[data-testid="stMarkdown"]:has(.tp-card-marker[data-cat="{cat}"]) '
    f'+ div[data-testid="stButton"] button {{ border-left: 5px solid {meta["color"]}; }}'
    for cat, meta in CATEGORY_META.items()
) + "\n</style>\n"

CSS = CSS + _CATEGORY_BORDER_CSS


def inject(st):
    st.markdown(CSS, unsafe_allow_html=True)
