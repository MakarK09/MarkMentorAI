"""
views/theme.py — the design system: tokens, stylesheet and UI building blocks.
==============================================================================

THEORY (for beginners)
----------------------
.streamlit/config.toml sets Streamlit's own colours and fonts. Some things it
can't style (a stepper, status pills, a checklist, card shadows, focus rings,
mobile rules), so this file adds one CSS stylesheet and small helpers that
draw those pieces. Every screen uses them, so the whole app shares one visual
language, and a design change only has to be made here.

    TOKENS (same values as config.toml)
      GREEN #124C3D / GREEN_DARK #0B362D   brand, navigation, primary actions
      GOLD  #D9B23F / GOLD_SOFT  #F7EBC2   sparing accent
      BG    #F7F9FA page, CARD #FFFFFF     light surfaces
      TEXT  #202C2A, TEXT_2 #64736F        primary / secondary text
      SUCCESS, WARNING, ERROR, INFO        status colours (always with words)

    LAYOUT          page_header(), section(), card_head(), empty_state()
    DATA            stat_card(), status_pill(), verdict_badge(), chips(),
                    mini_bar(), score_ring(), stat_band()
    GUIDANCE        stepper(), checklist(), feature_card()
    CHROME          inject_css(), logo(), sidebar_user()

    MOTION is short and quiet (cards fade in, lift slightly on hover) and is
    switched off when the computer's "reduce motion" setting is on.
    ACCESSIBILITY: visible gold focus rings for keyboard users, AA contrast,
    and every coloured status also says its meaning in words.

Text passed to these helpers is HTML-escaped, so a student's question or an
AI comment can never break the page layout.
"""

from html import escape
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import streamlit as st

# --- design tokens -----------------------------------------------------------
GREEN = "#124C3D"
GREEN_DARK = "#0B362D"
GREEN_DEEP = GREEN_DARK          # kept for older imports
GREEN_TINT = "#F1F6F4"
GREEN_SOFT = "#E3EFEA"
GOLD = "#D9B23F"
GOLD_SOFT = "#F7EBC2"
GOLD_TINT = "#FCF6E3"
GOLD_TEXT = "#7A5F0E"            # gold darkened enough for small text on white
WHITE = "#FFFFFF"
BG = "#F7F9FA"
TEXT = "#202C2A"
TEXT_2 = "#64736F"
BORDER = "#E1E7E5"
SUCCESS, SUCCESS_BG, SUCCESS_TEXT = "#21865B", "#E5F4EC", "#176A47"
WARNING, WARNING_BG, WARNING_TEXT = "#D99A28", "#FCF1DC", "#8A5A0B"
ERROR, ERROR_BG, ERROR_TEXT = "#D9534F", "#FBE7E6", "#A23A36"
INFO, INFO_BG, INFO_TEXT = "#258CCB", "#E5F1F9", "#1B6A9B"
SHADOW = "0 1px 2px rgba(16,40,34,.05), 0 1px 3px rgba(16,40,34,.06)"
SHADOW_HOVER = "0 6px 18px -6px rgba(16,40,34,.18)"
ASSETS = Path(__file__).parent / "assets"

