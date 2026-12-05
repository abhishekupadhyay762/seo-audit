"""
SEO Audit Toolkit - shared screen code (look, sidebar, results view)

Used by every tool screen (page_*.py) so they all look and behave the same.

The colours and fonts come from .streamlit/config.toml. The CSS below only styles
the parts Streamlit has no setting for (page header, input panel, status bar).
"""

import time
from datetime import datetime
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

import seo_checks as checks
import seo_core as core
import seo_crawl as crawl
import seo_filters as flt
import seo_page as page
import seo_report as report
import seo_tech as tech

APP_NAME = "SEO Audit Toolkit"     # shown in the sidebar and the browser tab
APP_SLUG = "seo-audit-toolkit"     # shown in the breadcrumb line above each page title

# Status colours for the stacked bars (always shown with a label and a count, never colour alone)
GOOD, WARN, SERIOUS, BAD, GREY = "#0ca30c", "#fab219", "#ec835a", "#d03b3b", "#898781"
STATUS_COLORS = {"200 OK": GOOD, "Redirect": WARN, "4xx": BAD, "5xx or failed": SERIOUS, "Other": GREY}

CSS = """
<style>
/* ---- sidebar brand */
.tk-brand { display: flex; align-items: center; gap: .6rem; padding: 0 .3rem .4rem; }
.tk-mark { flex: none; width: 30px; height: 30px; border-radius: 7px; background: PRIMARY; display: flex;
           flex-direction: column; justify-content: center; gap: 3px; padding: 0 7px; box-sizing: border-box; }
.tk-mark span { display: block; height: 3px; border-radius: 2px; background: #fff; }
.tk-mark span:nth-child(1) { width: 16px; }
.tk-mark span:nth-child(2) { width: 12px; margin-left: 4px; }
.tk-mark span:nth-child(3) { width: 8px; margin-left: 4px; }
.tk-brand-name { font-weight: 700; font-size: .98rem; line-height: 1.2; letter-spacing: -.01em; }
.tk-brand-sub { font-size: .8rem; line-height: 1.3; opacity: .7; }

/* ---- compact app frame: small paddings, tight gaps (so a dashboard fits on one screen) */
[data-testid="stHeader"] { height: 2.4rem; background: transparent; }
[data-testid="stHeader"], [data-testid="stHeader"] * { pointer-events: none; }   /* never cover the buttons below */
[data-testid="stHeader"] button, [data-testid="stHeader"] a { pointer-events: auto; }
[data-testid="stMainBlockContainer"] { padding: 2.7rem 1.6rem 2rem; max-width: 100%; }
[data-testid="stMain"] [data-testid="stVerticalBlock"] { gap: .55rem; }
[data-testid="stMain"] [data-testid="stHorizontalBlock"] { gap: .6rem; }
.st-key-tk_topbar { margin-bottom: -2.6rem; z-index: 5; pointer-events: none; }
.st-key-tk_topbar > div { pointer-events: auto; }
.st-key-tk_topbar button { min-height: 2rem; padding: .15rem .7rem; font-size: .85rem; }
section[data-testid="stSidebar"] { width: 236px !important; min-width: 236px !important; }
[data-testid="stSidebarContent"] { padding-left: .3rem; padding-right: .3rem; }
[data-testid="stSidebar"] [data-testid="stPageLink"], [data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] { width: 100%; }
.tk-brand-name { white-space: nowrap; }
[data-testid="stPopoverBody"] { max-width: min(820px, 92vw); }
[data-testid="stPopoverBody"]:has(.st-key-cr_preset) { min-width: min(780px, 92vw); }
[data-testid="stSidebarHeader"] { height: 2rem; padding: .5rem .75rem 0; margin: 0; }
[data-testid="stSidebarUserContent"] { padding: 0 .4rem 1rem; }
[data-testid="stSidebarUserContent"] [data-testid="stVerticalBlock"] { gap: .05rem; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p { font-size: .86rem; }

/* ---- page header: section / tool, title, one-line description */
.tk-snippet { max-width: 60rem; margin: 0 0 .2rem; }
.tk-crumb { font-size: .78rem; opacity: .62; margin: 0 0 .1rem; }
.tk-title { font-size: 1.45rem; line-height: 1.25; font-weight: 700; letter-spacing: -.015em; margin: 0 0 .15rem; padding: 0; color: TEXT; }
.tk-desc { font-size: .88rem; line-height: 1.45; opacity: .75; margin: 0; }

/* ---- input panel: st.container(key="deck...") */
[class*="st-key-deck"] { background: CARD; border: 1px solid BORDER; border-radius: .8rem; padding: .8rem 1rem .9rem;
    box-shadow: 0 1px 2px rgba(16, 24, 40, .04); }

/* ---- "what the report covers": a two-column list of names with one-line descriptions */
.tk-covers-title { font-size: .98rem; font-weight: 600; margin: .6rem 0 .5rem; }
.tk-links { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .8rem 2rem; max-width: 80rem; }
.tk-link-t { font-size: .9rem; font-weight: 600; line-height: 1.3; margin: 0 0 .1rem; }
.tk-link-d { font-size: .82rem; line-height: 1.45; opacity: .75; margin: 0; }
@media (max-width: 760px) { .tk-links { grid-template-columns: 1fr; } .tk-title { font-size: 1.6rem; } }

/* ---- status bar: one stacked bar, 2px gaps, legend with counts */
.tk-status { margin: .35rem 0 .25rem; }
.tk-status-label { font-size: .875rem; opacity: .75; margin: 0 0 .45rem; }
.tk-bar { display: flex; gap: 2px; height: 12px; }
.tk-bar span { display: block; min-width: 4px; height: 100%; }
.tk-bar span:first-child { border-radius: 4px 0 0 4px; }
.tk-bar span:last-child { border-radius: 0 4px 4px 0; }
.tk-bar span:only-child { border-radius: 4px; }
.tk-legend { display: flex; flex-wrap: wrap; gap: .35rem 1.5rem; margin: .6rem 0 0; font-size: .875rem; }
.tk-legend span { display: inline-flex; align-items: center; gap: .45rem; white-space: nowrap; }
.tk-legend i { width: 10px; height: 10px; border-radius: 2px; display: inline-block; }
.tk-legend b { font-weight: 600; }
.tk-legend .tk-zero { opacity: .5; }

/* ---- page audit: score and area meters */
.tk-score { display: grid; grid-template-columns: minmax(180px, 240px) 1fr; gap: 2.5rem; align-items: center;
            margin: .5rem 0 1rem; }
.tk-score-num { font-size: 4rem; line-height: 1; font-weight: 600; letter-spacing: -.03em; margin: 0; }
.tk-score-num span { font-size: 1.25rem; font-weight: 500; opacity: .6; letter-spacing: 0; margin-left: .2rem; }
.tk-score-grade { font-size: 1.05rem; font-weight: 600; margin: .35rem 0 .2rem; }
.tk-score-sub { font-size: .875rem; opacity: .75; margin: 0; line-height: 1.45; }
.tk-meters { display: grid; gap: .55rem; }
.tk-meter { display: grid; grid-template-columns: 11rem 1fr 4.5rem; gap: .75rem; align-items: center; font-size: .9rem; }
.tk-meter-track { height: 10px; border-radius: 5px; background: rgba(128, 128, 128, .18); overflow: hidden; }
.tk-meter-fill { height: 100%; border-radius: 5px; }
.tk-meter-val { text-align: right; font-variant-numeric: tabular-nums; opacity: .85; }
@media (max-width: 760px) { .tk-score { grid-template-columns: 1fr; gap: 1rem; } .tk-meter { grid-template-columns: 8rem 1fr 4rem; } }

/* ---- search result preview (an approximation, set in Arial like the real thing) */
.tk-serps { display: grid; grid-template-columns: 1.3fr 1fr; gap: 1rem; margin: .25rem 0 .5rem; }
.tk-serp { border: 1px solid BORDER; border-radius: .75rem; padding: .9rem 1.1rem; font-family: Arial, Helvetica, sans-serif; }
.tk-serp-label { font-family: inherit; font-size: .75rem; opacity: .6; margin: 0 0 .45rem; }
.tk-serp-crumb { font-size: 13px; color: #4d5156; margin: 0 0 .15rem; }
.tk-serp-title { font-size: 20px; line-height: 1.3; color: #1a0dab; margin: 0 0 .2rem; }
.tk-serp.mobile .tk-serp-title { font-size: 18px; }
.tk-serp-desc { font-size: 14px; line-height: 1.58; color: #4d5156; margin: 0; }
@media (max-width: 760px) { .tk-serps { grid-template-columns: 1fr; } }

/* ---- sidebar section names and tool links */
.tk-nav-group { font-size: .66rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; opacity: .5;
                margin: .55rem 0 .05rem .55rem; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] { border-radius: .45rem; padding: .05rem .5rem; min-height: 1.85rem; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover { background: rgba(255, 255, 255, .07); }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"],
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"].active { background: rgba(91, 140, 255, .22); }

/* ---- white cards on the light grey page: number cards, input panels, chart panels */
[data-testid="stMain"] [data-testid="stMetric"] { background: CARD; border: 1px solid BORDER; border-radius: .8rem;
    padding: .55rem .85rem .6rem; box-shadow: 0 1px 2px rgba(16, 24, 40, .04); }
[data-testid="stMain"] [data-testid="stMetricLabel"] p { font-size: .82rem; font-weight: 600; opacity: .75; }
[class*="st-key-card"] { background: CARD; border: 1px solid BORDER; border-radius: .8rem; padding: .75rem .9rem .8rem;
    box-shadow: 0 1px 2px rgba(16, 24, 40, .04); }
.tk-card-title { font-size: .9rem; font-weight: 600; margin: 0 0 .05rem; }
.tk-card-sub { font-size: .74rem; opacity: .62; margin: 0 0 .2rem; line-height: 1.35; }

/* ---- tabs: a clean underline bar */
[data-testid="stMain"] [data-baseweb="tab-list"] { gap: .25rem; border-bottom: 1px solid BORDER; }
[data-testid="stMain"] [data-baseweb="tab"] { padding: .45rem .7rem; }
[data-testid="stMain"] [data-baseweb="tab"] p { font-weight: 500; font-size: .92rem; }

/* ---- headline cards with a health ring (Crawl overview) */
.tk-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(128px, 1fr)); gap: .55rem; margin: 0; }
.tk-kpi { background: CARD; border: 1px solid BORDER; border-radius: .8rem; padding: .6rem .85rem;
          box-shadow: 0 1px 2px rgba(16, 24, 40, .04); display: flex; align-items: center; gap: .7rem; min-height: 4.6rem; }
.tk-kpi.wide { grid-column: span 2; }
@media (max-width: 760px) { .tk-kpi.wide { grid-column: span 1; } }
.tk-kpi-l { font-size: .74rem; font-weight: 600; opacity: .72; margin: 0 0 .1rem; }
.tk-kpi-v { font-size: 1.45rem; font-weight: 700; line-height: 1.1; letter-spacing: -.02em; margin: 0;
            font-variant-numeric: tabular-nums; }
.tk-kpi-s { font-size: .72rem; opacity: .68; margin: .15rem 0 0; }
.tk-kpi.bad .tk-kpi-v { color: #d03b3b; } .tk-kpi.warn .tk-kpi-v { color: #b7791f; } .tk-kpi.good .tk-kpi-v { color: #0b8a0b; }
.tk-ring { flex: none; width: 54px; height: 54px; border-radius: 50%; display: grid; place-items: center; }
.tk-ring span { width: 40px; height: 40px; border-radius: 50%; background: CARD; display: grid; place-items: center;
                font-size: .8rem; font-weight: 700; }

/* ---- small status labels */
.tk-chip { display: inline-block; font-size: .75rem; font-weight: 600; line-height: 1.5; padding: 0 .5rem; border-radius: 999px;
           white-space: nowrap; }
.tk-chip.good { background: #e3f4e3; color: #0b6e0b; } .tk-chip.warn { background: #fff1d6; color: #8a5a00; }
.tk-chip.bad { background: #fde4e4; color: #b42318; } .tk-chip.grey { background: #eceef3; color: #4b5563; }
.tk-chip.info { background: #e4edff; color: #1d4ed8; }

/* ---- live crawl activity */
.tk-feed { font-family: "IBM Plex Mono", ui-monospace, Menlo, Consolas, monospace; font-size: .8rem; margin: .4rem 0 0; }
.tk-feed div { display: grid; grid-template-columns: 3.4rem 1fr 4.2rem; gap: .6rem; align-items: center; padding: .22rem 0;
               border-bottom: 1px solid BORDER; }
.tk-feed div span:nth-child(2) { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tk-feed div span:last-child { text-align: right; opacity: .6; }

/* ---- URL Inspector */
.tk-insp-head { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; margin: 0 0 .35rem; }
.tk-insp-url { font-weight: 600; font-size: 1rem; word-break: break-all; }
.tk-kv { display: grid; grid-template-columns: 12rem 1fr; gap: .1rem 1rem; font-size: .88rem; max-width: 70rem;
         margin: 0; padding: 0; }
[data-testid="stMain"] [data-testid="stButtonGroup"] button { min-height: 1.9rem; padding: .15rem .6rem; }
[data-testid="stMain"] [data-testid="stButtonGroup"] button p { font-size: .82rem; }
.tk-kv dt { opacity: .65; padding: .28rem 0; border-bottom: 1px solid BORDER; }
.tk-kv dd { margin: 0; padding: .28rem 0; border-bottom: 1px solid BORDER; word-break: break-word; }
@media (max-width: 760px) { .tk-kv { grid-template-columns: 1fr; } .tk-kv dt { border: none; padding-bottom: 0; } }
</style>
"""

