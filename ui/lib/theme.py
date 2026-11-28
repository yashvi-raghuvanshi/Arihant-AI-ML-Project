"""Arihant Plus look and feel, taken from the website screenshots:
white page with a soft lavender glow top-left and a lime tint, heavy black Inter-style headings,
vivid purple accent, black rounded buttons, white cards with light borders, a lime band for the footer,
green 'PLUS' in the wordmark. The wordmark is typed text, not the company logo file."""
import streamlit as st

from ui.lib.fmt import tidy

BLACK = "#0B0B0B"
GREY = "#4B4B4B"
PURPLE = "#9327C9"       # "Rs 9 per order" text purple
VIOLET = "#6C3BD0"       # phone-frame violet
LAVENDER = "#F7F1FD"
LAVENDER_LINE = "#E6DCF2"
LIME = "#E3F09A"         # bottom ticker band
LIME_DEEP = "#B7D043"
GREEN = "#3E9B4F"        # "PLUS" in the logo
RED = "#D64545"          # losses in the app screenshot
AMBER = "#E0A526"

FONT = "Inter, 'Plus Jakarta Sans', 'Helvetica Neue', Arial, sans-serif"
SEVERITY_COLOR = {"High": RED, "Medium": AMBER, "Low": VIOLET, "Info": GREY}
BAND_COLOR = {"Healthy": GREEN, "Needs attention": AMBER, "High risk": RED}

_CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
html, body, [class*="css"], .stApp, h1, h2, h3, h4, p, li, label, a, button, input, textarea,
[data-testid="stMarkdownContainer"], [data-testid="stFileUploader"] *:not([data-testid="stIconMaterial"]) {{ font-family: {FONT} !important; }}
html, body, .stApp {{ color-scheme: light; }}
.stApp {{
  background:
    radial-gradient(520px 380px at 5% 6%, rgba(172,106,226,.34), transparent 70%),
    radial-gradient(760px 460px at 28% 26%, rgba(222,240,142,.38), transparent 72%),
    radial-gradient(640px 520px at 96% 40%, rgba(214,190,240,.30), transparent 70%),
    #FFFFFF;
}}
h1, h2, h3, h4 {{ font-weight: 800 !important; letter-spacing: -0.02em; color: {BLACK}; }}
h1 {{ font-size: 2.6rem !important; line-height: 1.08 !important; }}
p, li, label, .stMarkdown {{ color: {GREY}; }}
.block-container {{ padding-top: 3.2rem; padding-left: 2rem; padding-right: 2rem; max-width: 1480px; }}
header[data-testid="stHeader"] {{ background: transparent; }}

/* the sidebar is replaced by the top navigation */
section[data-testid="stSidebar"], [data-testid="stSidebarNav"], [data-testid="stSidebarCollapsedControl"],
[data-testid="collapsedControl"] {{ display: none !important; }}

/* plotly: toolbar overlaps titles; axis and legend labels must stay dark on the light page */
.modebar-container {{ display: none !important; }}
.js-plotly-plot .xtick text, .js-plotly-plot .ytick text, .js-plotly-plot .legendtext,
.js-plotly-plot .g-xtitle text, .js-plotly-plot .g-ytitle text {{ fill: {GREY} !important; }}
.js-plotly-plot .gtitle {{ fill: {BLACK} !important; }}

/* top navigation */
.st-key-topnav {{ border-bottom: 1px solid {LAVENDER_LINE}; padding-bottom: .55rem; margin-bottom: 1.1rem; }}
.st-key-topnav [data-testid="stHorizontalBlock"] {{ align-items: center; gap: .4rem; }}
.st-key-topnav [data-testid="stElementContainer"] {{ width: auto; }}
.st-key-topnav a[data-testid="stPageLink-NavLink"] {{ border-radius: 999px; padding: .4rem 1rem; justify-content: center; }}
.st-key-topnav a[data-testid="stPageLink-NavLink"]:hover {{ background: {LAVENDER}; }}
.st-key-topnav a[data-testid="stPageLink-NavLink"] p {{ color: {BLACK}; font-weight: 600; white-space: nowrap; }}
.st-key-topnav a[data-testid="stPageLink-NavLink"][aria-current="page"] {{ background: rgba(147,39,201,.14); }}
.st-key-topnav a[data-testid="stPageLink-NavLink"][aria-current="page"] p {{ color: {PURPLE}; font-weight: 700; }}

.ap-brand {{ display:flex; align-items:center; gap:.6rem; padding:0; white-space:nowrap; }}
.ap-mark {{ font-size:1.85rem; font-weight:800; letter-spacing:-0.03em; color:{BLACK}; }}
.ap-mark span {{ color:{GREEN}; font-weight:700; }}
.ap-tag {{ background:{LAVENDER}; border:1px solid {LAVENDER_LINE}; color:{PURPLE}; font-weight:700;
          font-size:.78rem; padding:.25rem .7rem; border-radius:999px; }}