CSS = f"""
<style>
/* ===== page frame ====================================================== */
[data-testid="stMainBlockContainer"], .block-container {{
    padding-top: 3.25rem; padding-bottom: 4rem; max-width: 1240px; }}
header[data-testid="stHeader"] {{ background: transparent; }}
h1, h2, h3, h4, h5 {{ color: {TEXT}; letter-spacing: -0.015em; }}
hr {{ border-color: {BORDER} !important; }}
p, li {{ line-height: 1.6; }}

/* keyboard focus: always visible (WCAG 2.2 "focus visible") */
button:focus-visible, a:focus-visible, input:focus-visible, textarea:focus-visible,
[role="tab"]:focus-visible, [role="radio"]:focus-visible, summary:focus-visible {{
    outline: 3px solid {GOLD} !important; outline-offset: 2px !important; }}

/* ===== sidebar ========================================================= */
section[data-testid="stSidebar"] {{ box-shadow: 1px 0 0 rgba(0,0,0,.04); }}
section[data-testid="stSidebar"] [data-testid="stNavSectionHeader"] {{
    color: rgba(232,240,237,.62) !important; text-transform: uppercase; letter-spacing: .11em;
    font-size: .7rem; font-weight: 700; margin-top: .4rem; }}
section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"] {{
    border-radius: .5rem; transition: background .15s ease; margin: 1px 0; }}
section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"]:hover {{ background: rgba(255,255,255,.07); }}
section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"][aria-current="page"] {{
    background: rgba(217,178,63,.16); box-shadow: inset 3px 0 0 {GOLD}; }}
section[data-testid="stSidebar"] a[data-testid="stSidebarNavLink"][aria-current="page"] span {{
    color: #FFFFFF !important; font-weight: 650; }}
/* account block sits at the bottom of the sidebar */
[data-testid="stSidebarContent"] {{ display: flex; flex-direction: column; }}
[data-testid="stSidebarUserContent"] {{ margin-top: auto; padding-bottom: 1.25rem; }}
.sidebar-user {{ display: flex; align-items: center; gap: .7rem; padding: .7rem .75rem; margin-bottom: .6rem;
                 background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.1); border-radius: .7rem; }}
.sidebar-user .avatar {{ width: 2.3rem; height: 2.3rem; border-radius: 50%; background: {GOLD}; color: {GREEN_DARK};
                         display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: .9rem;
                         flex-shrink: 0; }}
.sidebar-user .who {{ line-height: 1.25; color: #FFFFFF; font-weight: 600; font-size: .9rem; overflow: hidden;
                      text-overflow: ellipsis; }}
.sidebar-user .handle {{ color: rgba(232,240,237,.7); font-size: .78rem; font-weight: 400; }}

/* ===== buttons ========================================================= */
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button,
[data-testid="stPopover"] button {{ font-weight: 600; transition: background .15s ease, border-color .15s ease,
    box-shadow .15s ease, transform .05s ease; min-height: 2.5rem; }}
.stButton > button[kind="primary"]:hover, [data-testid="stFormSubmitButton"] > button[kind="primaryFormSubmit"]:hover {{
    background: {GREEN_DARK}; border-color: {GREEN_DARK}; box-shadow: {SHADOW_HOVER}; }}
.stButton > button[kind="secondary"], .stDownloadButton > button {{ background: {WHITE}; }}
.stButton > button[kind="secondary"]:hover, .stDownloadButton > button:hover {{
    border-color: {GREEN}; color: {GREEN}; background: {GREEN_TINT}; }}
.stButton > button:active {{ transform: translateY(1px); }}

/* ===== cards, metrics, tabs, expanders, tables ========================= */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]),
div[class*="st-key-card"] {{ background: {WHITE}; }}
[data-testid="stVerticalBlockBorderWrapper"] {{ transition: box-shadow .18s ease; }}
[data-testid="stMetric"] {{ background: {WHITE}; box-shadow: {SHADOW}; }}
[data-testid="stMetricValue"] {{ color: {TEXT}; font-weight: 700; }}
[data-testid="stMetricLabel"] p {{ color: {TEXT_2}; font-size: .8rem; font-weight: 600; }}
.stTabs [data-baseweb="tab-list"] {{ gap: .25rem; border-bottom: 1px solid {BORDER}; }}
.stTabs [data-baseweb="tab"] {{ font-weight: 600; padding: .55rem .9rem; color: {TEXT_2}; }}
.stTabs [aria-selected="true"] {{ color: {GREEN}; }}
.stTabs [data-baseweb="tab-highlight"] {{ background-color: {GREEN}; height: 2px; }}
[data-testid="stExpander"] details {{ background: {WHITE}; border-color: {BORDER}; }}
[data-testid="stExpander"] summary:hover {{ color: {GREEN}; }}
[data-testid="stDataFrame"] {{ border-radius: .6rem; }}
[data-testid="stFileUploaderDropzone"] {{ background: {GREEN_TINT}; border: 1.5px dashed #9DBFB1; }}
[data-testid="stFileUploaderDropzone"]:hover {{ border-color: {GREEN}; }}
[data-testid="stAlert"] {{ border-radius: .6rem; }}
[data-testid="stForm"] {{ background: {WHITE}; border-color: {BORDER}; box-shadow: {SHADOW}; }}

/* the green score card on the results screen */
div.st-key-scorecard {{ background: linear-gradient(135deg, {GREEN_DARK}, {GREEN}); border-radius: .9rem;
                       padding: 1.5rem 1.75rem; color: {WHITE}; box-shadow: {SHADOW_HOVER}; }}
div.st-key-scorecard p, div.st-key-scorecard li, div.st-key-scorecard span, div.st-key-scorecard h4,
div.st-key-scorecard strong {{ color: {WHITE}; }}
div.st-key-scorecard [data-testid="stCaptionContainer"] p {{ color: rgba(255,255,255,.75); }}
div.st-key-scorecard [data-testid="stMetric"] {{ background: transparent; box-shadow: none; padding-left: 0; }}
div.st-key-scorecard [data-testid="stMetricValue"] {{ color: {WHITE}; }}
div.st-key-scorecard [data-testid="stMetricLabel"] p {{ color: {GOLD_SOFT}; }}
div.st-key-scorecard [data-testid="stMetricDelta"] {{ color: rgba(255,255,255,.75); background: rgba(255,255,255,.1); }}

/* earned / missed mark cards on the results screen (containers keyed earned_N / missed_N) */
div[class*="st-key-earned_"], div[class*="st-key-missed_"] {{
    border-left: 4px solid {SUCCESS}; background: {SUCCESS_BG}; padding: .7rem .9rem;
    border-radius: 0 .55rem .55rem 0; gap: .2rem; }}
div[class*="st-key-missed_"] {{ border-left-color: {WARNING}; background: {WARNING_BG}; }}

/* ===== page header & sections ========================================== */
.page-header {{ margin: 0 0 1.5rem 0; }}
.page-header .crumbs {{ display: flex; align-items: center; gap: .4rem; color: {TEXT_2}; font-size: .8rem;
                        font-weight: 600; margin-bottom: .4rem; }}
.page-header .crumbs .sep {{ opacity: .5; }}
.page-header .crumbs .here {{ color: {GREEN}; }}
.page-header h1 {{ font-size: 1.95rem; font-weight: 700; margin: 0; padding: 0; line-height: 1.2; }}
.page-header .subtitle {{ color: {TEXT_2}; margin: .4rem 0 0 0; font-size: 1rem; max-width: 52rem; }}

.section-title {{ display: flex; align-items: baseline; gap: .6rem; margin: 1.6rem 0 .75rem 0; }}
.section-title h3 {{ margin: 0; padding: 0; font-size: 1.25rem; font-weight: 650; }}
.section-title.small {{ margin: .1rem 0 .55rem 0; }}
.section-title.small h3 {{ font-size: 1.05rem; }}
.section-caption {{ color: {TEXT_2}; font-size: .9rem; margin: -.35rem 0 .9rem 0; }}

.card-head {{ display: flex; align-items: center; gap: .7rem; margin-bottom: .35rem; }}
.card-head .ico {{ width: 2.3rem; height: 2.3rem; border-radius: .6rem; background: {GREEN_SOFT}; color: {GREEN};
                   display: grid; place-items: center; flex-shrink: 0; }}
.card-head .ico.gold {{ background: {GOLD_TINT}; color: {GOLD_TEXT}; }}
.card-head h4 {{ margin: 0; padding: 0; font-size: 1.02rem; font-weight: 650; }}
.card-head p {{ margin: .1rem 0 0 0; color: {TEXT_2}; font-size: .86rem; line-height: 1.45; }}
.msi {{ font-family: "Material Symbols Rounded"; font-weight: normal; font-style: normal; font-size: 1.3rem;
        line-height: 1; letter-spacing: normal; text-transform: none; display: inline-block; white-space: nowrap;
        -webkit-font-feature-settings: "liga"; font-feature-settings: "liga"; -webkit-font-smoothing: antialiased; }}

/* ===== stat cards ===================================================== */
.stat-card {{ background: {WHITE}; border: 1px solid {BORDER}; border-radius: .8rem; padding: 1rem 1.1rem;
              box-shadow: {SHADOW}; height: 100%; min-height: 8.4rem; display: flex; flex-direction: column;
              transition: box-shadow .18s ease, transform .18s ease; }}
.stat-card:hover {{ box-shadow: {SHADOW_HOVER}; transform: translateY(-1px); }}
.stat-card .top {{ display: flex; align-items: center; justify-content: space-between; }}
.stat-card .lbl {{ color: {TEXT_2}; font-size: .82rem; font-weight: 600; }}
.stat-card .ico {{ width: 2rem; height: 2rem; border-radius: .5rem; background: {GREEN_SOFT}; color: {GREEN};
                   display: grid; place-items: center; }}
.stat-card .ico .msi {{ font-size: 1.15rem; }}
.stat-card .val {{ font-size: 1.85rem; font-weight: 700; color: {TEXT}; margin: .35rem 0 .15rem 0; line-height: 1.1; }}
.stat-card .sub {{ color: {TEXT_2}; font-size: .8rem; margin-top: auto; }}
.stat-card .sub.up {{ color: {SUCCESS_TEXT}; }}
.stat-card .sub.down {{ color: {ERROR_TEXT}; }}

/* ===== pills, badges, chips =========================================== */
.badge, .pill {{ display: inline-flex; align-items: center; gap: .3rem; padding: .15rem .6rem; border-radius: 999px;
                 font-size: .78rem; font-weight: 650; line-height: 1.5; white-space: nowrap; vertical-align: middle; }}
.badge.strong, .pill.success {{ background: {SUCCESS_BG}; color: {SUCCESS_TEXT}; }}
.badge.mid, .pill.warning {{ background: {WARNING_BG}; color: {WARNING_TEXT}; }}
.badge.low, .pill.error {{ background: {ERROR_BG}; color: {ERROR_TEXT}; }}
.pill.info {{ background: {INFO_BG}; color: {INFO_TEXT}; }}
.pill.neutral {{ background: #EEF2F1; color: {TEXT_2}; }}
.badge::before, .pill::before {{ content: ""; width: .42rem; height: .42rem; border-radius: 50%; background: currentColor; }}
div.st-key-scorecard .badge {{ background: rgba(255,255,255,.14); color: {WHITE}; }}
.chip {{ display: inline-block; padding: .22rem .7rem; margin: 0 .35rem .45rem 0; border-radius: 999px;
         background: {GREEN_TINT}; color: {GREEN}; font-size: .84rem; font-weight: 600; border: 1px solid {GREEN_SOFT}; }}

/* ===== stepper (progress through the marking flow) ===================== */
.stepper {{ display: flex; align-items: center; margin: 0 0 1.75rem 0; background: {WHITE};
            border: 1px solid {BORDER}; border-radius: .8rem; padding: .85rem 1.1rem; box-shadow: {SHADOW}; }}
.stepper .step {{ display: flex; align-items: center; gap: .6rem; color: {TEXT_2}; flex-shrink: 0; }}
.stepper .line {{ flex: 1; height: 2px; background: {BORDER}; margin: 0 .85rem; min-width: 1rem; }}
.stepper .line.done {{ background: {GREEN}; }}
.stepper .num {{ width: 1.9rem; height: 1.9rem; border-radius: 50%; display: grid; place-items: center;
                 font-weight: 700; font-size: .85rem; border: 2px solid {BORDER}; background: {WHITE}; }}
.stepper .label {{ font-weight: 600; font-size: .9rem; line-height: 1.2; }}
.stepper .state {{ display: block; font-weight: 600; font-size: .68rem; text-transform: uppercase; letter-spacing: .08em; }}
.stepper .step.current {{ color: {TEXT}; }}
.stepper .step.current .num {{ background: {GREEN}; border-color: {GREEN}; color: {WHITE};
                               box-shadow: 0 0 0 4px {GREEN_SOFT}; }}
.stepper .step.current .state {{ color: {GREEN}; }}
.stepper .step.done {{ color: {GREEN}; }}
.stepper .step.done .num {{ background: {GREEN_SOFT}; border-color: {GREEN_SOFT}; color: {GREEN}; }}

/* ===== getting-started checklist ====================================== */
.checklist .bar {{ height: 6px; border-radius: 3px; background: #EEF2F1; overflow: hidden; margin: .3rem 0 .9rem 0; }}
.checklist .bar span {{ display: block; height: 100%; background: {GREEN}; border-radius: 3px; }}
.checklist .count {{ color: {TEXT_2}; font-size: .82rem; font-weight: 600; }}
.checklist .item {{ display: flex; gap: .7rem; align-items: flex-start; padding: .55rem 0; border-top: 1px solid #F0F3F2; }}
.checklist .item:first-of-type {{ border-top: 0; }}
.checklist .tick {{ width: 1.45rem; height: 1.45rem; border-radius: 50%; border: 2px solid #C7D3CF; flex-shrink: 0;
                    display: grid; place-items: center; margin-top: .1rem; }}
.checklist .item.done .tick {{ background: {SUCCESS}; border-color: {SUCCESS}; color: {WHITE}; }}
.checklist .item.done .tick .msi {{ font-size: 1rem; }}
.checklist .t {{ font-weight: 600; font-size: .92rem; }}
.checklist .item.done .t {{ color: {TEXT_2}; text-decoration: line-through; text-decoration-color: #B8C4C0; }}
.checklist .d {{ color: {TEXT_2}; font-size: .82rem; line-height: 1.4; }}

/* ===== welcome banner, empty states, home-page pieces ================== */
.welcome {{ background: linear-gradient(120deg, {GREEN_DARK} 0%, {GREEN} 70%); color: {WHITE};
            border-radius: 1rem; padding: 1.75rem 2rem; position: relative; overflow: hidden; }}
.welcome::after {{ content: ""; position: absolute; right: -3rem; top: -4rem; width: 14rem; height: 14rem;
                   border-radius: 50%; background: radial-gradient(circle, rgba(217,178,63,.28), transparent 70%); }}
.welcome .hello {{ color: {GOLD_SOFT}; font-size: .85rem; font-weight: 600; margin-bottom: .3rem; }}
.welcome h1 {{ color: {WHITE}; font-size: 1.85rem; margin: 0 0 .4rem 0; padding: 0; }}
.welcome p {{ color: rgba(255,255,255,.82); margin: 0; max-width: 40rem; font-size: .98rem; }}
.welcome .meta {{ margin-top: .9rem; display: flex; gap: .5rem; flex-wrap: wrap; }}
.welcome .meta span {{ background: rgba(255,255,255,.12); border-radius: 999px; padding: .2rem .7rem; font-size: .8rem;
                       font-weight: 600; color: {WHITE}; }}

.empty {{ text-align: center; padding: 2rem 1rem; }}
.empty .ico {{ width: 3.2rem; height: 3.2rem; border-radius: 50%; background: {GREEN_SOFT}; color: {GREEN};
               display: grid; place-items: center; margin: 0 auto .8rem auto; }}
.empty h4 {{ margin: 0 0 .3rem 0; padding: 0; font-size: 1.05rem; }}
.empty p {{ color: {TEXT_2}; margin: 0 auto; max-width: 28rem; font-size: .9rem; }}

.hero {{ background: linear-gradient(135deg, {GREEN_DARK} 0%, {GREEN} 65%, #1B5E4C 100%); color: {WHITE};
         border-radius: 1.1rem; padding: 3.2rem 2.75rem; margin-bottom: 1.5rem; position: relative; overflow: hidden; }}
.hero::after {{ content: ""; position: absolute; right: -5rem; top: -6rem; width: 22rem; height: 22rem;
                border-radius: 50%; background: radial-gradient(circle, rgba(217,178,63,.3), transparent 70%); }}
.hero h1 {{ color: {WHITE}; font-size: 2.6rem; line-height: 1.12; margin: 0 0 .9rem 0; max-width: 40rem; }}
.hero h1 em {{ color: {GOLD}; font-style: normal; }}
.hero p {{ color: rgba(255,255,255,.85); font-size: 1.12rem; max-width: 44rem; margin: 0; }}
.hero .eyebrow {{ display: inline-block; font-size: .78rem; color: {GOLD_SOFT}; font-weight: 600; margin-bottom: 1rem;
                  padding: .3rem .8rem; background: rgba(255,255,255,.1); border-radius: 999px; }}

.feature .icon {{ width: 2.5rem; height: 2.5rem; border-radius: .6rem; background: {GREEN_SOFT}; color: {GREEN};
                  display: grid; place-items: center; font-weight: 700; font-size: 1.05rem; margin-bottom: .75rem; }}
.feature h4 {{ margin: 0 0 .35rem 0; padding: 0; font-size: 1.05rem; }}
.feature p {{ margin: 0; color: {TEXT_2}; font-size: .93rem; }}

/* ===== score ring, stat band, mini bar ================================ */
@property --p {{ syntax: "\\3C number\\3E"; inherits: false; initial-value: 0; }}
@property --n {{ syntax: "\\3C integer\\3E"; inherits: false; initial-value: 0; }}
@keyframes ringFill {{ from {{ --p: 0; }} }}
@keyframes countUp {{ from {{ --n: 0; }} }}
.ring {{ --size: 7.5rem; width: var(--size); height: var(--size); border-radius: 50%; position: relative;
         background: conic-gradient({GOLD} calc(var(--p) * 1%), rgba(255,255,255,.16) 0);
         animation: ringFill 1.2s cubic-bezier(.2,.8,.2,1) both; display: grid; place-items: center; }}
.ring.on-light {{ background: conic-gradient({GREEN} calc(var(--p) * 1%), {GREEN_SOFT} 0); }}
.ring::before {{ content: ""; position: absolute; inset: .6rem; border-radius: 50%; background: {GREEN}; }}
.ring.on-light::before {{ background: {WHITE}; }}
.ring .val {{ position: relative; text-align: center; line-height: 1; color: {WHITE}; }}
.ring.on-light .val {{ color: {GREEN}; }}
.ring .val b {{ font-size: 1.7rem; font-weight: 800; display: block; }}
.ring .val small {{ font-size: .68rem; letter-spacing: .1em; text-transform: uppercase; opacity: .85; }}
.stat-band {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(9rem, 1fr)); gap: .75rem; margin: 1.25rem 0 .5rem 0; }}
.stat {{ background: {WHITE}; border: 1px solid {BORDER}; border-radius: .8rem; padding: .9rem 1rem; box-shadow: {SHADOW}; }}
.stat .num {{ font-size: 1.9rem; font-weight: 800; color: {GREEN}; counter-reset: n var(--n);
              animation: countUp 1.4s cubic-bezier(.2,.8,.2,1) both; }}
.stat .num::after {{ content: counter(n); }}
.stat .lbl {{ font-size: .8rem; color: {TEXT_2}; font-weight: 600; }}
.mini-bar {{ height: 6px; border-radius: 3px; background: #EEF2F1; overflow: hidden; margin-top: .35rem; }}
.mini-bar span {{ display: block; height: 100%; background: {SUCCESS}; border-radius: 3px; }}
.mini-bar span.mid {{ background: {WARNING}; }}
.mini-bar span.low {{ background: {ERROR}; }}

/* ===== motion (short, quiet) ========================================== */
@keyframes fadeUp {{ from {{ opacity: 0; transform: translateY(8px); }} to {{ opacity: 1; transform: none; }} }}
.page-header, .welcome, .hero, .stepper, .stat-card, .stat-band, div.st-key-scorecard {{
    animation: fadeUp .35s ease-out both; }}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation: none !important; transition: none !important; }}
}}

/* ===== responsive: tablets and phones ================================= */
@media (max-width: 900px) {{
  [data-testid="stMainBlockContainer"], .block-container {{ padding-left: 1.1rem; padding-right: 1.1rem; }}
  .hero {{ padding: 2.2rem 1.5rem; }} .hero h1 {{ font-size: 2rem; }}
}}
@media (max-width: 640px) {{
  [data-testid="stMainBlockContainer"], .block-container {{ padding-top: 2.75rem; }}
  .page-header h1 {{ font-size: 1.55rem; }}
  .welcome {{ padding: 1.3rem 1.2rem; }} .welcome h1 {{ font-size: 1.45rem; }}
  .hero h1 {{ font-size: 1.7rem; }} .hero p {{ font-size: 1rem; }}
  .stepper {{ padding: .7rem .8rem; }}
  .stepper .step:not(.current) .label {{ display: none; }}   /* keep the current step's name only */
  .stepper .line {{ margin: 0 .4rem; }}
  .stat-card {{ min-height: 0; }}
  .stButton > button, .stDownloadButton > button {{ min-height: 2.75rem; }}   /* touch-friendly */
}}

.muted {{ color: {TEXT_2}; font-size: .88rem; }}

/* ===== business vocabulary (views/vocabulary.py) ===================== */
.letter-head {{ font-size: 1.35rem; font-weight: 800; color: {GREEN}; border-bottom: 2px solid {GOLD};
  padding-bottom: .15rem; margin: 1.1rem 0 .5rem; }}
.term-title {{ font-size: 1.05rem; font-weight: 700; color: {TEXT}; margin: 0 0 .25rem; }}
.term-def {{ color: {TEXT}; line-height: 1.55; margin: .2rem 0 .35rem; }}
.term-meta {{ color: {TEXT_2}; font-size: .82rem; }}
mark.hit {{ background: {GOLD_SOFT}; color: {TEXT}; padding: 0 .1rem; border-radius: .2rem; }}
.flashcard {{ min-height: 15rem; display: flex; flex-direction: column; justify-content: center; align-items: center;
  text-align: center; padding: 2rem 2.2rem; border-radius: 1rem; border: 1px solid {BORDER};
  background: {WHITE}; box-shadow: {SHADOW_HOVER}; animation: flip-in .35s ease; }}
.flashcard .side {{ font-size: .75rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
  color: {GOLD_TEXT}; margin-bottom: .7rem; }}
.flashcard .big {{ font-size: 1.9rem; font-weight: 800; color: {GREEN}; line-height: 1.2; }}
.flashcard .def {{ font-size: 1.15rem; color: {TEXT}; line-height: 1.6; max-width: 46rem; }}
.flashcard .hint {{ margin-top: 1rem; color: {TEXT_2}; font-size: .85rem; }}
.flashcard.back {{ background: linear-gradient(135deg, {GREEN_DARK}, {GREEN}); border-color: {GREEN}; }}
.flashcard.back .big, .flashcard.back .def {{ color: {WHITE}; }}
.flashcard.back .side {{ color: {GOLD_SOFT}; }}
.flashcard.back .hint {{ color: rgba(255,255,255,.78); }}
@keyframes flip-in {{ from {{ transform: rotateY(-70deg); opacity: .2; }} to {{ transform: none; opacity: 1; }} }}
@media (prefers-reduced-motion: reduce) {{ .flashcard {{ animation: none; }} }}
.quiz-q {{ font-size: 1.12rem; line-height: 1.6; padding: 1rem 1.2rem; border-left: 4px solid {GOLD};
  background: {GOLD_TINT}; border-radius: .5rem; margin-bottom: .6rem; }}
@media (max-width: 640px) {{ .flashcard .big {{ font-size: 1.45rem; }} .flashcard {{ min-height: 12rem; padding: 1.4rem; }} }}
</style>
"""