# Dashboard look (same family as the SEO Dashboard tool): solid active menu item, tinted cards with icon badges
DASH_CSS = """
<style>
/* ---- sidebar */
section[data-testid="stSidebar"] { width: 268px !important; min-width: 268px !important; }
[data-testid="stSidebarContent"] { padding-left: .55rem; padding-right: .55rem; }
.tk-brand { gap: .7rem; padding: .2rem .45rem .9rem; border-bottom: 1px solid rgba(255, 255, 255, .08); margin-bottom: .3rem; }
.tk-brand .tk-mark { width: 36px; height: 36px; border-radius: 10px; background: linear-gradient(135deg, #3b82f6, #2563eb);
                     box-shadow: 0 4px 14px rgba(37, 99, 235, .45); padding: 0 9px; }
.tk-brand-name { font-size: 1.12rem; font-weight: 800; color: #ffffff; letter-spacing: -.01em; }
.tk-brand-sub { font-size: .72rem; opacity: .65; color: #c7d2fe; }
.tk-nav-group { font-size: .66rem; font-weight: 700; letter-spacing: .1em; opacity: .48; margin: .95rem 0 .3rem .75rem; }
[data-testid="stSidebarUserContent"] [data-testid="stVerticalBlock"] { gap: .12rem; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] { padding: .42rem .75rem; min-height: 2.35rem; border-radius: .6rem;
    transition: background .15s; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p { font-size: .9rem; font-weight: 500; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover { background: rgba(255, 255, 255, .08); }
[data-testid="stSidebar"] .st-key-tk_nav_active [data-testid="stPageLink-NavLink"] {
    background: #2563eb; box-shadow: 0 6px 16px rgba(37, 99, 235, .38); }
[data-testid="stSidebar"] .st-key-tk_nav_active [data-testid="stPageLink-NavLink"] * { color: #ffffff !important; }
[data-testid="stSidebar"] .st-key-tk_nav_active [data-testid="stPageLink-NavLink"] p { font-weight: 600; }

/* ---- material icon inside our own HTML */
.ms { font-family: "Material Symbols Rounded"; font-weight: normal; font-style: normal; font-size: 22px; line-height: 1;
      letter-spacing: normal; text-transform: none; white-space: nowrap; direction: ltr;
      -webkit-font-feature-settings: "liga"; font-feature-settings: "liga"; -webkit-font-smoothing: antialiased; }

/* ---- tints shared by icon badges and cards */
.tint-blue   { --tb: #eef4ff; --tbd: #d9e6ff; --ti: #dbe7ff; --tc: #2563eb; }
.tint-purple { --tb: #f5f1ff; --tbd: #e6ddff; --ti: #ebe3ff; --tc: #7c3aed; }
.tint-green  { --tb: #ecfaf2; --tbd: #cdeedb; --ti: #d3f2e1; --tc: #15803d; }
.tint-orange { --tb: #fff5eb; --tbd: #fde0c2; --ti: #ffe6cc; --tc: #ea580c; }
.tint-red    { --tb: #fef1f1; --tbd: #f8d2d2; --ti: #fde0e0; --tc: #dc2626; }
.tint-teal   { --tb: #ecfbfa; --tbd: #c9efeb; --ti: #d2f4f0; --tc: #0d9488; }
.tint-pink   { --tb: #fdf0f7; --tbd: #f6d3e6; --ti: #fbdfee; --tc: #db2777; }
.tint-slate  { --tb: #ffffff; --tbd: #dde2ec; --ti: #eef1f7; --tc: #475569; }
.tk-ico { flex: none; width: 42px; height: 42px; border-radius: 12px; display: grid; place-items: center;
          background: var(--ti); color: var(--tc); }
.tk-ico .ms { font-size: 22px; }

/* ---- page header with an icon badge */
.tk-head { display: flex; align-items: center; gap: .85rem; margin: 0 0 .35rem; }
.tk-head .tk-ico { width: 48px; height: 48px; border-radius: 14px; }
.tk-head .tk-ico .ms { font-size: 26px; }
.tk-title { font-size: 1.6rem; font-weight: 800; letter-spacing: -.02em; }

/* ---- headline cards: tinted, with an icon badge */
.tk-kpi { background: var(--tb, CARD); border-color: var(--tbd, BORDER); align-items: flex-start; flex-direction: column;
          gap: .3rem; padding: .8rem .95rem .75rem; min-height: 6.4rem; border-radius: 1rem; }
.tk-kpi-top { display: flex; align-items: center; gap: .6rem; }
.tk-kpi .tk-ico { width: 38px; height: 38px; border-radius: 11px; }
.tk-kpi .tk-ico .ms { font-size: 20px; }
.tk-kpi-l { font-size: .8rem; font-weight: 600; opacity: .85; margin: 0; }
.tk-kpi-v { font-size: 1.7rem; font-weight: 800; }
.tk-kpi.health { flex-direction: row; align-items: center; }
.tk-kpi.health .tk-ring { width: 64px; height: 64px; }
.tk-kpi.health .tk-ring span { width: 48px; height: 48px; font-size: .95rem; }

/* ---- Streamlit number cards (every tool): the first four tinted like the dashboard */
[data-testid="stMain"] [data-testid="stMetric"] { border-radius: 1rem; padding: .75rem .95rem; min-height: 5.6rem; }
[data-testid="stMain"] [data-testid="stMetricValue"] { font-weight: 800; }
[data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(1) [data-testid="stMetric"] { background: #eef4ff; border-color: #d9e6ff; }
[data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) [data-testid="stMetric"] { background: #f5f1ff; border-color: #e6ddff; }
[data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(3) [data-testid="stMetric"] { background: #ecfaf2; border-color: #cdeedb; }
[data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(4) [data-testid="stMetric"] { background: #fff5eb; border-color: #fde0c2; }

/* ---- white panels: rounder and softer, like the dashboard */
[class*="st-key-card"], [class*="st-key-deck"] { border-radius: 1rem; box-shadow: 0 1px 3px rgba(16, 24, 40, .05); }
.tk-card-head { display: flex; align-items: center; gap: .6rem; margin: 0 0 .25rem; }
.tk-card-head .tk-ico { width: 34px; height: 34px; border-radius: 10px; }
.tk-card-head .tk-ico .ms { font-size: 19px; }
.tk-card-title { font-size: .98rem; font-weight: 700; }

/* ---- feature cards (what a tool covers) */
.tk-feats { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: .75rem; }
.tk-feat { background: CARD; border: 1px solid BORDER; border-radius: 1rem; padding: .9rem 1rem; display: flex; gap: .75rem;
           box-shadow: 0 1px 3px rgba(16, 24, 40, .05); }
.tk-feat .tk-ico { width: 40px; height: 40px; }
.tk-feat-t { font-size: .92rem; font-weight: 700; margin: .05rem 0 .2rem; }
.tk-feat-d { font-size: .8rem; line-height: 1.45; opacity: .72; margin: 0; }
.tk-covers-title { font-size: 1.05rem; font-weight: 700; margin: .5rem 0 .55rem; }

/* ---- home page tool lists */
[class*="st-key-card_home"] [data-testid="stPageLink-NavLink"] { padding: .3rem .5rem; border-radius: .55rem; }
[class*="st-key-card_home"] [data-testid="stPageLink-NavLink"]:hover { background: #eef4ff; }
[class*="st-key-card_home"] [data-testid="stPageLink-NavLink"] p { font-weight: 600; font-size: .9rem; }
.tk-tool-d { font-size: .76rem; opacity: .65; margin: -.35rem 0 .35rem 2.1rem; line-height: 1.35; }
</style>
"""