.ap-accent {{ color:{PURPLE}; font-weight:800; }}
.ap-card {{ background:#fff; border:1px solid {LAVENDER_LINE}; border-radius:22px; padding:1.1rem 1.3rem;
           box-shadow:0 8px 28px rgba(120,60,180,.08); margin-bottom:1rem; }}
.ap-card h4 {{ margin:0 0 .4rem 0; }}
.st-key-upload_card {{ background:#fff; border:1px solid {LAVENDER_LINE}; border-radius:22px; padding:1.1rem 1.3rem;
  box-shadow:0 8px 28px rgba(120,60,180,.08); margin-bottom:1rem; }}

/* metric cards: equal height, figures never wrap or overflow */
.ap-metric {{ background:#fff; border:1px solid {LAVENDER_LINE}; border-radius:18px; padding:.9rem 1.1rem;
             box-shadow:0 6px 20px rgba(120,60,180,.06); box-sizing:border-box; width:100%; min-height:7.6rem;
             display:flex; flex-direction:column; gap:.1rem; container-type:inline-size; overflow:hidden; }}
.ap-metric .k {{ color:{GREY}; font-size:.82rem; font-weight:500; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.ap-metric .v {{ color:{BLACK}; font-size:clamp(1.1rem, 11cqw, 1.7rem); font-weight:800; letter-spacing:-0.02em;
                white-space:nowrap; line-height:1.25; }}
.ap-metric .s {{ color:{GREY}; font-size:.78rem; line-height:1.3; }}
.ap-pill {{ display:inline-block; border-radius:999px; padding:.15rem .7rem; font-size:.75rem; font-weight:700; color:#fff; white-space:nowrap; }}

/* flag cards */
.ap-flag {{ border-left:5px solid {GREY}; background:#fff; border:1px solid {LAVENDER_LINE}; border-left-width:5px;
           border-radius:14px; padding:.65rem 1rem; margin-bottom:.35rem; }}
.ap-flag .h {{ display:flex; align-items:center; gap:.6rem; color:{BLACK}; font-weight:700; }}
.ap-flag .d {{ color:{GREY}; font-size:.88rem; margin-top:.25rem; }}
.ap-step {{ display:inline-block; background:#fff; border:1px solid {LAVENDER_LINE}; border-radius:999px;
           padding:.25rem .8rem; margin:.15rem .25rem .15rem 0; font-size:.8rem; font-weight:600; color:{BLACK}; }}
.ap-step b {{ color:{PURPLE}; }}
.ap-band {{ background:{LIME}; border-radius:14px; padding:.8rem 1.2rem; margin-top:2rem; text-align:center;
           color:{BLACK}; font-weight:700; letter-spacing:.04em; font-size:.82rem; text-transform:uppercase; }}
.ap-note {{ background:{LAVENDER}; border-radius:14px; padding:.6rem .9rem; color:{GREY}; font-size:.85rem; }}

/* buttons: white, clean border, dark text */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button,
div[data-testid="stPopover"] > button, button[data-testid^="stBaseButton"] {{
  background:#fff; color:{BLACK}; border:1.5px solid {BLACK}; border-radius:14px; font-weight:600; padding:.5rem 1.2rem; }}
.stButton > button *, .stDownloadButton > button *, .stFormSubmitButton > button *,
div[data-testid="stPopover"] > button *, button[data-testid^="stBaseButton"] * {{ color:{BLACK} !important; }}
.stButton > button:hover, .stDownloadButton > button:hover, .stFormSubmitButton > button:hover,
div[data-testid="stPopover"] > button:hover, button[data-testid^="stBaseButton"]:hover {{
  background:{LAVENDER}; color:{BLACK}; border-color:{BLACK}; }}
.stButton > button[kind="primary"], .stButton > button[kind="primary"]:hover,
button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-primary"]:hover {{
  background:#fff; color:{BLACK}; border:1.5px solid {BLACK}; }}
.stButton > button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover {{ background:{LAVENDER}; }}
.stButton > button:disabled, button[data-testid^="stBaseButton"]:disabled {{ opacity:.5; background:#fff; }}

/* text and password inputs: white box, black text */
.stTextInput input, .stTextArea textarea {{ border-radius:14px !important; }}
div[data-baseweb="input"], div[data-baseweb="base-input"], div[data-baseweb="textarea"] {{
  background:#fff !important; border:1.5px solid {LAVENDER_LINE} !important; border-radius:14px !important; }}
div[data-baseweb="input"]:focus-within, div[data-baseweb="base-input"]:focus-within {{ border-color:{PURPLE} !important; }}
div[data-baseweb="input"] input, div[data-baseweb="base-input"] input, .stTextInput input, .stTextArea textarea {{
  background:#fff !important; color:{BLACK} !important; -webkit-text-fill-color:{BLACK}; caret-color:{BLACK}; }}
div[data-baseweb="input"] input::placeholder, .stTextInput input::placeholder {{ color:#8A8A8A !important; -webkit-text-fill-color:#8A8A8A; }}
div[data-baseweb="input"] button, div[data-baseweb="input"] button * {{ background:transparent !important; color:{BLACK} !important; border:none !important; }}
div[data-baseweb="input"] svg {{ fill:{BLACK} !important; color:{BLACK} !important; }}

/* file uploader: white drop zone with black text */
div[data-testid="stFileUploader"] section,
div[data-testid="stFileUploaderDropzone"] {{ border-radius:18px; background:#fff !important; border:1.5px dashed {PURPLE}; }}
div[data-testid="stFileUploaderDropzone"],
div[data-testid="stFileUploaderDropzone"] *,
div[data-testid="stFileUploaderDropzoneInstructions"],
div[data-testid="stFileUploaderDropzoneInstructions"] * {{ color:{BLACK} !important; opacity:1 !important; }}
div[data-testid="stFileUploaderDropzone"] small,
div[data-testid="stFileUploaderDropzoneInstructions"] small {{ color:{GREY} !important; }}
div[data-testid="stFileUploaderDropzone"] svg {{ color:{BLACK} !important; fill:{BLACK} !important; }}
div[data-testid="stFileUploaderDropzone"] button {{ background:#fff; border:1.5px solid {BLACK}; }}
div[data-testid="stFileUploaderDropzone"] button, div[data-testid="stFileUploaderDropzone"] button * {{ color:{BLACK} !important; }}

/* expanders and chat messages: dark text and arrows on white */
div[data-testid="stExpander"] {{ border:1px solid {LAVENDER_LINE}; border-radius:16px; background:#fff; }}
div[data-testid="stExpander"] details {{ border:none !important; }}
div[data-testid="stExpander"] summary, div[data-testid="stExpander"] summary * {{ color:{BLACK} !important; }}
div[data-testid="stExpander"] summary svg {{ fill:{BLACK} !important; color:{BLACK} !important; }}
div[data-testid="stChatMessage"] {{ background:#fff; border:1px solid {LAVENDER_LINE}; border-radius:18px; }}
div[data-testid="stChatMessage"] [data-testid="stMarkdownContainer"],
div[data-testid="stChatMessage"] [data-testid="stMarkdownContainer"] *,
div[data-testid="stChatMessage"] [data-testid="stCaptionContainer"],
div[data-testid="stChatMessage"] [data-testid="stCaptionContainer"] * {{ color:{BLACK} !important; }}

/* tables (Source numbers): light cells, dark text */
div[data-testid="stDataFrame"] {{
  --gdg-bg-cell:#FFFFFF; --gdg-bg-cell-medium:{LAVENDER}; --gdg-bg-header:{LAVENDER}; --gdg-bg-header-has-focus:{LAVENDER};
  --gdg-bg-header-hovered:{LAVENDER}; --gdg-text-dark:{BLACK}; --gdg-text-medium:{GREY}; --gdg-text-light:{GREY};
  --gdg-text-header:{BLACK}; --gdg-border-color:{LAVENDER_LINE}; --gdg-horizontal-border-color:{LAVENDER_LINE};
  --gdg-header-font-style:600 13px Inter; --gdg-base-font-style:13px Inter; }}
div[data-testid="stDataFrame"] > div {{ background:#fff; border-radius:12px; }}

/* chat panel: header on top, scrolling messages in the middle, input pinned at the bottom */
div[data-testid="stColumn"]:has(.st-key-chat_panel) {{ position: sticky; top: 3.6rem; align-self: flex-start; }}
.st-key-chat_panel {{ background:#fff; border:1px solid {LAVENDER_LINE}; border-radius:22px; padding:1.2rem 1.2rem 1.1rem;
  box-shadow:0 8px 28px rgba(120,60,180,.08); display:flex; flex-direction:column; gap:1rem; }}
.st-key-chat_panel .ap-chat-head {{ padding-bottom:.9rem; border-bottom:1px solid {LAVENDER_LINE}; }}
.st-key-chat_panel .ap-chat-title {{ font-size:1.2rem; font-weight:800; letter-spacing:-0.02em; color:{BLACK}; line-height:1.25; }}
.st-key-chat_panel .ap-chat-sub {{ font-size:.8rem; color:{GREY}; margin-top:.35rem; line-height:1.3; }}

/* messages area fills the viewport height and scrolls inside */
.st-key-chat_scroll, .st-key-chat_scroll > div {{ height: calc(100vh - 17rem) !important; min-height: 300px; }}
.st-key-chat_scroll {{ border:none; background:transparent; padding:0; }}
.st-key-chat_scroll div[data-testid="stChatMessage"] {{ padding:.6rem .8rem; font-size:.88rem; margin-bottom:.5rem; }}
.st-key-chat_scroll div[data-testid="stChatMessage"] p {{ font-size:.88rem; line-height:1.5; }}

/* suggestion chips */
.st-key-chat_scroll [data-testid="stCaptionContainer"] {{ font-weight:600; color:{GREY}; }}
.st-key-chat_scroll [data-testid="stPills"] button, .st-key-chat_scroll [data-testid="stPills"] [role="button"],
.st-key-chat_scroll button[data-testid^="stBaseButton-pills"] {{
  border-radius:999px; border:1px solid {LAVENDER_LINE}; background:{LAVENDER}; color:{BLACK};
  font-size:.82rem; font-weight:500; padding:.35rem .85rem; height:auto; white-space:normal; text-align:left; }}
.st-key-chat_scroll [data-testid="stPills"] button:hover, .st-key-chat_scroll button[data-testid^="stBaseButton-pills"]:hover {{
  border-color:{PURPLE}; background:#EFE4FA; }}
.st-key-chat_scroll [data-testid="stPills"] button *, .st-key-chat_scroll button[data-testid^="stBaseButton-pills"] * {{ color:{BLACK} !important; }}

/* pinned input */
.st-key-chat_input_slot {{ padding-bottom:.2rem; }}
.st-key-chat_input_slot [data-testid="stChatInput"] {{ border:1px solid {LAVENDER_LINE}; border-radius:14px; background:{LAVENDER}; }}
.st-key-chat_input_slot [data-testid="stChatInput"]:focus-within {{ border-color:{PURPLE}; }}
.st-key-chat_input_slot [data-testid="stChatInput"] > div, .st-key-chat_input_slot [data-testid="stChatInput"] div[data-baseweb] {{
  background:transparent !important; border:none !important; }}
.st-key-chat_input_slot [data-testid="stChatInput"] textarea {{
  font-size:.9rem; background:transparent !important; color:{BLACK} !important; -webkit-text-fill-color:{BLACK}; caret-color:{BLACK}; }}
.st-key-chat_input_slot [data-testid="stChatInput"] textarea::placeholder {{ color:#8A8A8A !important; -webkit-text-fill-color:#8A8A8A; }}
.st-key-chat_input_slot [data-testid="stChatInputSubmitButton"] {{ background:transparent !important; border:none !important; }}
.st-key-chat_input_slot [data-testid="stChatInputSubmitButton"] svg {{ fill:{PURPLE} !important; color:{PURPLE} !important; }}
.st-key-chat_input_slot [data-testid="InputInstructions"] {{ display:none !important; }}
.st-key-chat_panel [data-testid="stElementContainer"]:has(iframe) {{ display:none; }}
</style>
"""


def apply_theme() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def brand_header(subtitle: str = "Portfolio Intelligence") -> None:
    st.markdown(f'<div class="ap-brand"><div class="ap-mark">Arihant<span>PLUS</span></div>'
                f'<div class="ap-tag">{subtitle}</div></div>', unsafe_allow_html=True)


NAV = (("Home", "Home.py"), ("Risk and Similarity", "pages/1_Risk_and_Similarity.py"),
       ("Performance", "pages/2_Performance.py"))


def top_nav(subtitle: str = "Portfolio Intelligence") -> None:
    """Brand on the left, page links in one horizontal row (replaces the sidebar)."""
    with st.container(key="topnav"):
        cols = st.columns([2.9, 0.75, 1.55, 1.2, 2.6], gap="small")
        with cols[0]:
            brand_header(subtitle)
        for col, (label, path) in zip(cols[1:4], NAV):
            with col:
                try:
                    st.page_link(path, label=label)
                except Exception:  # page not registered (e.g. app started from another entry file)
                    st.markdown(f"**{label}**")


def footer() -> None:
    st.markdown('<div class="ap-band">For education only. Not investment advice. '
                'Past performance does not guarantee future returns.</div>', unsafe_allow_html=True)


def metric_card(label: str, value: str, sub: str = "") -> str:
    return (f'<div class="ap-metric"><div class="k">{tidy(label)}</div><div class="v">{tidy(value)}</div>'
            f'<div class="s">{tidy(sub)}</div></div>')


def pill(text: str, color: str) -> str:
    return f'<span class="ap-pill" style="background:{color}">{text}</span>'