def inject_css() -> None:
    """Add the stylesheet. Streamlit re-runs the script on every click, so
    app.py calls this on every run."""
    st.html(CSS)


def _p(text: str) -> str:
    """Escape text for HTML (student and AI text must never become markup)."""
    return escape(str(text))


def icon(name: str) -> str:
    """A Material Symbols icon (the same set Streamlit uses), e.g. icon('upload')."""
    return f'<span class="msi" aria-hidden="true">{_p(name)}</span>'


# --- layout -------------------------------------------------------------------
def page_header(title: str, subtitle: Optional[str] = None, eyebrow: Optional[str] = None) -> None:
    """Page title with a breadcrumb ("Assessment › Mark an answer"), so the
    student always knows where they are."""
    crumbs = (f'<div class="crumbs" aria-label="You are here">{_p(eyebrow)}<span class="sep">›</span>'
              f'<span class="here">{_p(title)}</span></div>') if eyebrow else ""
    st.html(f'<div class="page-header">{crumbs}<h1>{_p(title)}</h1>'
            + (f'<p class="subtitle">{_p(subtitle)}</p>' if subtitle else "") + "</div>")


def section(title: str, caption: Optional[str] = None, small: bool = False) -> None:
    st.html(f'<div class="section-title{" small" if small else ""}"><h3>{_p(title)}</h3></div>'
            + (f'<p class="section-caption">{_p(caption)}</p>' if caption else ""))