TINTS = ["blue", "purple", "green", "orange", "teal", "pink"]
_ICON = {}   # url_path -> material icon name, for the page headers

# icon for a feature card, chosen from words in its name
_FEAT_ICONS = [("sitemap", "account_tree"), ("inventory", "list_alt"), ("section", "folder"), ("problem", "report"),
               ("issue", "report"), ("overview", "dashboard"), ("inspector", "manage_search"), ("tab", "table_view"),
               ("link", "link"), ("redirect", "alt_route"), ("canonical", "content_copy"), ("hreflang", "translate"),
               ("score", "speed"), ("structure", "account_tree"), ("duplicate", "file_copy"), ("image", "image"),
               ("security", "shield"), ("schema", "data_object"), ("keyword", "key"), ("content", "article"),
               ("readab", "menu_book"), ("competitor", "leaderboard"), ("brief", "description"), ("robots", "smart_toy"),
               ("ai", "smart_toy"), ("crawl", "travel_explore"), ("page", "description"), ("on-page", "fact_check"),
               ("url", "link"), ("status", "check_circle"), ("index", "visibility"), ("trend", "trending_up"),
               ("change", "compare_arrows"), ("report", "summarize"), ("excel", "table_chart"), ("download", "download"),
               ("backlink", "add_link"), ("quality", "verified"), ("search", "search"), ("extract", "data_array"),
               ("staging", "difference"), ("mobile", "smartphone"), ("phrase", "format_quote"), ("question", "help")]


def icon_for(text: str) -> str:
    low = text.lower()
    for word, icon in _FEAT_ICONS:
        if word in low:
            return icon
    return "check_circle"


def ico(icon: str, tint: str = "blue") -> str:
    return f'<div class="tk-ico tint-{tint}"><span class="ms">{esc(icon)}</span></div>'


MARK = '<div class="tk-mark" aria-hidden="true"><span></span><span></span><span></span></div>'


def palette() -> dict:
    """Colours for the custom parts, taken from .streamlit/config.toml so one change there restyles everything."""
    primary = st.get_option("theme.primaryColor")
    if primary:
        return {
            "PRIMARY": primary,
            "PANEL": st.get_option("theme.secondaryBackgroundColor") or "#f3f4f9",
            "BORDER": st.get_option("theme.borderColor") or "#d8dbe8",
            "CARD": "#ffffff",
            "TEXT": st.get_option("theme.textColor") or "#1f2937",
        }
    # The theme file is missing: use values that stay readable on a light or a dark page
    return {"PRIMARY": "#4f6bed", "PANEL": "rgba(128, 128, 128, .08)", "BORDER": "rgba(128, 128, 128, .28)",
            "CARD": "rgba(128, 128, 128, .05)", "TEXT": "inherit"}


def esc(text) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


# --------------------------------------------------------------------------
# Frame: CSS, sidebar brand and tool links (called once from the main file)
# --------------------------------------------------------------------------
_TOPBAR = {"box": None}     # the row of settings buttons at the top right of every tool (made by frame())
_CRUMB = {}                 # url_path -> section name, for the breadcrumb


def frame(groups: dict, current=None):
    """CSS, the brand and the tool links. groups = {"Section name": [st.Page, ...], ...}
    current  the page being shown (from st.navigation), so its menu item can be highlighted"""
    css = CSS + DASH_CSS
    for token, value in palette().items():
        css = css.replace(token, value)
    st.html(css)
    active = str(getattr(current, "url_path", "") or "") if current is not None else None
    with st.sidebar:
        st.html(
            f'<div class="tk-brand">{MARK}<div><div class="tk-brand-name">{esc(APP_NAME)}</div>'
            '<div class="tk-brand-sub">Technical SEO workspace</div></div></div>'
        )
        for name, pages in groups.items():
            if name:
                st.html(f'<p class="tk-nav-group">{esc(name)}</p>')
            for pg in pages:
                path = str(getattr(pg, "url_path", "") or "")
                if active is not None and path == active:
                    with st.container(key="tk_nav_active"):
                        st.page_link(pg)
                else:
                    st.page_link(pg)
                _CRUMB[path] = name or "Workspace"
                icon = str(getattr(pg, "icon", "") or "")
                _ICON[path] = icon.replace(":material/", "").strip(":") if icon.startswith(":material/") else "dashboard"
    _TOPBAR["box"] = st.container(horizontal=True, horizontal_alignment="right", key="tk_topbar", gap="small")
    branding_settings()


def topbar():
    """The settings row at the top right (falls back to the page itself when frame() was not called)."""
    return _TOPBAR["box"] if _TOPBAR["box"] is not None else st.container()


def branding_settings():
    """Report branding, in a button at the top right of every tool (called from frame()).

    The values are kept under brand_saved as well as in the widgets: Streamlit drops a widget's value in
    some runs (for example while switching tools), and the branding must survive that."""
    state = st.session_state
    defaults = report.brand_defaults()
    saved = state.setdefault("brand_saved", {"agency": defaults["agency"], "client": "", "logo": b"", "logo_name": ""})

    def keep_text(field):
        saved[field] = (state.get(f"brand_{field}") or "").strip()

    def keep_logo():
        f = state.get("brand_logo")
        saved["logo"], saved["logo_name"] = (f.getvalue(), f.name) if f is not None else (b"", "")

    def drop_logo():
        saved["logo"], saved["logo_name"] = b"", ""

    with topbar():
        with st.popover("Report branding", icon=":material/palette:"):
            st.text_input("Agency name", value=saved["agency"], key="brand_agency", on_change=keep_text, args=("agency",),
                          help="Shown in the header of every Word report. Set a permanent default in seo_report.py.")
            st.text_input("Client name", value=saved["client"], key="brand_client", on_change=keep_text, args=("client",),
                          help="Shown as 'Prepared for ...' on every Word report.")
            st.file_uploader("Logo (PNG or JPG)", type=["png", "jpg", "jpeg"], key="brand_logo", on_change=keep_logo,
                             help="For a permanent logo, save it as report_logo.png in the tool's folder.")
            if saved["logo"] and state.get("brand_logo") is None:
                st.caption(f"Logo in use: {saved['logo_name']}")
                st.button("Remove logo", key="brand_logo_remove", on_click=drop_logo)
            elif not saved["logo"] and defaults["logo"]:
                st.caption("Using report_logo.png from the tool's folder.")


def branding() -> dict:
    """The branding for Word reports: what was entered under Report branding, or the defaults in seo_report.py."""
    defaults = report.brand_defaults()
    saved = st.session_state.get("brand_saved")
    if not saved:
        return defaults
    return {"agency": saved["agency"], "client": saved["client"], "logo": saved["logo"] or defaults["logo"]}


def crawl_settings(default_max: int = 1000, limit: int = 20_000, show_max: bool = True) -> dict:
    """The sidebar settings every tool shares. Returns them as a dict."""
    with topbar(), st.popover("Crawl settings", icon=":material/tune:"):
        st.markdown("**Crawl settings**")
        ua_name = st.selectbox(
            "Crawl as", list(core.USER_AGENTS),
            help="The User-Agent sent with each request. If a site answers 403 to the tool default, try Chrome. "
                 "Many sites block requests that only claim to be Googlebot, so use those to compare, not as a fix.",
        )
        max_urls = st.number_input("Most URLs to check", 10, limit, default_max, step=100) if show_max else default_max
        workers = st.slider("Requests at the same time", 1, 20, 10,
                            help="Higher is faster, but some sites block many requests at once.")
        timeout = st.slider("Wait per page (seconds)", 5, 60, 15)
        delay = st.number_input("Pause per request (sec)", 0.0, 5.0, 0.0, step=0.1,
                                help="Add a pause before each request for slow or sensitive servers.")
        with st.expander("Advanced: headers and login"):
            header_text = st.text_area(
                "Extra request headers", key="adv_headers", height=90,
                placeholder="Accept-Language: hi-IN\nCookie: consent=yes",
                help="One per line as Name: value. Use Accept-Language to see a language version, or a cookie "
                     "to get past a consent or region page.")
            user = st.text_input("Site login: user name", key="adv_user",
                                 help="For sites behind a browser login box (HTTP authentication), such as many "
                                      "staging sites. Not for login forms on a page.")
            password = st.text_input("Site login: password", key="adv_password", type="password")
    token = core.ROBOTS_TOKENS.get(ua_name, core.ROBOTS_AGENT)
    return {"ua_name": ua_name, "user_agent": core.USER_AGENTS[ua_name], "max_urls": int(max_urls),
            "workers": workers, "timeout": timeout, "delay": delay, "headers": core.parse_headers(header_text),
            "auth": (user.strip(), password) if user.strip() else None, "robots_agent": token,
            "robots_label": ua_name if ua_name in core.ROBOTS_TOKENS else "Googlebot"}


def session(settings: dict, pool: int = None):
    """A session with the sidebar settings: User-Agent, extra headers and site login."""
    return core.make_session(pool or settings["workers"], settings["user_agent"], settings.get("headers"),
                             settings.get("auth"))


def robots(settings: dict):
    """robots.txt rules read as the chosen crawler reads them (Googlebot unless Bingbot or an AI crawler is chosen)."""
    return core.RobotsCache(settings.get("robots_agent", core.ROBOTS_AGENT))


def page_header(slug: str, title: str, description: str):
    section = _CRUMB.get(slug, "")
    crumb = f"{esc(section)} / {esc(title)}" if section else esc(title)
    icon = _ICON.get(slug) or "dashboard"
    st.html(
        f'<div class="tk-head">{ico(icon, "blue")}<div class="tk-snippet"><p class="tk-crumb">{crumb}</p>'
        f'<h1 class="tk-title">{esc(title)}</h1><p class="tk-desc">{esc(description)}</p></div></div>'
    )


def covers(title: str, items: list):
    """Empty state: what the report will contain, as feature cards. items = [(name, one-line description), ...]"""
    feats = "".join(
        f'<div class="tk-feat">{ico(icon_for(name + " " + text if icon_for(name) == "check_circle" else name), TINTS[i % len(TINTS)])}'
        f'<div><p class="tk-feat-t">{esc(name)}</p><p class="tk-feat-d">{esc(text)}</p></div></div>'
        for i, (name, text) in enumerate(items)
    )
    st.html(f'<p class="tk-covers-title">{esc(title)}</p><div class="tk-feats">{feats}</div>')


def cards(numbers: dict):
    cols = st.columns(len(numbers))
    for col, (label, value) in zip(cols, numbers.items()):
        col.metric(label, f"{value:,}" if isinstance(value, int) else value)


def status_bar(parts: dict, colors: dict = None, label: str = None):
    """One stacked bar of parts that add up to a whole. Counts are in the legend, so colour is never alone."""
    colors = colors or STATUS_COLORS
    total = sum(parts.values())
    if not total:
        return
    label = label or f"How the {total:,} URLs answered on the first request"
    shown = {k: v for k, v in parts.items() if v > 0}
    bar = "".join(
        f'<span style="flex: {v} 1 0; background: {colors[k]}" title="{esc(k)}: {v:,} ({100 * v / total:.1f}%)"></span>'
        for k, v in shown.items()
    )
    legend = "".join(
        f'<span class="{"" if v else "tk-zero"}"><i style="background: {colors[k]}"></i>{esc(k)} <b>{v:,}</b></span>'
        for k, v in parts.items() if v or k != "Other"
    )
    summary = ", ".join(f"{k} {v}" for k, v in parts.items() if v)
    st.html(
        f'<div class="tk-status"><p class="tk-status-label">{esc(label)}</p>'
        f'<div class="tk-bar" role="img" aria-label="{esc(summary)}">{bar}</div><div class="tk-legend">{legend}</div></div>'
    )


# --------------------------------------------------------------------------
# Running a check with a progress bar
# --------------------------------------------------------------------------
def progress(what: str):
    """A progress bar. Returns (on_progress(n, total), done())."""
    bar = st.progress(0.0, text="Starting...")
    started = time.time()

    def on_progress(n, total):
        if not total:
            return
        eta = (time.time() - started) / max(n, 1) * (total - n)
        bar.progress(min(n / total, 1.0), text=f"{what}: {n:,} of {total:,}, about {int(eta // 60)}m {int(eta % 60)}s left")

    return on_progress, bar.empty


def run_checks(urls: list, settings: dict, results: dict, robots=None, opts=None, session=None, toast=True):
    on_progress, done = progress("URLs checked")
    if session is None:
        session = core.make_session(settings["workers"], settings["user_agent"], settings.get("headers"),
                                    settings.get("auth"))
    core.run_audit(urls, settings["workers"], settings["timeout"], settings["delay"], settings["user_agent"],
                   results, on_progress, robots if robots is not None else core.RobotsCache(settings.get("robots_agent", core.ROBOTS_AGENT)),
                   opts, session)
    done()
    if toast:
        st.toast("Check complete", icon="✅")


def run_target_checks(rows: list, settings: dict, robots, session):
    """Canonical targets and hreflang alternates for the rows just checked."""
    on_progress, done = progress("Canonical and hreflang targets checked")
    checks.validate_targets(session, rows, robots, settings, on_progress)
    done()


def run_link_checks(rows: list, links: list, settings: dict, session, check_external: bool) -> pd.DataFrame:
    on_progress, done = progress("Link targets checked")
    df = crawl.check_links(session, links, rows, settings, check_external, on_progress)
    done()
    return df


def run_image_checks(rows: list, settings: dict, session) -> pd.DataFrame:
    on_progress, done = progress("Images checked")
    df = crawl.check_images(session, rows, settings, on_progress)
    done()
    return df


def links_from_rows(rows: list) -> list:
    """The links found on checked pages, as (source, link, anchor, nofollow, internal). Frees the page copies."""
    out = []
    for r in rows:
        x = r["_x"]
        source = r["Final URL"] or r["URL"]
        site = core.host_key(source)
        for url, anchor, nofollow in x.pop("links", []):
            out.append((source, url, anchor, nofollow, core.host_key(url) == site))
    return out


MOBILE_CHOICES = {"Off": "", "As Chrome browsers": "chrome", "As Googlebot": "googlebot"}


def page_opts(score: bool, mobile: str, settings: dict, robots) -> dict:
    """Page-check options for the on-page score and the smartphone vs desktop comparison."""
    return page.row_hook(score, mobile, settings, robots)


def overview_cols(base: list, extras: dict) -> list:
    cols = core.overview_with_score(base, extras.get("score", False))
    if extras.get("mobile"):
        at = cols.index("Severity") if "Severity" in cols else len(cols)
        cols = cols[:at] + ["Mobile Match"] + cols[at:]
    return cols


def score_section(df: pd.DataFrame, site: str = "", limit: int = 25) -> dict:
    """Report section listing the pages with the lowest on-page score."""
    if "On-page Score" not in df.columns:
        return {}
    scored = df[df["On-page Score"].notna()].sort_values("On-page Score").head(limit)
    if scored.empty:
        return {}
    average = core.headline_numbers(df).get("Average on-page score")
    intro = ((f"The average score of the pages that answered 200 is {average} out of 100. " if average is not None else "")
             + "Each score comes from the same checks as the Page audit tool, without the link checks. "
               "Run a Page audit on a page for its full list of fixes.")
    return {"title": "Pages with the lowest on-page score", "intro": intro,
            "header": ["Page", "Score", "Grade", "Weakest area"],
            "rows": [[report.url_label(r["URL"], site), str(int(r["On-page Score"])), r["Grade"], r["Weakest Area"]]
                     for r in scored.to_dict("records")]}


def run_info(settings: dict) -> dict:
    info = {"Crawled as": settings["ua_name"], "Robots.txt read as": settings.get("robots_label", "Googlebot"),
            "Run started (server time)": datetime.now().strftime("%Y-%m-%d %H:%M")}
    if settings.get("headers"):
        info["Extra headers"] = ", ".join(k for k in settings["headers"] if k.lower() != "cookie") + \
            (" and a cookie" if any(k.lower() == "cookie" for k in settings["headers"]) else "")
    if settings.get("auth"):
        info["Site login"] = "Used"
    return info