def card_head(icon_name: str, title: str, text: Optional[str] = None, gold: bool = False) -> None:
    """Icon tile + title (+ one line of text) at the top of a card."""
    st.html(f'<div class="card-head"><div class="ico{" gold" if gold else ""}">{icon(icon_name)}</div>'
            f'<div><h4>{_p(title)}</h4>' + (f"<p>{_p(text)}</p>" if text else "") + "</div></div>")


def empty_state(icon_name: str, title: str, text: str) -> None:
    """What to show when there is nothing yet, and what to do next."""
    st.html(f'<div class="empty"><div class="ico">{icon(icon_name)}</div><h4>{_p(title)}</h4>'
            f"<p>{_p(text)}</p></div>")


# --- data ---------------------------------------------------------------------
def stat_card(icon_name: str, label: str, value: str, sub: str = "", trend: str = "") -> None:
    """One overview number. trend 'up'/'down' colours the sub-line (which also
    says the change in words, e.g. '+6 pts vs previous 5')."""
    st.html(f'<div class="stat-card"><div class="top"><span class="lbl">{_p(label)}</span>'
            f'<span class="ico">{icon(icon_name)}</span></div><div class="val">{_p(value)}</div>'
            f'<div class="sub {trend}">{_p(sub)}</div></div>')