def results_table(prefix: str, groups: dict = None, make_extra=None) -> pd.DataFrame:
    """Builds the results table once per run (or once per size, for a run that was stopped early).

    make_extra  optional function(rows) that returns the `extra` argument for core.finalize();
                it is only called when the table really has to be rebuilt
    """
    state = st.session_state
    results = state[f"{prefix}_results"]
    key = (state.get(f"{prefix}_run_id"), len(results))
    cached = state.get(f"{prefix}_final")
    if cached and cached[0] == key:
        return cached[1]
    rows = [results[i] for i in sorted(results)]
    df = core.finalize(rows, groups, make_extra(rows) if make_extra else None)
    state[f"{prefix}_final"] = (key, df)
    return df


# --------------------------------------------------------------------------
# Downloads and issue picking
# --------------------------------------------------------------------------
def download(col, label, build, file_name, mime, key, signature, heavy=False):
    """Download button whose file is only built when it is asked for.

    Streamlit 1.52+ builds the file when the button is clicked. Older versions cannot do
    that, so a heavy file (Excel) gets a "Prepare" button first and a light one (CSV) is
    built straight away.
    """
    # on_click="ignore": downloading must not re-run the page (keeps the other button usable)
    try:
        col.download_button(label, build, file_name, mime, key=f"{key}_on_click", on_click="ignore")
        return
    except Exception:
        pass
    if not heavy:
        col.download_button(label, build(), file_name, mime, key=f"{key}_now", on_click="ignore")
        return
    ready = st.session_state.get(f"{key}_ready")
    if ready and ready[0] == signature:
        col.download_button(label, ready[1], file_name, mime, key=f"{key}_file", on_click="ignore")
    elif col.button(label.replace("Download", "Prepare"), key=f"{key}_prepare"):
        # no st.rerun() here: on older Streamlit versions a rerun sends the visitor back to the first tab
        with st.spinner("Building the file..."):
            data = build()
        st.session_state[f"{key}_ready"] = (signature, data)
        col.download_button(label, data, file_name, mime, key=f"{key}_file_now", on_click="ignore")


def pick_issue(summary: pd.DataFrame, key: str, hint: str, percent_col: str = None, name_col: str = "Issue"):
    """Shows an issue table where one row can be ticked. Returns (severity, issue) or None."""
    st.caption(hint)
    shown = summary.assign(Severity=summary["Severity"].map(core.SEV_ICON))
    config = {percent_col: st.column_config.NumberColumn(format="%.1f%%")} if percent_col else None
    event = st.dataframe(
        shown, width="stretch", hide_index=True, height=min(38 + 35 * len(shown), 318),
        on_select="rerun", selection_mode="single-row", key=key, column_config=config,
    )
    rows = event.selection.rows if event and event.selection else []
    if rows and rows[0] < len(summary):
        return summary.iloc[rows[0]]["Severity"], summary.iloc[rows[0]][name_col]
    return None


# --------------------------------------------------------------------------
# Results of a page check (same for every tool)
# --------------------------------------------------------------------------
def render_results(df: pd.DataFrame, prefix: str, groups: dict, overview_cols: list, info: dict,
                   file_stem: str, title: str, extra_sheets: list = None, site: str = "", report_sections=None):
    """Cards, status bar, issue summary, views by group, and the downloads.

    report_sections  optional function returning extra sections for the Word report (see seo_report.build_report)
    """
    state = st.session_state
    run_id = state.get(f"{prefix}_run_id")
    total = state.get(f"{prefix}_total", len(df))
    if len(df) < total:
        st.warning(f"Partial results: {len(df):,} of {total:,} URLs were checked before the run stopped.")

    cards(core.headline_numbers(df))
    status_bar(core.status_split(df))
    sections_view(df, prefix, run_id)

    # ---- Issue summary (tick a row to filter the results)
    summary = core.issue_summary(df)
    picked = None
    st.subheader("Issues found")
    if summary.empty:
        st.success("No issues found in these URLs.")
    else:
        picked = pick_issue(summary, f"{prefix}_issue_{run_id}", "Tick an issue to show only the URLs that have it.", "% of URLs")

    # ---- Results
    st.subheader("Results by URL")
    views = ["Overview"] + list(groups) + ["All data"]
    view_name = st.segmented_control("View", views, default="Overview", key=f"{prefix}_view_{run_id}") or "Overview"
    sev_counts = df["Severity"].value_counts()
    n_crit, n_warn = int(sev_counts.get(core.CRITICAL, 0)), int(sev_counts.get(core.WARNING, 0))
    show_labels = {
        "all": f"All URLs ({len(df):,})",
        "critical": f"Critical ({n_crit:,})",
        "warning": f"Critical + Warning ({n_crit + n_warn:,})",
        "any": f"Any issue ({int((df['Issue Count'] > 0).sum()):,})",
    }
    show = st.radio("Show", list(show_labels), format_func=show_labels.get, horizontal=True, key=f"{prefix}_show_{run_id}")

    view = df
    if picked:
        view = view[view["_issues"].map(lambda items: picked in items)]
        st.info(f"Filtered to **{picked[1]}**, {len(view):,} URL(s). Untick the issue above to clear.")
    if show == "critical":
        view = view[view["Severity"] == core.CRITICAL]
    elif show == "warning":
        view = view[view["Severity"].isin([core.CRITICAL, core.WARNING])]
    elif show == "any":
        view = view[view["Issue Count"] > 0]

    extra_mask, _ = flt.panel(df, f"{prefix}_rf_{run_id}", columns=False)
    if not extra_mask.all():
        view = view[extra_mask.loc[view.index]]

    all_cols = core.all_cols(groups)
    if view_name == "Overview":
        cols = overview_cols
    elif view_name == "All data":
        cols = all_cols
    else:
        cols = ["URL"] + groups[view_name]
    table = view[cols]
    if "Severity" in cols:
        table = table.assign(Severity=table["Severity"].map(core.SEV_ICON))
    st.dataframe(
        table, width="stretch", height=520, hide_index=True,
        column_config={
            "URL": st.column_config.LinkColumn("URL", pinned=True, width="medium"),
            "Final URL": st.column_config.LinkColumn("Final URL"),
            "Canonical URL": st.column_config.LinkColumn("Canonical URL"),
            "Sitemap File": st.column_config.LinkColumn("Sitemap File"),
            "On-page Score": st.column_config.ProgressColumn("On-page Score", min_value=0, max_value=100, format="%d"),
        },
    )
    if "On-page Score" in cols:
        st.caption("The on-page score uses the same checks as the Page audit tool, without the link checks. "
                   "Run a Page audit on one page for its full list of fixes.")
    robots_as = (state.get(f"{prefix}_info") or {}).get("Robots.txt read as", "Googlebot")
    st.caption(
        f"For a URL that redirects, the on-page data is from the final page. Robots.txt is read as {robots_as} reads it. "
        "Response time is measured from this server, so use it to compare URLs with each other."
    )

    # ---- Downloads (follow the filters above, always include every column)
    export = core.visible(view).reset_index(drop=True)
    info = dict(info)
    if picked:
        info["Filter"] = picked[1]
    elif show != "all":
        info["Filter"] = show_labels[show].rsplit(" (", 1)[0]
    if not extra_mask.all():
        info["Filter"] = (info.get("Filter", "") + "; " if info.get("Filter") else "") + "Filters and columns panel"
    view_summary = core.issue_summary(view)
    signature = (run_id, picked, show, len(export), int(export.index.size), hash(tuple(view.index[:5000])))
    row = st.container(horizontal=True)
    download(row, "⬇ Download CSV", lambda: core.to_csv_bytes(export, all_cols), f"{file_stem}.csv", "text/csv",
             f"{prefix}_csv", signature)
    download(row, "⬇ Download Excel",
             lambda: core.to_excel_bytes(export, view_summary, info, groups, title, extra_sheets),
             f"{file_stem}.xlsx", core.XLSX_MIME, f"{prefix}_xlsx", signature, heavy=True)

    # These two always cover the whole run, whatever the filters above
    full_info = dict(state.get(f"{prefix}_info", {}))
    brand = branding()

    rules = state.get(f"{prefix}_section_rules", "")

    def build_word():
        sections = list(report_sections() if report_sections else [])
        by_section = section_report(df, rules)
        if by_section:
            sections.insert(0, by_section)
        scores = score_section(df, site)
        if scores:
            sections.insert(0, scores)
        return report.build_report(title, site, full_info, df, sections or None, brand=brand)
    download(row, "⬇ Download client report (Word)", build_word,
             f"{file_stem}-report.docx", DOCX_MIME, f"{prefix}_docx", (run_id, rules), heavy=True)

    # XML sitemap, with the options chosen below (read first, so the button uses them)
    sm_filtered = state.get(f"{prefix}_sm_filtered", False)
    sm_lastmod = state.get(f"{prefix}_sm_lastmod", True)
    sm_images = state.get(f"{prefix}_sm_images", False)
    source = view if sm_filtered else df
    n_index = len(checks.sitemap_urls(source, False, False))
    if n_index:
        big = n_index > core.SITEMAP_URL_LIMIT
        download(row, f"⬇ Download XML sitemap ({n_index:,} indexable URLs)",
                 lambda: checks.sitemap_xml(source, sm_lastmod, sm_images)[0],
                 "sitemaps.zip" if big else "sitemap.xml", "application/zip" if big else "application/xml",
                 f"{prefix}_sitemap", (run_id, sm_filtered, sm_lastmod, sm_images, signature), heavy=True)
    st.caption("The Excel and CSV files follow the filters above. The client report always covers the whole run. "
               "The sitemap lists only URLs that answered 200 and are indexable.")
    if n_index or len(checks.sitemap_urls(df, False, False)):
        with st.expander("XML sitemap options"):
            st.checkbox("Only the URLs that match the filters above", key=f"{prefix}_sm_filtered")
            st.checkbox("Add lastmod (each page's updated or published date, or the sitemap's lastmod)", value=True,
                        key=f"{prefix}_sm_lastmod",
                        help="Google uses lastmod only when it matches real changes to the page. Leave it out "
                             "if the dates on the site are not reliable.")
            st.checkbox("Add images (image sitemap)", key=f"{prefix}_sm_images",
                        help="Lists the images found on each page, so Google can find images it might miss.")


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


# --------------------------------------------------------------------------
# Results by section (segments)
# --------------------------------------------------------------------------
def parse_section_rules(text: str) -> list:
    """'Name = text the URL contains' lines -> [(name, [texts]), ...]. Several texts: separate with commas."""
    out = []
    for line in (text or "").splitlines():
        if "=" in line:
            name, pats = line.split("=", 1)
            pats = [p.strip().lower() for p in pats.split(",") if p.strip()]
            if name.strip() and pats:
                out.append((name.strip(), pats))
    return out


def section_labels(df: pd.DataFrame, rules_text: str = "") -> list:
    """The section of every row: your own rules, else the sitemap's sections, else the first folder of the URL."""
    rules = parse_section_rules(rules_text)
    if rules:
        out = []
        for url in df["URL"]:
            low = str(url).lower()
            out.append(next((name for name, pats in rules if any(p in low for p in pats)), "Other"))
        return out
    if "Section" in df.columns and df["Section"].astype(str).str.len().any():
        return df["Section"].astype(str).replace("", "Not in the sitemap").tolist()
    paths = []
    for url in df["URL"]:
        try:
            paths.append(urlsplit(str(url)).path or "/")
        except ValueError:
            paths.append(None)
    return core._sections(paths)


def section_table(df: pd.DataFrame, rules_text: str = "") -> pd.DataFrame:
    work = df.assign(_section=section_labels(df, rules_text))
    rows = []
    for name, g in work.groupby("_section", sort=False):
        counts = {}
        for items in g["_issues"]:
            for sev, issue in set(items):
                if sev in (core.CRITICAL, core.WARNING):
                    counts[issue] = counts.get(issue, 0) + 1
        top = max(counts.items(), key=lambda kv: kv[1]) if counts else None
        rec = {"Section": name, "URLs": len(g), "Indexable": int((g["Indexable"] == "Yes").sum()),
               "With critical issues": int((g["Severity"] == core.CRITICAL).sum()),
               "With warnings": int((g["Severity"] == core.WARNING).sum())}
        if "On-page Score" in g.columns:
            sc = g["On-page Score"].dropna()
            rec["Average score"] = int(round(float(sc.mean()))) if len(sc) else None
        rec["Most common problem"] = f"{top[0]} ({top[1]})" if top else ""
        rows.append(rec)
    out = pd.DataFrame(rows).sort_values("URLs", ascending=False).reset_index(drop=True)
    if "Average score" in out.columns:
        out["Average score"] = pd.array(out["Average score"].tolist(), dtype="Int64")
    return out


def sections_view(df: pd.DataFrame, prefix: str, run_id):
    rules_key = f"{prefix}_section_rules"
    table = section_table(df, st.session_state.get(rules_key, ""))
    with st.expander(f"Results by section ({len(table)} section{'s' if len(table) != 1 else ''})"):
        st.dataframe(table, width="stretch", hide_index=True, height=table_height(len(table), 380),
                     column_config={"Average score": st.column_config.ProgressColumn(
                         "Average score", min_value=0, max_value=100, format="%d")} if "Average score" in table.columns else None)
        st.text_area("Your own sections (optional)", key=rules_key, height=90,
                     placeholder="Blog = /blog/\nProducts = /product/, /shop/\nLocations = /delhi, /noida",
                     help="One per line: a name, an equals sign, then the text the URLs contain. A URL goes to the "
                          "first section it matches; the rest go to Other. The client report uses these sections too.")
        st.caption("Sections come from the first folder of each URL" +
                   (" (or the sitemap's sections)" if "Section" in df.columns else "") + " unless you add your own.")


def section_report(df: pd.DataFrame, rules_text: str = "") -> dict:
    table = section_table(df, rules_text)
    if len(table) < 2:
        return {}
    cols = [c for c in table.columns]
    return {"title": "Results by section", "intro": "The same results grouped by part of the site, so each team "
            "or template owner can see their share of the work.",
            "header": cols, "rows": [["" if pd.isna(v) else str(v) for v in r] for r in table.values.tolist()]}


# --------------------------------------------------------------------------
# Image check results
# --------------------------------------------------------------------------
def images_view(img_df: pd.DataFrame, prefix: str, file_stem: str, info: dict):
    if img_df is None or img_df.empty:
        st.info("No images were found on the checked pages.")
        return
    cards(crawl.image_summary(img_df))
    problem = img_df["Result"] != "OK"
    labels = {"problems": f"Broken or large ({int(problem.sum()):,})", "all": f"All images ({len(img_df):,})"}
    show = st.radio("Show", list(labels), format_func=labels.get, horizontal=True, key=f"{prefix}_img_show")
    view = core.visible(img_df[problem] if show == "problems" else img_df)
    st.dataframe(view, width="stretch", hide_index=True, height=table_height(len(view), 460),
                 column_config={"Image": st.column_config.LinkColumn("Image", pinned=True, width="medium"),
                                "Example Page": st.column_config.LinkColumn("Example Page"),
                                "Size (KB)": st.column_config.NumberColumn(format="%.1f")})
    st.caption(f"Large means over {crawl.IMAGE_MAX_KB} KB as served. WebP and AVIF are usually much smaller than "
               "JPEG and PNG at the same quality. Sizes come from the server; images loaded by JavaScript or set as "
               "CSS backgrounds are not seen.")
    row = st.container(horizontal=True)
    download(row, "⬇ Download images (CSV)", lambda: core.to_csv_bytes(core.visible(img_df)), f"{file_stem}-images.csv",
             "text/csv", f"{prefix}_img_csv", len(img_df))
    download(row, "⬇ Download images (Excel)",
             lambda: checks.simple_excel("Image check", info, crawl.image_summary(img_df),
                                         [("Broken or large", core.visible(img_df[problem])),
                                          ("All images", core.visible(img_df))]),
             f"{file_stem}-images.xlsx", core.XLSX_MIME, f"{prefix}_img_xlsx", len(img_df), heavy=True)


def image_section(img_df: pd.DataFrame, limit: int = 40) -> dict:
    if img_df is None or img_df.empty:
        return {}
    bad = img_df[img_df["Result"] != "OK"].head(limit)
    if bad.empty:
        return {}
    return {"title": "Broken and large images",
            "intro": f"Images that do not load, or are over {crawl.IMAGE_MAX_KB} KB. Showing up to {limit}; the full "
                     "list is in the images download. Compress large images and serve them as WebP or AVIF.",
            "header": ["Image", "Result", "Size (KB)", "Pages using it", "Example page"],
            "rows": [[report.url_label(r["Image"], r["Example Page"]), r["Result"], "" if pd.isna(r["Size (KB)"]) else f"{r['Size (KB)']:g}",
                      str(r["Pages Using It"]), report.url_label(r["Example Page"])] for r in bad.to_dict("records")]}


def level_color(pct: float) -> str:
    return GOOD if pct >= 80 else (WARN if pct >= 50 else BAD)


def check_counts(counts: dict) -> str:
    """'27 checks passed, 3 need attention, 8 failed' with the right singular and plural."""
    passed, warn, fail = counts.get("Pass", 0), counts.get("Warning", 0), counts.get("Fail", 0)
    return (f"{passed} check{'' if passed == 1 else 's'} passed, {warn} need{'s' if warn == 1 else ''} attention, "
            f"{fail} failed")


def score_block(score: int, grade: str, counts: dict, areas: pd.DataFrame, blocked: bool, loaded: bool = True):
    """The page score as a large number, with one meter per area. Every meter shows its points as text."""
    meters = "".join(
        f'<div class="tk-meter"><span>{esc(a)}</span><div class="tk-meter-track" role="img" '
        f'aria-label="{esc(a)}: {pts:g} of {out:g} points"><div class="tk-meter-fill" '
        f'style="width: {pct}%; background: {level_color(pct)}"></div></div>'
        f'<span class="tk-meter-val">{pts:g} / {out:g}</span></div>'
        for a, pts, out, pct in zip(areas["Area"], areas["Points"], areas["Out Of"], areas["Score (%)"])
    )
    words = {"A": "Strong", "B": "Good", "C": "Needs work", "D": "Weak", "F": "Poor"}
    sub = check_counts(counts) + "."
    if not loaded:
        sub += " The page did not load."
    elif blocked:
        sub += " A blocker caps the score."
    st.html(
        f'<div class="tk-score"><div><p class="tk-score-num">{score}<span>/ 100</span></p>'
        f'<p class="tk-score-grade">Grade {esc(grade)}, {words.get(grade, "")}</p><p class="tk-score-sub">{esc(sub)}</p></div>'
        f'<div class="tk-meters">{meters}</div></div>'
    )