def status_pill(text: str, tone: str = "neutral") -> str:
    """tone: success / warning / error / info / neutral. The text says the meaning."""
    return f'<span class="pill {tone}">{_p(text)}</span>'


def verdict_badge(percent: float) -> str:
    """HTML pill with a WORD, so colour is never the only signal. Thresholds
    are unchanged: 70 % and above Strong, 40 % and above Getting there."""
    if percent >= 0.7:
        return '<span class="badge strong">Strong</span>'
    if percent >= 0.4:
        return '<span class="badge mid">Getting there</span>'
    return '<span class="badge low">Needs work</span>'


def chips(items: List[str]) -> str:
    return "".join(f'<span class="chip">{_p(item)}</span>' for item in items)


def mini_bar(percent: float) -> str:
    p = max(0, min(100, round(percent * 100)))
    tone = "" if percent >= 0.7 else "mid" if percent >= 0.4 else "low"
    return f'<div class="mini-bar" aria-hidden="true"><span class="{tone}" style="width:{p}%"></span></div>'


def score_ring(percent: float, caption: str, on_light: bool = False) -> str:
    """A ring that fills up to the score. The number is written inside it,
    so the ring is never the only way to read the score."""
    p = max(0, min(100, round(percent * 100)))
    return (f'<div class="ring{" on-light" if on_light else ""}" style="--p:{p}" role="img" '
            f'aria-label="{_p(caption)}: {p} percent"><div class="val"><b>{p}%</b><small>{_p(caption)}</small></div></div>')


def stat_band(items: List[tuple]) -> None:
    """(number, label) tiles whose numbers count up from 0 when shown."""
    tiles = "".join(f'<div class="stat"><div class="num" style="--n:{int(n)}" aria-label="{int(n)}"></div>'
                    f'<div class="lbl">{_p(label)}</div></div>' for n, label in items)
    st.html(f'<div class="stat-band">{tiles}</div>')


# --- guidance -----------------------------------------------------------------
def stepper(current: int, labels: List[str]) -> None:
    """Numbered steps joined by a line: done / current / to do. Each step says
    its state in words, for colour-blind students and screen readers."""
    parts = []
    for i, label in enumerate(labels, start=1):
        if i < current:
            css, state, num = "done", "Done", "✓"
        elif i == current:
            css, state, num = "current", f"Step {i} of {len(labels)}", str(i)
        else:
            css, state, num = "", f"Step {i}", str(i)
        if i > 1:
            parts.append(f'<span class="line{" done" if i <= current else ""}"></span>')
        parts.append(f'<div class="step {css}"{" aria-current=step" if css == "current" else ""}>'
                     f'<span class="num">{num}</span><span class="label"><span class="state">{state}</span>'
                     f"{_p(label)}</span></div>")
    st.html(f'<nav class="stepper" aria-label="Progress">{"".join(parts)}</nav>')