def serp_block(prev: dict):
    cards = "".join(
        f'<div class="tk-serp {kind}"><p class="tk-serp-label">{label}</p><p class="tk-serp-crumb">{esc(prev["breadcrumb"])}</p>'
        f'<p class="tk-serp-title">{esc(prev[kind + "_title"])}</p><p class="tk-serp-desc">{esc(prev[kind + "_desc"])}</p></div>'
        for kind, label in (("desktop", "Desktop"), ("mobile", "Mobile"))
    )
    st.html(f'<div class="tk-serps">{cards}</div>')


def table_height(n: int, most: int = 420) -> int:
    return min(38 + 35 * max(n, 1), most)


def content_view(read: dict, content: dict, headings: list, empty_headings: str = "The page has no headings (H1 to H6)."):
    """Readability, content numbers, top words and phrases, and the heading outline (Page audit, Content check)."""
    st.markdown("**Readability**")
    if read.get("Reading ease") is not None:
        cards({f"Reading ease ({read['Level'].lower()})": f"{read['Reading ease']:g}",
               "Words per sentence": f"{read['Average words per sentence']:g}",
               "Long sentences": f"{read['Long sentences']} ({read['Long sentences (%)']:g}%)",
               "Long paragraphs": read["Long paragraphs"]})
        st.caption(f"Flesch reading ease, 0 to 100: higher is easier, and 60 or more suits most audiences. "
                   f"Long means more than {page.LONG_SENTENCE_WORDS} words in a sentence or "
                   f"{page.LONG_PARAGRAPH_WORDS} in a paragraph. The score is an estimate for English text.")
    else:
        st.info(read.get("status") or "Not scored.")
    if read.get("examples"):
        with st.expander(f"The longest sentences to shorten ({len(read['examples'])} shown)"):
            for sentence in read["examples"]:
                st.text(sentence)

    st.markdown("**Content**")
    cards(content["numbers"])
    c1, c2 = st.columns(2)
    with c1:
        st.caption("Most used words (common words such as 'the' and 'and' are left out)")
        st.dataframe(content["words"], width="stretch", hide_index=True, height=table_height(len(content["words"]), 390),
                     column_config={"Density (%)": st.column_config.NumberColumn(format="%.2f%%")})
    with c2:
        st.caption("Phrases of two and three words used at least twice")
        if content["phrases"].empty:
            st.info("No phrase is used more than once.")
        else:
            st.dataframe(content["phrases"], width="stretch", hide_index=True,
                         height=table_height(len(content["phrases"]), 390))

    st.markdown("**Heading outline**")
    if not headings:
        st.info(empty_headings)
    else:
        def indent(level):
            return "\u2003" * (int(level[1]) - 1) if len(level) == 2 and level[1].isdigit() else ""
        outline = pd.DataFrame([{"Level": h["Level"], "Heading": indent(h["Level"]) + (h["Heading"] or "(empty)")}
                                for h in headings])
        st.dataframe(outline, width="stretch", hide_index=True, height=table_height(len(outline), 420))


def advice_list(advice: list, all_good: str = "No problems found."):
    """[(short label, advice), ...] as a short list."""
    if not advice:
        st.success(all_good)
        return
    st.markdown("\n".join(f"- **{esc(label)}.** {esc(text)}" for label, text in advice))


def urls_from_sitemap(target: str, settings: dict, include: str = "", exclude: str = ""):
    """The URLs in a site's sitemap (found from a domain or a sitemap URL). Returns (urls, note, robots or None)."""
    sess = session(settings, 6)
    with st.spinner("Reading the sitemap..."):
        disc = core.discover_sitemaps(sess, target, settings["timeout"])
        if disc["error"]:
            return [], disc["error"], None
        files, entries = core.read_sitemaps(sess, disc, settings["timeout"])
    inv = core.build_inventory(disc, files, entries)
    found = inv["urls"]["URL"].tolist()
    inc = [p.strip() for p in (include or "").split(",") if p.strip()]
    exc = [p.strip() for p in (exclude or "").split(",") if p.strip()]
    urls = [u for u in found if (not inc or any(p in u for p in inc)) and not any(p in u for p in exc)]
    source = f"the {inv['fallback'].lower()} (no XML sitemap was found)" if inv["fallback"] else "the sitemap"
    note = f"{len(found):,} URLs found in {source}" + (f", {len(urls):,} match the filter." if (inc or exc) else ".")
    rb = robots(settings)
    rb.store(disc["origin"], disc["robots_status"], disc["robots_text"], disc["robots_error"])
    return urls, note, rb


def rich_results_buttons(url: str):
    from urllib.parse import quote
    row = st.container(horizontal=True)
    row.link_button("Test in Google's Rich Results Test", f"https://search.google.com/test/rich-results?url={quote(url, safe='')}")
    row.link_button("Open in the Schema Markup Validator", f"https://validator.schema.org/#url={quote(url, safe='')}")


def links_view(links_df: pd.DataFrame, prefix: str, file_stem: str, info: dict):
    """The link check results: summary cards, a problems-only filter and downloads."""
    if links_df is None or links_df.empty:
        st.info("No links were found on the checked pages.")
        return
    cards(crawl.link_summary(links_df))
    problem = links_df["Result"] != "OK"
    show = st.radio("Show", ["problems", "all"], horizontal=True, key=f"{prefix}_links_show",
                    format_func={"problems": f"Problems only ({int(problem.sum()):,})",
                                 "all": f"All links ({len(links_df):,})"}.get)
    view = links_df[problem] if show == "problems" else links_df
    kinds = st.multiselect("Link type", ["Internal", "External"], default=["Internal", "External"], key=f"{prefix}_links_kind")
    view = view[view["Link Type"].isin(kinds)]
    st.dataframe(view, width="stretch", hide_index=True, height=420,
                 column_config={"Source Page": st.column_config.LinkColumn("Source Page", pinned=True, width="medium"),
                                "Link URL": st.column_config.LinkColumn("Link URL", width="medium"),
                                "Final URL": st.column_config.LinkColumn("Final URL")})
    st.caption("Some sites (for example social networks) refuse automated checks; those links show as not verified "
               "rather than broken. Open them in a browser to confirm.")
    row = st.container(horizontal=True)
    download(row, "⬇ Download links (CSV)", lambda: core.to_csv_bytes(view), f"{file_stem}-links.csv", "text/csv",
             f"{prefix}_links_csv", (show, tuple(kinds)))
    download(row, "⬇ Download links (Excel)",
             lambda: checks.simple_excel("Link check", info, crawl.link_summary(links_df),
                                         [("Problem links", links_df[problem]), ("All links", links_df)]),
             f"{file_stem}-links.xlsx", core.XLSX_MIME, f"{prefix}_links_xlsx", len(links_df), heavy=True)


def broken_link_section(links_df: pd.DataFrame, limit: int = 60) -> dict:
    """Report section listing broken links."""
    if links_df is None or links_df.empty:
        return {}
    bad = links_df[links_df["Result"].map(crawl.is_broken)].head(limit)
    return {"title": "Broken links",
            "intro": f"Links that lead to an error. Showing up to {limit}; the full list is in the links download.",
            "header": ["Page", "Link", "Anchor text", "Result"],
            "rows": [[report.url_label(r["Source Page"]), r["Link URL"], r["Anchor Text"], r["Result"]]
                     for r in bad.to_dict("records")]}


# --------------------------------------------------------------------------
# Optional checks shared by Sitemap audit, Site crawl and Bulk URL check
# --------------------------------------------------------------------------
def extra_checks(cols, key: str, duplicates: bool = True) -> dict:
    """Checkboxes for the optional checks. cols = the columns (or containers) to put them in, in order."""
    out = {}
    state = st.session_state

    def box(col, label, k, default, help_text):
        # no default value when the value is already set (for example by a preset), to avoid Streamlit's warning
        kw = {} if k in state else {"value": default}
        return col.checkbox(label, key=k, help=help_text, **kw)
    if duplicates:
        out["duplicates"] = box(cols[0], "Find duplicate content", f"{key}_opt_dup", True,
                                f"Exact copies and pages {tech.DUP_THRESHOLD}% or more alike, compared on their main "
                                "content (menus, header and footer left out).")
    out["images"] = box(cols[1 % len(cols)], "Check images (size and broken)", f"{key}_opt_img", False,
                        f"Requests every image on the pages: broken images, files over {crawl.IMAGE_MAX_KB} KB and the "
                        "file format.")
    out["security"] = box(cols[2 % len(cols)], "Security checks", f"{key}_opt_sec", False,
                          "http images, scripts or styles on https pages, forms that send data over http, and the HSTS header.")
    return out


def check_opts(extras: dict, settings: dict, robots, mobile: str = "") -> dict:
    """Page-check options for the chosen extras: on-page score, smartphone vs desktop, duplicates, security."""
    return core.merge_opts(page.row_hook(extras.get("score", False), mobile, settings, robots),
                           tech.duplicate_hook() if extras.get("duplicates") else None,
                           {"security": True} if extras.get("security") else None)