def checklist(items: Sequence[Tuple[bool, str, str]]) -> None:
    """Getting-started list: (done, title, description). The progress bar and
    count come from the same booleans, which callers compute from real data."""
    done = sum(1 for d, _, _ in items if d)
    rows = "".join(
        f'<div class="item{" done" if d else ""}"><span class="tick">{icon("check") if d else ""}</span>'
        f'<div><div class="t">{_p(t)}</div><div class="d">{_p(desc)}</div></div></div>'
        for d, t, desc in items)
    pct = round(100 * done / len(items)) if items else 0
    st.html(f'<div class="checklist"><span class="count">{done} of {len(items)} done</span>'
            f'<div class="bar" role="progressbar" aria-valuenow="{pct}" aria-valuemin="0" aria-valuemax="100">'
            f'<span style="width:{pct}%"></span></div>{rows}</div>')


def feature_card(icon_text: str, title: str, text: str) -> str:
    return (f'<div class="feature"><div class="icon">{_p(icon_text)}</div>'
            f"<h4>{_p(title)}</h4><p>{_p(text)}</p></div>")


# --- chrome -------------------------------------------------------------------
def logo(on_dark: bool) -> None:
    """The wordmark above the navigation (white text on the green sidebar,
    green text on the white top bar). The small square shows when the
    sidebar is collapsed."""
    variant = "dark" if on_dark else "light"
    st.logo(str(ASSETS / f"logo_{variant}.svg"), size="large", icon_image=str(ASSETS / "logo_icon.svg"))


def sidebar_user(display_name: str, username: str) -> None:
    initials = "".join(part[0] for part in display_name.split()[:2]).upper() or "?"
    st.html(f'<div class="sidebar-user"><div class="avatar">{_p(initials)}</div>'
            f'<div class="who">{_p(display_name)}<br><span class="handle">@{_p(username)}</span></div></div>')