def finish_checks(rows: list, settings: dict, session, extras: dict):
    """The steps that need every page first. Returns (duplicate result or None, image table or None)."""
    dup = tech.find_duplicates(rows) if extras.get("duplicates") else None
    img = run_image_checks(rows, settings, session) if extras.get("images") else None
    return dup, img


def duplicates_view(result: dict, prefix: str, file_stem: str, info: dict, note: str = ""):
    """Groups of duplicate pages, similar pairs, repeated titles / H1s / metas and every page."""
    if result is None:
        st.info("Duplicate content was not checked. Turn on Find duplicate content and run again.")
        return
    cards(result["numbers"])
    groups, pairs, repeats, pages = result["groups"], result["pairs"], result["repeats"], result["pages"]
    todo = groups[groups["Indexable"] > 1] if len(groups) else groups
    tabs = st.tabs([f"Groups to fix ({len(todo):,})", f"Similar pairs ({len(pairs):,})",
                    f"Repeated titles, H1s and metas ({len(repeats):,})", f"All pages ({len(pages):,})"])
    link = st.column_config.LinkColumn
    with tabs[0]:
        if groups.empty:
            st.success(f"No exact or near-duplicate pages ({result['threshold']}% or more alike) were found.")
        else:
            show_all = st.checkbox("Also show groups that are already handled (only one page indexable)",
                                   key=f"{prefix}_dup_all")
            view = groups if show_all else todo
            st.dataframe(view, width="stretch", hide_index=True, height=table_height(len(view), 460),
                         column_config={"Suggested Page To Keep": link("Suggested Page To Keep", width="medium"),
                                        "Action": st.column_config.TextColumn(width="large"),
                                        "URLs": st.column_config.TextColumn(width="large")})
            st.caption("Pages in a group are compared on their own text: menus, header, footer and short text found on "
                       "many pages (form labels, buttons, 'why choose us' points) are left out. The page to keep is the "
                       "one the others already canonicalise to, else the shortest indexable address.")
    with tabs[1]:
        if pairs.empty:
            st.info("No similar pairs.")
        else:
            st.dataframe(pairs, width="stretch", hide_index=True, height=table_height(len(pairs), 460),
                         column_config={"Page": link("Page", pinned=True, width="medium"),
                                        "Similar Page": link("Similar Page", width="medium"),
                                        "Page Text Compared (start)": st.column_config.TextColumn(width="large"),
                                        "Similar Page Text Compared (start)": st.column_config.TextColumn(width="large")})
            st.caption("The two Text Compared columns show how each page's compared text starts. If both start with "
                       "menu or form text, the page's own copy may be added by JavaScript, which this check cannot read.")
    with tabs[2]:
        if repeats.empty:
            st.success("No title, H1 or meta description is used on more than one page.")
        else:
            st.dataframe(repeats, width="stretch", hide_index=True, height=table_height(len(repeats), 460),
                         column_config={"Text": st.column_config.TextColumn(width="large"),
                                        "URLs": st.column_config.TextColumn(width="large")})
    with tabs[3]:
        st.dataframe(pages, width="stretch", hide_index=True, height=table_height(len(pages), 460),
                     column_config={"URL": link("URL", pinned=True, width="medium"), "Closest Match": link("Closest Match"),
                                    "Text Compared (start)": st.column_config.TextColumn(width="large")})
    if note:
        st.caption(note)
    row = st.container(horizontal=True)
    download(row, "⬇ Download duplicates (Excel)", lambda: tech.duplicates_excel(result, info),
             f"{file_stem}-duplicates.xlsx", core.XLSX_MIME, f"{prefix}_dup_xlsx",
             (len(pages), result["threshold"], len(pairs)), heavy=True)


def depth_bars(depth_df: pd.DataFrame):
    """Pages by clicks from the start page: one bar per depth, indexable and not indexable, counts as text."""
    if depth_df.empty:
        return
    top = max(int((depth_df["Indexable"] + depth_df["Not Indexable"]).max()), 1)
    bars = "".join(
        f'<div class="tk-meter"><span>{int(d)} click{"s" if int(d) != 1 else ""}</span>'
        f'<div class="tk-meter-track" style="display:flex; gap:2px; background:none" role="img" '
        f'aria-label="{int(d)} clicks: {int(i)} indexable, {int(n)} not indexable">'
        f'<div class="tk-meter-fill" style="width:{100 * i / top}%; background:{GOOD}"></div>'
        f'<div class="tk-meter-fill" style="width:{100 * n / top}%; background:{GREY}"></div></div>'
        f'<span class="tk-meter-val">{int(i) + int(n):,}</span></div>'
        for d, i, n in zip(depth_df["Clicks From Start"], depth_df["Indexable"], depth_df["Not Indexable"])
    )
    legend = (f'<div class="tk-legend"><span><i style="background:{GOOD}"></i>Indexable</span>'
              f'<span><i style="background:{GREY}"></i>Not indexable</span></div>')
    st.html(f'<div class="tk-meters" style="max-width:46rem">{bars}</div>{legend}')


# --------------------------------------------------------------------------
# Which pages to check: a crawl, the sitemap or a list (Duplicate content, Custom search)
# --------------------------------------------------------------------------
SOURCES = ["Crawl the site", "The site's sitemap", "A list of URLs"]


def _split(text: str) -> list:
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def source_inputs(key: str) -> dict:
    """The inputs for choosing pages. Returns what was entered."""
    src = st.radio("Pages to check", SOURCES, horizontal=True, key=f"{key}_src")
    spec = {"source": src, "text": "", "file": None, "target": ""}
    if src == SOURCES[0]:
        spec["target"] = st.text_input("Start page or domain", key=f"{key}_start",
                                       placeholder="example.com   or   https://example.com/blog/")
    elif src == SOURCES[1]:
        spec["target"] = st.text_input("Sitemap URL or domain", key=f"{key}_sitemap",
                                       placeholder="example.com   or   https://example.com/sitemap.xml")
    else:
        c1, c2 = st.columns([3, 2])
        spec["text"] = c1.text_area("URLs, one per line", height=150, key=f"{key}_urls",
                                    placeholder="https://example.com/page-1\nhttps://example.com/page-2")
        spec["file"] = c2.file_uploader("Or upload a file", type=["csv", "txt", "xlsx", "xls"], key=f"{key}_file",
                                        help="CSV, TXT or XLSX with the URLs in the first column.")
    f1, f2 = st.columns(2)
    spec["include"] = f1.text_input("Only URLs containing", key=f"{key}_inc", placeholder="/blog/",
                                    help="Separate several with commas. Leave empty for every URL.")
    spec["exclude"] = f2.text_input("Skip URLs containing", key=f"{key}_exc", placeholder="/tag/, /author/")
    return spec


def collect_pages(spec: dict, settings: dict, opts: dict):
    """Checks the chosen pages with the given page-check options. Returns (rows, info, error)."""
    sess, rb = session(settings), robots(settings)
    inc, exc = _split(spec["include"]), _split(spec["exclude"])
    limit = settings["max_urls"]
    if spec["source"] == SOURCES[0]:
        if not (spec["target"] or "").strip():
            return [], {}, "Enter the start page or domain to crawl."
        with st.spinner("Opening the start page..."):
            start, notes, error = crawl.resolve_start(sess, spec["target"], settings["timeout"])
        if error:
            return [], {}, error
        status = st.empty()

        def on_crawl(n, depth, elapsed):
            status.caption(f"Crawling: {n:,} pages checked, now {depth} click{'s' if depth != 1 else ''} from the start page")
        result = crawl.crawl_site(sess, start, settings, rb, limit, 50, True, True, on_crawl, opts, inc, exc)
        status.empty()
        for r in result["rows"]:
            r["_x"].pop("links", None)
        info = {"Pages from": f"Crawl from {start}"}
        if result["stopped"]:
            info["Note"] = result["stopped"]
            st.warning(result["stopped"] + " Raise Most URLs to check in the sidebar to go further.")
        return result["rows"], info, ""
    if spec["source"] == SOURCES[1]:
        if not (spec["target"] or "").strip():
            return [], {}, "Enter the sitemap URL or the domain."
        urls, note, rb2 = urls_from_sitemap(spec["target"], settings, spec["include"], spec["exclude"])
        if rb2 is None:
            return [], {}, note
        rb, info = rb2, {"Pages from": f"Sitemap of {spec['target'].strip()}"}
    else:
        try:
            urls = core.collect_inputs(spec["text"], spec["file"])
        except Exception as e:
            return [], {}, f"The uploaded file could not be read: {e}"
        urls = [u for u in urls if (not inc or any(p in u for p in inc)) and not any(p in u for p in exc)]
        note, info = f"{len(urls):,} URLs in the list.", {"Pages from": "URL list"}
    if not urls:
        return [], {}, "There are no URLs to check. " + note
    if len(urls) > limit:
        st.info(f"{note} The first {limit:,} are checked; raise Most URLs to check in the sidebar to check more.")
        urls = urls[:limit]
    results = {}
    run_checks(urls, settings, results, rb, opts, sess, toast=False)
    return [results[i] for i in sorted(results)], info, ""


def dup_tab_label(dup: dict) -> str:
    n = dup["numbers"]["Groups to fix"]
    return f"Duplicates ({n:,} group{'s' if n != 1 else ''} to fix)"
