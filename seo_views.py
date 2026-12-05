"""
SEO Audit Toolkit - the Site crawl views (used by page_crawl.py)

  overview()    the crawl overview: headline cards, charts and the biggest issues with how to fix them
  explorer()    Screaming Frog-style result tabs (Internal, Response Codes, Page Titles ...) with filter chips
  inspector()   the URL Inspector under the table: details, inlinks, outlinks, images, SERP snippet, headers,
                issues and the page source
  live_feed()   the list of pages the crawl has just checked, shown while it runs

Everything here only reads the crawl results; nothing is requested again except the page source, and only
when you press the button for it.
"""

import inspect
import io
import re
import time
from urllib.parse import urlsplit

import altair as alt
import pandas as pd
import streamlit as st

import seo_core as core
import seo_crawl as crawl
import seo_filters as flt
import seo_issues as iss
import seo_page as page
import seo_report as report
import seo_ui as ui

# Colours: status colours come from seo_ui (always shown with a label); one blue for single-series bars
BLUE = "#257de0"
NOTICE_BLUE = "#7aa7e8"
SEV_COLORS = {"Critical": ui.BAD, "Warning": ui.WARN, "Notice": NOTICE_BLUE}
SLOW_MS = 1000            # first response slower than this -> "Slow response"
H_MAX_CHARS = 70          # H1 / H2 longer than this -> "Over 70 characters"
MAX_TABLE_ROWS = 20_000   # most rows drawn in one result table (the downloads always have them all)
SOURCE_PREVIEW_CHARS = 300_000


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _chart(chart):
    """st.altair_chart full width on every Streamlit version from 1.50 to 1.66, on the white card."""
    chart = chart.configure(background="#ffffff")
    if "width" in inspect.signature(st.altair_chart).parameters:
        st.altair_chart(chart, width="stretch")
    else:
        st.altair_chart(chart, use_container_width=True)


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series(0, index=df.index, dtype="float64")
    return pd.to_numeric(df[col], errors="coerce")


def _txt(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series("", index=df.index)
    return df[col].fillna("").astype(str)


def _card(key: str, title: str, sub: str = "", icon: str = None, tint: str = "blue"):
    """A white panel with a title (and an icon badge). Use as: with _card(...): ..."""
    box = st.container(key=f"card_{key}")
    icon = icon or ui.icon_for(title)
    box.html(f'<div class="tk-card-head">{ui.ico(icon, tint)}<div><p class="tk-card-title">{ui.esc(title)}</p>'
             + (f'<p class="tk-card-sub">{ui.esc(sub)}</p>' if sub else "") + "</div></div>")
    return box


def _ring(score: int) -> str:
    """A score ring drawn with CSS (st.html does not allow inline SVG)."""
    color = ui.GOOD if score >= 80 else (ui.WARN if score >= 50 else ui.BAD)
    return (f'<div class="tk-ring" role="img" aria-label="Site health {score} of 100" '
            f'style="background: conic-gradient({color} {score * 3.6:.0f}deg, #e7eaf1 0)"><span>{score}</span></div>')


_TONE_TINT = {"bad": "red", "warn": "orange", "good": "green"}
_KPI_ICONS = [("health", "monitor_heart"), ("critical", "error"), ("warning", "warning"), ("high", "priority_high"),
              ("medium", "report"), ("low", "info"), ("indexable", "verified"), ("crawled", "travel_explore"),
              ("pages", "description"), ("clicks", "ads_click"), ("impression", "visibility"), ("link", "link"),
              ("anchor", "format_quote"), ("broken", "link_off"), ("orphan", "link_off"), ("sitemap", "account_tree"),
              ("speed", "speed"), ("elapsed", "timer"), ("files", "folder"), ("large", "photo_size_select_large"),
              ("size", "storage"), ("new", "fiber_new"), ("removed", "delete"), ("fixed", "task_alt"), ("url", "link"),
              ("redirect", "alt_route"), ("noindex", "visibility_off"), ("canonical", "content_copy"),
              ("blocked", "block"), ("indexable, no", "visibility_off"), ("search console", "search")]


def _kpi_icon(label: str) -> str:
    low = label.lower()
    for word, icon in _KPI_ICONS:
        if word in low:
            return icon
    return ui.icon_for(label)


def kpis(items: list):
    """Headline cards, tinted with an icon badge like the SEO Dashboard.
    items = [{"label", "value", "sub", "tone" (good/warn/bad/""), "ring" (score or None), "icon", "tint"}]"""
    html = ""
    for n, it in enumerate(items):
        value = f'{it["value"]:,}' if isinstance(it["value"], int) else it["value"]
        tone = it.get("tone", "")
        tint = it.get("tint") or (_TONE_TINT.get(tone) if tone in ("bad", "warn") else None) or ui.TINTS[n % len(ui.TINTS)]
        if it.get("ring") is not None:
            html += (f'<div class="tk-kpi health tint-{tint} {tone}{" wide" if it.get("wide") else ""}">{_ring(it["ring"])}'
                     f'<div><p class="tk-kpi-l">{ui.esc(it["label"])}</p><p class="tk-kpi-v">{ui.esc(value)}</p>'
                     f'<p class="tk-kpi-s">{ui.esc(it.get("sub", ""))}</p></div></div>')
            continue
        icon = it.get("icon") or _kpi_icon(it["label"])
        html += (f'<div class="tk-kpi tint-{tint} {tone}{" wide" if it.get("wide") else ""}">'
                 f'<div class="tk-kpi-top">{ui.ico(icon, tint)}<p class="tk-kpi-l">{ui.esc(it["label"])}</p></div>'
                 f'<p class="tk-kpi-v">{ui.esc(value)}</p><p class="tk-kpi-s">{ui.esc(it.get("sub", ""))}</p></div>')
    st.html(f'<div class="tk-kpis">{html}</div>')


def chip(text: str, tone: str = "grey") -> str:
    return f'<span class="tk-chip {tone}">{ui.esc(text)}</span>'


def status_tone(code) -> str:
    if code is None or pd.isna(code):
        return "bad"
    code = int(code)
    return "good" if 200 <= code < 300 else ("warn" if 300 <= code < 400 else "bad")


# --------------------------------------------------------------------------
# Numbers worked out once per crawl
# --------------------------------------------------------------------------
def health_score(df: pd.DataFrame) -> int:
    """Share of URLs with no critical issue; a URL whose worst issue is a warning counts half."""
    if not len(df):
        return 0
    sev = df["Severity"]
    crit, warn = int((sev == core.CRITICAL).sum()), int((sev == core.WARNING).sum())
    return max(0, round(100 * (len(df) - crit - 0.5 * warn) / len(df)))


def content_kind(row: dict) -> str:
    x = row["_x"]
    if x.get("not_crawled"):
        return "Blocked by robots.txt"
    if row["Final Status Code"] is None:
        return "No response"
    ct = (row.get("Content Type") or "").lower()
    if row["Redirect Hops"]:
        return "Redirect"
    if core.is_html(ct) or (not ct and x.get("parsed")):
        return "HTML"
    if ct == "application/pdf":
        return "PDF"
    if ct.startswith("image/"):
        return "Image"
    if "css" in ct:
        return "CSS"
    if "javascript" in ct:
        return "JavaScript"
    return "Other"


def _first(text: str) -> str:
    return text.split(" || ")[0].strip() if text else ""


def aux_table(df: pd.DataFrame, rows: list) -> pd.DataFrame:
    """Extra values the result tabs filter on (same row order as the results table)."""
    problems = [[p[1] for p in core.url_problems(r["URL"])] for r in rows]
    h1 = _txt(df, "H1").str.strip().str.lower()
    h2 = _txt(df, "H2 List").map(_first).str.lower()
    parsed = pd.Series([bool(r["_x"].get("parsed")) and not r["Redirect Hops"] for r in rows], index=df.index)
    h1_dup = parsed & (h1 != "") & h1.where(parsed).duplicated(keep=False)
    h2_dup = parsed & (h2 != "") & h2.where(parsed).duplicated(keep=False)
    return pd.DataFrame({
        "Type": [content_kind(r) for r in rows],
        "Parsed": parsed,
        "URL Length": [len(r["URL"]) for r in rows],
        "URL Problems": ["; ".join(p) for p in problems],
        "_url_problems": problems,
        "Page Number": [core.page_number(r["Final URL"] or r["URL"]) for r in rows],
        "Multiple Titles": [bool(r["_x"].get("multi_title")) for r in rows],
        "Multiple Metas": [bool(r["_x"].get("multi_meta")) for r in rows],
        "H1 Duplicate": h1_dup,
        "First H2": _txt(df, "H2 List").map(_first),
        "H2 Duplicate": h2_dup,
    }, index=df.index)


def link_graph(links_df: pd.DataFrame) -> dict:
    """Every link in the crawl, with look-ups by source page and by target, for the URL Inspector."""
    if links_df is None or links_df.empty:
        empty = pd.DataFrame(columns=crawl.LINK_COLS)
        return {"df": empty, "by_target": {}, "by_source": {}}
    links_df = links_df.reset_index(drop=True)
    keys = {}  # each distinct URL is turned into its crawl key once
    key_of = lambda u: keys[u] if u in keys else keys.setdefault(u, crawl.crawl_key(u))
    src = [key_of(u) for u in links_df["Source Page"]]
    dst = [key_of(u) for u in links_df["Link URL"]]
    pos = pd.Series(range(len(links_df)), dtype="int32")
    return {"df": links_df, "by_target": pos.groupby(dst, sort=False).indices,
            "by_source": pos.groupby(src, sort=False).indices}


def prepare(state, prefix: str, df: pd.DataFrame, rows: list, links_df: pd.DataFrame):
    """Builds (once per run) the extra values, the link look-ups and URL -> row look-up. Returns a dict."""
    key = (state.get(f"{prefix}_run_id"), len(df), id(links_df))
    cached = state.get(f"{prefix}_views")
    if cached and cached[0] == key:
        return cached[1]
    ctx = {
        "aux": aux_table(df, rows),
        "graph": link_graph(links_df),
        "row_of": {crawl.crawl_key(r["URL"]): i for i, r in enumerate(rows)},
    }
    state[f"{prefix}_views"] = (key, ctx)
    return ctx


# --------------------------------------------------------------------------
# Issue categories (for the overview chart)
# --------------------------------------------------------------------------
_CATEGORIES = [   # first match wins, so the order matters
    ("Sitemap", ("sitemap", "lastmod", "listed with", "listed more")),
    ("International", ("hreflang", "lang attribute", "language")),
    ("Security & mobile", ("https", "mixed content", "insecure", "over http", "hsts", "viewport", "mobile", "smartphone")),
    ("Images", ("image", " alt attribute")),
    ("Structured data", ("schema", "json-ld", "structured data")),
    ("Titles & meta", ("title", "meta description")),
    ("Headings", ("h1", "h2", "heading")),
    ("Links", (" link", "links", "anchor", "orphan", "deep page", "inlink")),
    ("Indexability", ("noindex", "robots", "canonical", "indexable", "blocked", "nofollow", "x-robots")),
    ("Response codes", ("error", "fetch failed", "redirect", "4xx", "5xx", "status", "server", "soft 404", "timed out")),
    ("Content", ("content", "word", "duplicate", "js-rendered", "readab", "thin")),
    ("URL", ("url",)),
    ("Technical", ("<head>", "html", "www", "css", "javascript")),
    ("Social tags", ("open graph", "twitter")),
]


def issue_category(name: str) -> str:
    low = " " + name.lower()
    for cat, words in _CATEGORIES:
        if any(w in low for w in words):
            return cat
    return "Other"


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------
def donut(data: pd.DataFrame, colors: dict, center: str, label: str):
    """data has columns Part and URLs. Legend names every part (colour is never alone)."""
    data = data[data["URLs"] > 0].copy()
    if data.empty:
        st.caption("Nothing to show.")
        return
    total = int(data["URLs"].sum())
    data["Share"] = (100 * data["URLs"] / total).round(1).astype(str) + "%"
    order = list(data["Part"])
    base = alt.Chart(data).encode(
        theta=alt.Theta("URLs:Q", stack=True),
        color=alt.Color("Part:N", scale=alt.Scale(domain=order, range=[colors.get(p, ui.GREY) for p in order]),
                        legend=alt.Legend(title=None, orient="right", labelFontSize=11, symbolType="square", labelLimit=90)),
        order=alt.Order("order:Q"),
        tooltip=[alt.Tooltip("Part:N", title=label), alt.Tooltip("URLs:Q", format=","), alt.Tooltip("Share:N")],
    ).transform_calculate(order=f"indexof({order!r}, datum.Part)")
    arcs = base.mark_arc(innerRadius=40, outerRadius=60, stroke="#ffffff", strokeWidth=2)
    text = alt.Chart(pd.DataFrame({"t": [center], "s": ["URLs"]})).mark_text(
        fontSize=16, fontWeight=700, color="#1f2937", dy=-5).encode(text="t:N")
    sub = alt.Chart(pd.DataFrame({"s": ["URLs"]})).mark_text(fontSize=10, color="#6b7280", dy=10).encode(text="s:N")
    _chart(alt.layer(arcs, text, sub).properties(height=135))


def hbars(data: pd.DataFrame, label: str, value: str = "URLs", color: str = BLUE, height: int = None, sort=None):
    """Horizontal bars, one series. The value is written at the end of each bar."""
    if data.empty:
        st.caption("Nothing to show.")
        return
    sort = sort if sort is not None else "-x"
    y = alt.Y(f"{label}:N", sort=sort, title=None, axis=alt.Axis(labelLimit=130, labelFontSize=11, labelOverlap=False))
    room = alt.Scale(domain=[0, max(float(data[value].max()), 1) * 1.2])  # space for the number after the longest bar
    bars = alt.Chart(data).mark_bar(color=color, cornerRadiusEnd=4, height={"band": 0.62}).encode(
        x=alt.X(f"{value}:Q", title=None, scale=room,
                axis=alt.Axis(grid=True, gridOpacity=.35, labels=False, ticks=False, domain=False)),
        y=y, tooltip=[alt.Tooltip(f"{label}:N"), alt.Tooltip(f"{value}:Q", format=",")])
    text = bars.mark_text(align="left", dx=4, fontSize=11, color="#374151").encode(text=alt.Text(f"{value}:Q", format=","))
    _chart(alt.layer(bars, text).properties(height=height or max(60, 24 * len(data))).configure_view(stroke=None))


def vbars(data: pd.DataFrame, label: str, value: str = "URLs", color: str = BLUE, sort=None):
    if data.empty:
        st.caption("Nothing to show.")
        return
    x = alt.X(f"{label}:N", sort=sort, title=None, axis=alt.Axis(labelAngle=0, labelFontSize=10))
    room = alt.Scale(domain=[0, max(float(data[value].max()), 1) * 1.18])
    bars = alt.Chart(data).mark_bar(color=color, cornerRadiusEnd=4, width={"band": 0.6}).encode(
        x=x, y=alt.Y(f"{value}:Q", title=None, scale=room,
                     axis=alt.Axis(gridOpacity=.35, domain=False, ticks=False, format="~s")),
        tooltip=[alt.Tooltip(f"{label}:N"), alt.Tooltip(f"{value}:Q", format=",")])
    text = bars.mark_text(dy=-7, fontSize=11, color="#374151").encode(text=alt.Text(f"{value}:Q", format=","))
    _chart(alt.layer(bars, text).properties(height=150).configure_view(stroke=None))


def stacked_issue_bars(cat_df: pd.DataFrame):
    """Issues by category, split by severity. cat_df: Category, Severity, Issues."""
    if cat_df.empty:
        st.success("No issues found.")
        return
    order = (cat_df.groupby("Category")["Issues"].sum().sort_values(ascending=False).index.tolist())
    sevs = [s for s in ("Critical", "Warning", "Notice") if s in set(cat_df["Severity"])]
    room = alt.Scale(domain=[0, max(float(cat_df.groupby("Category")["Issues"].sum().max()), 1) * 1.2])
    bars = alt.Chart(cat_df).mark_bar(height={"band": 0.62}, stroke="#ffffff", strokeWidth=1.5).encode(
        x=alt.X("Issues:Q", stack=True, title=None, scale=room,
                axis=alt.Axis(gridOpacity=.35, labels=False, ticks=False, domain=False)),
        y=alt.Y("Category:N", sort=order, title=None, axis=alt.Axis(labelFontSize=11, labelLimit=110, labelOverlap=False)),
        color=alt.Color("Severity:N", scale=alt.Scale(domain=sevs, range=[SEV_COLORS[s] for s in sevs]),
                        legend=None),
        order=alt.Order("rank:Q"),
        tooltip=["Category:N", "Severity:N", alt.Tooltip("Issues:Q", title="URLs", format=",")],
    ).transform_calculate(rank="datum.Severity == 'Critical' ? 0 : datum.Severity == 'Warning' ? 1 : 2")
    totals = cat_df.groupby("Category", as_index=False)["Issues"].sum()
    text = alt.Chart(totals).mark_text(align="left", dx=4, fontSize=11, color="#374151").encode(
        x=alt.X("Issues:Q", scale=room), y=alt.Y("Category:N", sort=order), text=alt.Text("Issues:Q", format=","))
    _chart(alt.layer(bars, text).properties(height=max(100, 25 * len(order))).configure_view(stroke=None))
    by_sev = cat_df.groupby("Severity")["Issues"].sum()
    st.html('<div class="tk-legend">' + "".join(
        f'<span><i style="background:{SEV_COLORS[s]}"></i>{s} <b>{int(by_sev.get(s, 0)):,}</b></span>' for s in sevs) + "</div>")


# --------------------------------------------------------------------------
# Crawl overview
# --------------------------------------------------------------------------
def _sev_name(sev: str) -> str:
    return {core.CRITICAL: "Critical", core.WARNING: "Warning", core.NOTICE: "Notice"}.get(sev, str(sev))


def overview(df: pd.DataFrame, ctx: dict, comp, meta: dict, ictx: dict = None):
    aux = ctx["aux"]
    n = len(df)
    sev = df["Severity"]
    n_crit, n_warn = int((sev == core.CRITICAL).sum()), int((sev == core.WARNING).sum())
    indexable = int((df["Indexable"] == "Yes").sum())
    summary = core.issue_summary(df)
    crit_types = int((summary["Severity"] == core.CRITICAL).sum()) if not summary.empty else 0
    warn_types = int((summary["Severity"] == core.WARNING).sum()) if not summary.empty else 0
    score = health_score(df)
    kpis([
        {"label": "Site health", "value": f"{score}/100", "ring": score, "wide": True,
         "sub": "Good" if score >= 80 else ("Needs work" if score >= 50 else "Poor"),
         "tone": "good" if score >= 80 else ("warn" if score >= 50 else "bad")},
        {"label": "URLs crawled", "value": n, "sub": (
            f"{meta['by_links']:,} via links + {meta['from_sitemap']:,} from sitemap"
            if (meta or {}).get("from_sitemap") else f"{int((aux['Type'] == 'HTML').sum()):,} HTML pages")},
        {"label": "Indexable URLs", "value": indexable, "sub": f"{100 * indexable / max(n, 1):.0f}% of URLs crawled"},
        {"label": "URLs with critical issues", "value": n_crit, "sub": f"{crit_types} kind{'s' if crit_types != 1 else ''} of critical issue",
         "tone": "bad" if n_crit else "good"},
        {"label": "URLs with warnings", "value": n_warn, "sub": f"{warn_types} kind{'s' if warn_types != 1 else ''} of warning",
         "tone": "warn" if n_warn else "good"},
    ])
    c1, c2, c3, c4 = st.columns(4)
    with c1, _card("ov_codes", "Response codes", "First answer of each URL", icon="http", tint="green"):
        parts = core.status_split(df)
        donut(pd.DataFrame({"Part": list(parts), "URLs": list(parts.values())}), ui.STATUS_COLORS, f"{n:,}", "Response")
    with c2, _card("ov_index", "Indexability", "Can Google index the URL?", icon="verified", tint="blue"):
        reasons = df.loc[df["Indexable"] == "No", "Indexability Reason"].fillna("").map(
            lambda t: re.sub(r"\s*\(.*$", "", t) or "Other")
        donut(pd.DataFrame({"Part": ["Indexable", "Not indexable"], "URLs": [indexable, n - indexable]}),
              {"Indexable": ui.GOOD, "Not indexable": ui.GREY}, f"{n:,}", "Indexability")
        if len(reasons):
            top = reasons.value_counts().head(3)
            st.html("".join(f'<div class="tk-meter" style="grid-template-columns: 1fr 2.5rem; font-size:.75rem">'
                            f'<span>{ui.esc(k)}</span><span class="tk-meter-val">{v:,}</span></div>' for k, v in top.items()))
    with c3, _card("ov_cats", "Issues by category", "URLs affected, by most serious issue", icon="category", tint="purple"):
        recs = []
        for issues in df["_issues"]:  # one count per URL and category, at the URL's worst severity in it
            worst = {}
            for s_, name in issues:
                cat = issue_category(name)
                if cat not in worst or core.SEV_RANK[s_] < core.SEV_RANK[worst[cat]]:
                    worst[cat] = s_
            recs += [(cat, _sev_name(s_)) for cat, s_ in worst.items()]
        cat_df = (pd.DataFrame(recs, columns=["Category", "Severity"]).value_counts().rename("Issues").reset_index()
                  if recs else pd.DataFrame(columns=["Category", "Severity", "Issues"]))
        top_cats = cat_df.groupby("Category")["Issues"].sum().sort_values(ascending=False).head(7).index
        stacked_issue_bars(cat_df[cat_df["Category"].isin(top_cats)])
    with c4, _card("ov_depth", "Crawl depth", "Pages by clicks from the start page", icon="stacked_bar_chart", tint="teal"):
        depth = _num(df, "Crawl Depth").dropna().astype(int)
        d = depth.clip(upper=6).value_counts().sort_index()
        dd = pd.DataFrame({"Clicks": [f"{k}+" if k == 6 else str(k) for k in d.index], "URLs": d.values})
        vbars(dd, "Clicks", sort=list(dd["Clicks"]))

    c1, c2, c3, c4 = st.columns(4)
    rt = _num(df, "Response Time (ms)").dropna()
    with c1, _card("ov_rt", "Response time", f"Average {int(rt.mean()) if len(rt) else 0:,} ms from this tool", icon="speed", tint="orange"):
        bins = [(0, 200, "<0.2s"), (200, 500, "0.2-0.5s"), (500, 1000, "0.5-1s"), (1000, 2000, "1-2s"),
                (2000, float("inf"), ">2s")]
        rtd = pd.DataFrame({"Time": [b[2] for b in bins], "URLs": [int(((rt >= lo) & (rt < hi)).sum()) for lo, hi, _ in bins]})
        vbars(rtd, "Time", sort=[b[2] for b in bins])
    with c2, _card("ov_folders", "Site structure", "HTML pages per top folder", icon="account_tree", tint="blue"):
        html = df.loc[aux["Type"] == "HTML", "URL"]
        folders = html.map(_folder).value_counts().head(6)
        hbars(pd.DataFrame({"Folder": folders.index, "URLs": folders.values}), "Folder", height=150)
    with c3, _card("ov_sitemap", "Sitemap vs crawl", "Where the sitemap and the crawl disagree", icon="compare_arrows", tint="purple"):
        in_sm = _txt(df, "In Sitemap")
        if comp is None:
            st.caption("Not compared with a sitemap. Turn on Compare with the sitemap in Crawl options.")
        else:
            counts = comp["Finding"].value_counts() if not comp.empty else pd.Series(dtype=int)
            orphans = int(sum(v for k, v in counts.items() if k.startswith(("Orphan", "In the sitemap"))))
            missing = int(counts.get("Found by the crawl, missing from the sitemap", 0))
            non_index = int(((in_sm == "Yes") & (df["Indexable"] == "No")).sum())
            rows_ = [("In sitemap and crawled", int((in_sm == "Yes").sum())), ("Orphans (no internal links)", orphans),
                     ("Not indexable, in sitemap", non_index), ("Indexable, not in sitemap", missing)]
            st.html('<dl class="tk-kv" style="grid-template-columns: 1fr 3.5rem; font-size:.8rem">' + "".join(
                f'<dt>{ui.esc(k)}</dt><dd style="text-align:right; font-weight:600">{v:,}</dd>' for k, v in rows_) + "</dl>")
    with c4, _card("ov_recent", "Recent crawls", "This session", icon="history", tint="teal"):
        runs = st.session_state.get("recent_crawls", [])
        if runs:
            st.html('<dl class="tk-kv" style="grid-template-columns: 1fr 3.8rem; font-size:.78rem">' + "".join(
                f'<dt title="{ui.esc(r["Site"])}">{ui.esc(r["Site"].split("//")[-1][:30])}<br>'
                f'<span style="opacity:.6">{ui.esc(r["Date"])} · {r["URLs"]:,} URLs</span></dt>'
                f'<dd style="text-align:right; font-weight:600">{r["Health"]}/100</dd>' for r in runs[:4]) + "</dl>")
        st.caption("Open History to compare with a crawl from another day.")

    with _card("ov_top", "Top issues to fix first", "The most urgent issues, with what to do about them", icon="priority_high", tint="red"):
        top_src = ictx["summary"] if ictx is not None else pd.DataFrame()
        if top_src.empty:
            st.success("No issues found in this crawl.")
        else:
            top = top_src.head(8).copy()
            top["How to fix"] = top["Issue"].map(lambda i: report.advice_for(i)[1])
            top["Priority"] = top["Priority"].map(iss.LEVEL_ICON)
            top = top[["Priority", "Issue", "URLs", "% of URLs", "How to fix"]]
            st.dataframe(top, width="stretch", hide_index=True, height=ui.table_height(len(top), 330),
                         column_config={"% of URLs": st.column_config.NumberColumn(format="%.1f%%"),
                                        "How to fix": st.column_config.TextColumn(width="large")})
            st.caption("Site health = share of URLs with no critical issue (a URL whose worst issue is a warning counts "
                       "half). Open the Issues tab for every issue and its URLs.")


def _folder(url: str) -> str:
    try:
        parts = [p for p in urlsplit(url).path.split("/") if p]
    except ValueError:
        return "(other)"
    if not parts or (len(parts) == 1 and "." in parts[0]):
        return "/ (root pages)"
    return f"/{parts[0]}/" if len(parts) > 1 or not parts[0].count(".") else "/ (root pages)"


# --------------------------------------------------------------------------
# Result tabs (Screaming Frog style)
# --------------------------------------------------------------------------
TAB_NOTES = {
    "Internal": "Every URL on the site the crawl found, with its type, status and whether Google can index it.",
    "External": "Links from the site to other websites, and whether they still work.",
    "Response codes": "How each URL answered: 200 is fine, 3xx is a redirect, 4xx and 5xx are errors.",
    "URL": "Problems with the web addresses themselves. Short, lowercase URLs with hyphens are easiest to read and share.",
    "Page titles": "The title shown in Google's results. Each page needs its own title, about 30 to 60 characters.",
    "Meta description": "The text Google may show under the title. Each page needs its own, about 70 to 160 characters.",
    "H1": "The main heading on the page. Each page should have one H1 that says what the page is about.",
    "H2": "The sub-headings. They break a page into sections and help Google understand its topics.",
    "Content": "How much text each page has, and pages that are copies or near copies of each other.",
    "Images": "Images without alt text (needed for accessibility and image search), without size, broken or heavy.",
    "Canonicals": "The canonical tag tells Google which version of a page to index.",
    "Directives": "Instructions to search engines: noindex, nofollow, X-Robots-Tag and robots.txt blocks.",
    "Hreflang": "Tags that point Google to the right language or country version of a page.",
    "Pagination": "Page 2, 3 ... of lists and archives. They should stay indexable and point to themselves as canonical.",
    "Structured data": "Schema markup that can earn rich results (stars, FAQs, breadcrumbs) in Google.",
}
TABS = list(TAB_NOTES)


def tab_spec(name: str, df: pd.DataFrame, aux: pd.DataFrame):
    """(columns, base mask, [(filter label, mask), ...]) for one result tab."""
    allrows = pd.Series(True, index=df.index)
    page_ = aux["Parsed"] & (aux["Type"] == "HTML")
    title, meta = _txt(df, "Title"), _txt(df, "Meta Description")
    first, final = _num(df, "Status Code"), _num(df, "Final Status Code")
    hops = _num(df, "Redirect Hops").fillna(0)
    blocked = aux["Type"] == "Blocked by robots.txt"
    robots_txt = (_txt(df, "Meta Robots") + " " + _txt(df, "X-Robots-Tag")).str.lower()
    has = lambda col: (_num(df, col).fillna(0) > 0)

    if name == "Internal":
        return (["URL", "Type", "Status Code", "Indexable", "Indexability Reason", "Title", "Crawl Depth", "Inlinks",
                 "Link Score", "Response Time (ms)", "HTML Size (KB)", "Word Count"], allrows, [
            ("HTML", aux["Type"] == "HTML"),
            ("Other files (PDF, images ...)", aux["Type"].isin(["PDF", "Image", "CSS", "JavaScript", "Other"])),
            ("Indexable", df["Indexable"] == "Yes"),
            ("Not indexable", df["Indexable"] == "No"),
        ])
    if name == "Response codes":
        return (["URL", "Status Code", "Final Status Code", "Redirect Type", "Redirect Hops", "Final URL", "Redirect Chain",
                 "Response Time (ms)", "Fetch Error", "Linked From"], allrows, [
            ("2xx success", (hops == 0) & first.between(200, 299)),
            ("3xx redirect", hops > 0),
            ("4xx client error", (hops == 0) & final.between(400, 499)),
            ("5xx server error", (hops == 0) & (final >= 500)),
            ("No response", final.isna() & (hops == 0) & ~blocked),
            ("Blocked by robots.txt", blocked),
            ("Redirect chains (2+ hops)", hops >= 2),
            ("Slow (over 1 second)", _num(df, "Response Time (ms)") > SLOW_MS),
        ])
    if name == "URL":
        names = []
        for probs in aux["_url_problems"]:
            names += [p for p in probs if p not in names]
        filters = [(re.sub(r"\s*\(.*$", "", p), aux["_url_problems"].map(lambda ps, p=p: p in ps)) for p in names]
        merged = {}
        for label, mask in filters:
            merged[label] = merged[label] | mask if label in merged else mask
        return (["URL", "URL Length", "URL Problems", "Status Code", "Indexable"], allrows, list(merged.items()))
    if name == "Page titles":
        return (["URL", "Title", "Title Length", "Title Pixels", "H1", "Indexable"], page_, [
            ("Missing", title == ""),
            ("Duplicate", _txt(df, "Duplicate Title") == "Yes"),
            (f"Over {core.TITLE_MAX_PX} pixels (cut off)", _num(df, "Title Pixels") > core.TITLE_MAX_PX),
            (f"Below {core.TITLE_MIN_CHARS} characters", (title != "") & (title.str.len() < core.TITLE_MIN_CHARS)),
            ("Same as H1", _txt(df, "Title = H1") == "Yes"),
            ("Multiple title tags", aux["Multiple Titles"]),
        ])
    if name == "Meta description":
        return (["URL", "Meta Description", "Meta Length", "Title", "Indexable"], page_, [
            ("Missing", meta == ""),
            ("Duplicate", _txt(df, "Duplicate Meta") == "Yes"),
            (f"Over {core.META_MAX_CHARS} characters", _num(df, "Meta Length") > core.META_MAX_CHARS),
            (f"Below {core.META_MIN_CHARS} characters", (meta != "") & (meta.str.len() < core.META_MIN_CHARS)),
            ("Multiple meta descriptions", aux["Multiple Metas"]),
        ])
    if name == "H1":
        h1 = _txt(df, "H1")
        return (["URL", "H1", "H1 Count", "All H1s", "Title", "Indexable"], page_, [
            ("Missing", _num(df, "H1 Count").fillna(0) == 0),
            ("Duplicate", aux["H1 Duplicate"]),
            ("Multiple", _num(df, "H1 Count").fillna(0) > 1),
            (f"Over {H_MAX_CHARS} characters", h1.str.len() > H_MAX_CHARS),
        ])
    if name == "H2":
        h2 = aux["First H2"]
        hs = _txt(df, "Heading Structure")
        df["First H2"] = h2
        return (["URL", "First H2", "H2 Count", "H2 List", "Heading Structure", "Indexable"], page_, [
            ("Missing", _num(df, "H2 Count").fillna(0) == 0),
            ("Duplicate first H2", aux["H2 Duplicate"]),
            ("Multiple", _num(df, "H2 Count").fillna(0) > 1),
            (f"Over {H_MAX_CHARS} characters", h2.str.len() > H_MAX_CHARS),
            ("Headings out of order", ~hs.isin(["", "OK", "No headings"])),
        ])
    if name == "Content":
        cols = ["URL", "Word Count", "Word Count (Full Page)", "Published", "Updated", "JS Rendered", "Indexable"]
        filters = [(f"Thin (under {core.THIN_CONTENT_WORDS} words)", _num(df, "Word Count").fillna(0) < core.THIN_CONTENT_WORDS)]
        if "Exact Duplicates" in df.columns:
            cols += ["Exact Duplicates", "Near Duplicates", "Closest Match", "Similarity (%)"]
            filters += [("Exact duplicates", has("Exact Duplicates")), ("Near duplicates", has("Near Duplicates"))]
        filters += [("Possibly JavaScript-rendered", _txt(df, "JS Rendered") == "Likely")]
        return cols, page_, filters
    if name == "Images":
        cols = ["URL", "Images", "Alt Missing", "Alt Empty", "No Dimensions"]
        filters = [("Missing alt text", has("Alt Missing")), ("Empty alt text", has("Alt Empty")),
                   ("Missing width and height", has("No Dimensions"))]
        if "Broken Images" in df.columns:
            cols += ["Broken Images", "Large Images"]
            filters += [("Broken images", has("Broken Images")), ("Large images", has("Large Images"))]
        return cols, page_ & has("Images"), filters
    if name == "Canonicals":
        cs, note = _txt(df, "Canonical Status"), _txt(df, "Canonical Target Note")
        return (["URL", "Canonical Status", "Canonical URL", "Canonical Count", "Canonical Target Status",
                 "Canonical Target Note", "Indexable"], page_, [
            ("Self-referencing", cs == "Self"),
            ("Canonicalised (points elsewhere)", cs == "Different"),
            ("Missing", cs == "Missing"),
            ("Multiple or conflicting", cs.str.startswith("Multiple") | (_num(df, "Canonical Count").fillna(0) > 1)),
            ("Target has a problem", ~note.isin(["", "Self", "OK"]) & ~note.str.startswith("Not checked")),
        ])
    if name == "Directives":
        return (["URL", "Meta Robots", "X-Robots-Tag", "Robots.txt", "Indexable", "Indexability Reason"], allrows, [
            ("Noindex", robots_txt.str.contains(r"\bnoindex\b|\bnone\b", regex=True)),
            ("Nofollow", robots_txt.str.contains(r"\bnofollow\b|\bnone\b", regex=True)),
            ("Set by X-Robots-Tag", _txt(df, "X-Robots-Tag") != ""),
            ("Blocked by robots.txt", blocked),
            ("Any meta robots tag", _txt(df, "Meta Robots") != ""),
        ])
    if name == "Hreflang":
        return (["URL", "Lang", "Hreflang Count", "Hreflang Tags", "Hreflang Problems", "Indexable"], page_, [
            ("Has hreflang", has("Hreflang Count")),
            ("Problems", _txt(df, "Hreflang Problems") != ""),
            ("No hreflang", ~has("Hreflang Count")),
        ])
    if name == "Pagination":
        pn = pd.to_numeric(aux["Page Number"], errors="coerce")
        df["Page Number"] = pn
        paged = pn >= 2
        return (["URL", "Page Number", "Canonical Status", "Canonical URL", "Indexable", "Indexability Reason"],
                pn.notna(), [
            ("Page 2 and later", paged),
            ("Page 2+ canonicalised elsewhere", paged & (_txt(df, "Canonical Status") == "Different")),
            ("Not indexable", paged & (df["Indexable"] == "No")),
        ])
    if name == "Structured data":
        return (["URL", "Schema", "Schema Types", "Schema Formats", "Invalid JSON-LD", "Indexable"], page_, [
            ("Has structured data", _txt(df, "Schema") == "Yes"),
            ("No structured data", _txt(df, "Schema") == "No"),
            ("Invalid JSON-LD", has("Invalid JSON-LD")),
        ])
    raise KeyError(name)


COLUMN_CONFIG = {
    "URL": st.column_config.LinkColumn("URL", pinned=True, width="medium"),
    "Final URL": st.column_config.LinkColumn("Final URL"),
    "Canonical URL": st.column_config.LinkColumn("Canonical URL"),
    "Linked From": st.column_config.LinkColumn("Linked From"),
    "Closest Match": st.column_config.LinkColumn("Closest Match"),
    "Link Score": st.column_config.ProgressColumn("Link Score", min_value=0, max_value=100, format="%d"),
    "Title": st.column_config.TextColumn("Title", width="medium"),
    "Meta Description": st.column_config.TextColumn("Meta Description", width="large"),
}


def _search(df: pd.DataFrame, text: str) -> pd.Series:
    """URL search: plain text (contains), or a regular expression when it starts with re:"""
    text = (text or "").strip()
    if not text:
        return pd.Series(True, index=df.index)
    if text.lower().startswith("re:"):
        try:
            return df["URL"].str.contains(text[3:].strip(), case=False, regex=True, na=False)
        except re.error:
            st.warning("That regular expression is not valid, so the search is ignored.")
            return pd.Series(True, index=df.index)
    return df["URL"].str.contains(text, case=False, regex=False, na=False)


def explorer(df: pd.DataFrame, ctx: dict, prefix: str, run_id, links_df):
    """The result tabs. Ticking a row opens it in the URL Inspector below."""
    state = st.session_state
    aux = ctx["aux"]
    table = df.copy()
    for col in ("Type", "URL Length", "URL Problems"):
        table[col] = aux[col]

    tab = st.segmented_control("Result tab", TABS, default="Internal", key=f"{prefix}_xtab_{run_id}",
                               label_visibility="collapsed") or "Internal"
    st.caption(TAB_NOTES.get(tab) or "Links from the site to other websites, and whether they still work.")

    if tab == "External":
        external_tab(ctx, prefix, run_id, links_df)
        return

    cols, base, filters = tab_spec(tab, table, aux)
    filters = [(label, base & mask) for label, mask in filters]
    counts = {"All": int(base.sum()), **{label: int(mask.sum()) for label, mask in filters}}
    options = ["All"] + [label for label, _ in filters]
    f1, f2 = st.columns([3, 1], vertical_alignment="bottom")
    with f1:
        picked = st.pills("Filter", options, default="All", key=f"{prefix}_xf_{tab}_{run_id}",
                          format_func=lambda o: f"{o} ({counts[o]:,})", label_visibility="collapsed") or "All"
    search = f2.text_input("Search URLs", key=f"{prefix}_xs_{tab}_{run_id}", placeholder="Search URLs (re: for regex)",
                           label_visibility="collapsed")
    mask = base if picked == "All" else dict(filters)[picked]
    mask = mask & _search(table, search)
    if base.sum() == 0:
        st.info({"Pagination": "No paginated URLs (?page=2, /page/2/) were found in this crawl.",
                 "Images": "No pages with images were found."}.get(tab, "No URLs to show in this tab."))
        return
    default_cols = [c for c in cols if c in table.columns]
    extra_mask, show_cols = flt.panel(table, f"{prefix}_xp_{run_id}", default_cols, list(table.columns),
                                      cols_key=f"{prefix}_xcols_{tab}_{run_id}")
    mask = mask & extra_mask
    view = table.loc[mask, [c for c in show_cols if c in table.columns]]
    shown = view.head(MAX_TABLE_ROWS)
    sig = (len(view), int(view.index[:5000].to_numpy().sum()) if len(view) else 0, tuple(view.columns))
    tkey = f"{prefix}_xt_{tab}_{abs(hash((picked, search, sig))) % 10**8}_{run_id}"
    event = st.dataframe(shown, width="stretch", hide_index=True, height=360, on_select="rerun",
                         selection_mode="multi-row", key=tkey, column_config=COLUMN_CONFIG)
    sel = [i for i in (event.selection.rows if event and event.selection else []) if i < len(shown)]
    before = set(state.get(f"{tkey}_prev", []))
    added = [i for i in sel if i not in before]
    state[f"{tkey}_prev"] = sel
    if added or (sel and not before):
        state[f"{prefix}_inspect"] = shown.iloc[(added or sel)[-1]]["URL"]
    more = f" Showing the first {MAX_TABLE_ROWS:,}; the download has them all." if len(view) > MAX_TABLE_ROWS else ""
    st.caption(f"{len(view):,} URL{'s' if len(view) != 1 else ''}.{more} Tick a row to open it in the URL Inspector "
               "below; tick several to download just those.")
    row = st.container(horizontal=True)
    stem = re.sub(r"[^a-z0-9]+", "-", f"crawl {tab} {picked}".lower()).strip("-")
    ui.download(row, "⬇ Download this view (CSV)", lambda: core.to_csv_bytes(view), f"{stem}.csv", "text/csv",
                f"{prefix}_xdl", (run_id, tab, picked, search, sig))
    if sel:
        picked_rows = shown.iloc[sel]
        ui.download(row, f"⬇ Download {len(sel):,} selected (CSV)", lambda: core.to_csv_bytes(picked_rows),
                    f"{stem}-selected.csv", "text/csv", f"{prefix}_xdl_sel", (run_id, tab, tuple(sel), sig))


def external_tab(ctx: dict, prefix: str, run_id, links_df):
    state = st.session_state
    g = ctx["graph"]["df"]
    ext = g[g["Link Type"] == "External"]
    if links_df is None:
        st.info("Links were not checked, so the external links are listed without their status. Turn on "
                "Check every link and Include external links to check them.")
    if ext.empty:
        st.info("No links to other websites were found.")
        return
    agg = (ext.groupby("Link URL", sort=False, observed=True)
           .agg(**{"Status Code": ("Status Code", "first"), "Result": ("Result", "first"),
                   "Pages Linking": ("Source Page", "nunique"), "Nofollow": ("Nofollow", lambda s: "Yes" if (s == "Yes").all() else "No"),
                   "First Found On": ("Source Page", "first")})
           .reset_index())
    agg["Link URL"] = agg["Link URL"].astype(str)
    agg["Result"] = agg["Result"].astype(str)
    agg["Domain"] = agg["Link URL"].map(lambda u: urlsplit(u).netloc if u else "")
    agg = agg[["Link URL", "Domain", "Status Code", "Result", "Pages Linking", "Nofollow", "First Found On"]]
    broken = agg["Result"].map(crawl.is_broken)
    redir = agg["Result"].str.startswith("Redirect (")
    unver = agg["Result"].str.startswith(("Not verified", "Could not be checked", "Not checked"))
    filters = {"All": pd.Series(True, index=agg.index), "Broken": broken, "Redirect": redir,
               "Not checked or not verified": unver, "Nofollow": agg["Nofollow"] == "Yes"}
    f1, f2 = st.columns([3, 1], vertical_alignment="bottom")
    with f1:
        picked = st.pills("Filter", list(filters), default="All", key=f"{prefix}_xef_{run_id}",
                          format_func=lambda o: f"{o} ({int(filters[o].sum()):,})", label_visibility="collapsed") or "All"
    search = f2.text_input("Search", key=f"{prefix}_xes_{run_id}", placeholder="Search links", label_visibility="collapsed")
    view = agg[filters[picked]]
    if search.strip():
        view = view[view["Link URL"].str.contains(search.strip(), case=False, regex=False, na=False)]
    event = st.dataframe(view.head(MAX_TABLE_ROWS), width="stretch", hide_index=True, height=380, on_select="rerun",
                         selection_mode="single-row", key=f"{prefix}_xet_{picked}_{search}_{run_id}",
                         column_config={"Link URL": st.column_config.LinkColumn("Link URL", pinned=True, width="medium"),
                                        "First Found On": st.column_config.LinkColumn("First Found On")})
    sel = event.selection.rows if event and event.selection else []
    st.caption(f"{len(view):,} external URLs. Tick one to see every page that links to it.")
    if sel and sel[0] < len(view):
        target = view.iloc[sel[0]]["Link URL"]
        src = ext[ext["Link URL"] == target][["Source Page", "Anchor Text", "Nofollow"]]
        with _card("ext_sources", f"Pages linking to {target}", f"{len(src):,} page{'s' if len(src) != 1 else ''}"):
            st.dataframe(src, width="stretch", hide_index=True, height=ui.table_height(len(src), 300),
                         column_config={"Source Page": st.column_config.LinkColumn("Source Page", width="large")})
    row = st.container(horizontal=True)
    ui.download(row, "⬇ Download external links (CSV)", lambda: core.to_csv_bytes(view), "crawl-external-links.csv",
                "text/csv", f"{prefix}_xedl", (run_id, picked, search, len(view)))


# --------------------------------------------------------------------------
# URL Inspector
# --------------------------------------------------------------------------
def _kv(pairs: list) -> str:
    return '<dl class="tk-kv">' + "".join(
        f"<dt>{ui.esc(k)}</dt><dd>{v}</dd>" for k, v in pairs if v not in (None, "")) + "</dl>"


def _val(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NA:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    return ui.esc(f"{v:,}" if isinstance(v, int) else v)


def _link(url: str) -> str:
    return f'<a href="{ui.esc(url)}" target="_blank" rel="noopener">{ui.esc(url)}</a>' if url else ""


def inspector(df: pd.DataFrame, rows: list, ctx: dict, prefix: str, settings: dict, img_df=None, slot: str = ""):
    """slot keeps the widget keys apart when the inspector is shown in more than one tab."""
    state = st.session_state
    url = state.get(f"{prefix}_inspect")
    with _card(f"inspector{slot}", "URL Inspector", "Everything about one URL. Tick a row in any table above to open it here."):
        if not url:
            st.caption("No URL selected yet.")
            return
        i = ctx["row_of"].get(crawl.crawl_key(url))
        if i is None or i >= len(rows):
            st.caption("That URL is not part of this crawl.")
            return
        r, d = rows[i], df.iloc[i]
        x = r["_x"]
        code = r["Final Status Code"] if not r["Redirect Hops"] else r["Status Code"]
        code_text = str(code) if code is not None else "No response"
        sev = d["Severity"]
        tone = {core.CRITICAL: "bad", core.WARNING: "warn", core.NOTICE: "info"}.get(sev, "good")
        st.html(f'<div class="tk-insp-head"><span class="tk-insp-url">{_link(r["URL"])}</span>'
                f'{chip(code_text, status_tone(code))}'
                f'{chip("Indexable" if d["Indexable"] == "Yes" else "Not indexable", "good" if d["Indexable"] == "Yes" else "grey")}'
                f'{chip(core.SEV_ICON.get(sev, sev).split(" ", 1)[-1] if sev != "OK" else "No issues", tone)}</div>')

        g = ctx["graph"]
        keys = {crawl.crawl_key(r["URL"])}
        inl_idx = sorted({int(j) for k in keys for j in g["by_target"].get(k, [])})
        out_idx = list(g["by_source"].get(crawl.crawl_key(r["URL"]), []))
        inl = g["df"].iloc[inl_idx][["Source Page", "Anchor Text", "Nofollow"]] if len(inl_idx) else pd.DataFrame(
            columns=["Source Page", "Anchor Text", "Nofollow"])
        inl = inl[inl["Source Page"].map(crawl.crawl_key) != crawl.crawl_key(r["URL"])]
        out = g["df"].iloc[out_idx][["Link URL", "Anchor Text", "Link Type", "Nofollow", "Status Code", "Result"]] \
            if len(out_idx) else pd.DataFrame(columns=["Link URL", "Anchor Text", "Link Type", "Nofollow", "Status Code", "Result"])
        images = x.get("images", [])
        issues = d["_issues"]
        headers = x.get("resp_headers") or x.get("headers") or {}
        tabs = st.tabs(["Details", f"Inlinks ({len(inl):,})", f"Outlinks ({len(out):,})", f"Images ({len(images):,})",
                        "SERP snippet", f"HTTP headers ({len(headers)})", f"Issues ({len(issues)})", "Source"])
        with tabs[0]:
            st.html(_kv([
                ("Status", _val(r["Status Code"]) + (f" → {_val(r['Final Status Code'])}" if r["Redirect Hops"] else "")),
                ("Final URL", _link(r["Final URL"]) if r["Redirect Hops"] else ""),
                ("Redirect chain", _val(r.get("Redirect Chain"))),
                ("Indexable", _val(d["Indexable"]) + (f" ({_val(d['Indexability Reason'])})" if d["Indexability Reason"] else "")),
                ("Content type", _val(r.get("Content Type"))),
                ("Canonical", _val(d.get("Canonical Status")) + (f": {_link(d['Canonical URL'])}" if d.get("Canonical URL") else "")),
                ("Meta robots", _val(d.get("Meta Robots"))), ("X-Robots-Tag", _val(d.get("X-Robots-Tag"))),
                ("Robots.txt", _val(d.get("Robots.txt"))),
                ("Title", _val(d.get("Title")) + (f' <span style="opacity:.6">({_val(d.get("Title Length"))} characters, '
                                                   f'{_val(d.get("Title Pixels"))} px)</span>' if d.get("Title") else "")),
                ("Meta description", _val(d.get("Meta Description")) + (f' <span style="opacity:.6">({_val(d.get("Meta Length"))} '
                                                                        f'characters)</span>' if d.get("Meta Description") else "")),
                ("H1", _val(d.get("H1"))), ("H2s", _val(d.get("H2 Count"))),
                ("Words (main content)", _val(d.get("Word Count"))),
                ("Crawl depth", _val(d.get("Crawl Depth"))), ("Inlinks", _val(d.get("Inlinks"))),
                ("Link score", _val(d.get("Link Score"))), ("First found on", _link(d.get("Linked From") or "")),
                ("In sitemap", _val(d.get("In Sitemap"))),
                ("Response time", f'{_val(r.get("Response Time (ms)"))} ms' if r.get("Response Time (ms)") is not None else ""),
                ("HTML size", f'{_val(r.get("HTML Size (KB)"))} KB' if r.get("HTML Size (KB)") is not None else ""),
                ("Schema types", _val(d.get("Schema Types"))), ("Language", _val(d.get("Lang"))),
                ("Fetch error", _val(r.get("Fetch Error"))),
            ]))
        with tabs[1]:
            if inl.empty:
                st.caption("No crawled page links here. If the page is important, link to it from a related page or the menu.")
            else:
                st.dataframe(inl, width="stretch", hide_index=True, height=ui.table_height(len(inl), 360),
                             column_config={"Source Page": st.column_config.LinkColumn("Source Page", width="large")})
                ui.download(st, "⬇ Download inlinks (CSV)", lambda: core.to_csv_bytes(inl), "inlinks.csv", "text/csv",
                            f"{prefix}_ins_in{slot}", (url, len(inl)))
        with tabs[2]:
            if out.empty:
                st.caption("No links were found on this page." if x.get("parsed") else
                           "This URL was not read as an HTML page, so it has no outlinks.")
            else:
                st.dataframe(out, width="stretch", hide_index=True, height=ui.table_height(len(out), 360),
                             column_config={"Link URL": st.column_config.LinkColumn("Link URL", width="large")})
                ui.download(st, "⬇ Download outlinks (CSV)", lambda: core.to_csv_bytes(out), "outlinks.csv", "text/csv",
                            f"{prefix}_ins_out{slot}", (url, len(out)))
        with tabs[3]:
            if not images:
                st.caption("No images were found on this page.")
            else:
                im = pd.DataFrame(images, columns=["Image", "Alt Text"])
                im["Alt Text"] = im["Alt Text"].map({"OK": "Has alt text", "Missing": "Missing", "Empty": "Empty (decorative)"})
                if img_df is not None and not img_df.empty:
                    info = img_df.drop_duplicates("Image").set_index("Image")
                    im["Size (KB)"] = im["Image"].map(info["Size (KB)"])
                    im["Result"] = im["Image"].map(info["Result"])
                st.dataframe(im, width="stretch", hide_index=True, height=ui.table_height(len(im), 360),
                             column_config={"Image": st.column_config.LinkColumn("Image", width="large")})
        with tabs[4]:
            if x.get("parsed"):
                ui.serp_block(page.serp_preview(r))
                st.caption("An approximation of how Google may show the page. Google often rewrites titles and descriptions.")
            else:
                st.caption("No preview: this URL is not an HTML page that could be read.")
        with tabs[5]:
            if headers:
                st.dataframe(pd.DataFrame(list(headers.items()), columns=["Header", "Value"]), width="stretch",
                             hide_index=True, height=ui.table_height(len(headers), 380))
                st.caption("The headers of the final response (after any redirects).")
            else:
                st.caption("No headers were kept for this URL (it was not requested, or did not answer).")
        with tabs[6]:
            if not issues:
                st.success("No issues found on this URL.")
            for s, name in sorted(set(issues), key=lambda t: core.SEV_RANK.get(t[0], 9)):
                why, fix = report.advice_for(name)
                st.markdown(f"**{core.SEV_ICON.get(s, s)} · {name}**  \n{why}  \n*How to fix:* {fix}")
        with tabs[7]:
            src_key = f"{prefix}_src_{crawl.crawl_key(url)}"
            if st.button("Load the page source", key=f"{prefix}_src_btn{slot}", help="Requests the page once more and shows its HTML."):
                sess = ui.session(settings, pool=1)
                res = core.fetch_raw(sess, r["Final URL"] or r["URL"], settings["timeout"], max_bytes=SOURCE_PREVIEW_CHARS * 2)
                body = res.get("body") or b""
                text = body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body)
                state[src_key] = text[:SOURCE_PREVIEW_CHARS] or f"(empty: {res.get('error') or 'no HTML returned'})"
            if state.get(src_key):
                st.code(state[src_key], language="html", height=420)
            else:
                st.caption("The source is not stored during the crawl (it would use too much memory). Press the button to load it.")


# --------------------------------------------------------------------------
# Live activity while the crawl runs
# --------------------------------------------------------------------------
class LiveFeed:
    """Shows the last few pages the crawl checked. Call add(url, row) from the crawl; it redraws twice a second."""

    def __init__(self, slot, start: str, size: int = 8):
        self.slot, self.size, self.items, self.last, self.n = slot, size, [], 0.0, 0

    def add(self, url: str, row: dict):
        self.n += 1
        code = row["Status Code"] if row["Status Code"] is not None else row["Final Status Code"]
        if row["_x"].get("not_crawled"):
            label, tone = "robots", "grey"
        elif code is None:
            label, tone = "error", "bad"
        else:
            label, tone = str(code), status_tone(code)
        try:
            p = urlsplit(url)
            path = (p.path or "/") + (f"?{p.query}" if p.query else "")
        except ValueError:
            path = url
        self.items.insert(0, (label, tone, path, time.strftime("%H:%M:%S")))
        del self.items[self.size:]
        if time.time() - self.last > 0.5:
            self.draw()

    def draw(self):
        self.last = time.time()
        rows = "".join(f'<div>{chip(lbl, tone)}<span>{ui.esc(path)}</span><span>{t}</span></div>'
                       for lbl, tone, path, t in self.items)
        self.slot.html(f'<p class="tk-card-title" style="margin-top:.4rem">Live activity</p><div class="tk-feed">{rows}</div>')


# --------------------------------------------------------------------------
# Issues dashboard (4 priority levels)
# --------------------------------------------------------------------------
def issue_ctx(state, prefix: str, df: pd.DataFrame) -> dict:
    """Issue priorities for this run and the current list of pages meant to stay out of Google (cached)."""
    text = state.get(f"{prefix}_intent_text")
    patterns = iss.parse_patterns("\n".join(iss.DEFAULT_INTENTIONAL) if text is None else text)
    key = (state.get(f"{prefix}_run_id"), len(df), tuple(patterns))
    cached = state.get(f"{prefix}_issues_cache")
    if cached and cached[0] == key:
        return cached[1]
    table = iss.issue_table(df, patterns)
    out = {"table": table, "summary": iss.summary(table, len(df)), "patterns": patterns,
           "row_priority": iss.row_priority(table, len(df))}
    state[f"{prefix}_issues_cache"] = (key, out)
    return out


def _reset_intent(prefix: str):
    st.session_state[f"{prefix}_intent_text"] = "\n".join(iss.DEFAULT_INTENTIONAL)


def issues_view(df: pd.DataFrame, rows: list, ctx: dict, ictx: dict, prefix: str, run_id, settings: dict,
                img_df, info: dict):
    state = st.session_state
    table, summ = ictx["table"], ictx["summary"]
    items = []
    for lvl in iss.LEVELS:
        part = table[table["Priority"] == lvl]
        n_urls, n_kinds = part["Row"].nunique(), part["Issue"].nunique()
        items.append({"label": lvl, "value": int(n_urls), "tone": iss.LEVEL_TONE[lvl] if n_urls else "good",
                      "tint": {"Critical": "red", "High": "orange", "Medium": "purple", "Low": "blue"}[lvl],
                      "sub": f"URLs · {n_kinds} kind{'s' if n_kinds != 1 else ''} of issue"})
    kpis(items)
    st.caption("Priority says how urgently to fix an issue: Critical first, then High, Medium and Low. Issues on "
               "pages meant to stay out of Google (thank-you, cart, login, tag pages ...) drop to Low.")
    with st.expander("Pages meant to stay out of Google", icon=":material/visibility_off:"):
        if f"{prefix}_intent_text" not in state:
            state[f"{prefix}_intent_text"] = "\n".join(iss.DEFAULT_INTENTIONAL)
        st.text_area("One per line", key=f"{prefix}_intent_text", height=180,
                     help="A word on its own matches a whole folder or page name in the address (thank-you matches "
                          "/thank-you/ and /contact/thank-you/). Anything with / ? or = is matched as plain text "
                          "(?s= matches search result pages).")
        st.button("Reset to the default list", key=f"{prefix}_intent_reset", on_click=_reset_intent, args=(prefix,))
        n_int = int(table.loc[table["Intentional"], "Row"].nunique()) if len(table) else 0
        st.caption(f"{n_int:,} URL{'s' if n_int != 1 else ''} in this crawl match{'es' if n_int == 1 else ''} the list. Noindex, robots.txt "
                   "blocks, thin content and similar issues on them count as Low. Errors (4xx, 5xx, broken links) "
                   "keep their priority.")

    if summ.empty:
        st.success("No issues found in this crawl.")
        return

    left, right = st.columns([1, 2.7])
    with left, _card("iss_cats", "Issue categories"):
        cats = summ.groupby("Category")["URLs"].size().sort_values(ascending=False)
        options = ["All issues"] + list(cats.index)
        counts = {"All issues": len(summ), **cats.to_dict()}
        cat = st.radio("Category", options, key=f"{prefix}_iss_cat_{run_id}", label_visibility="collapsed",
                       format_func=lambda o: f"{o} ({counts[o]})")
    with right, _card("iss_list", "All issues", "Tick an issue to see what it means, how to fix it and its URLs"):
        lvl_counts = summ["Priority"].value_counts()
        lv = st.pills("Priority", ["All"] + iss.LEVELS, default="All", key=f"{prefix}_iss_lvl_{run_id}",
                      label_visibility="collapsed",
                      format_func=lambda o: f"{o} ({len(summ) if o == 'All' else int(lvl_counts.get(o, 0))})") or "All"
        q = st.text_input("Search issues", key=f"{prefix}_iss_q_{run_id}", placeholder="Search issues",
                          label_visibility="collapsed")
        view = summ
        if cat != "All issues":
            view = view[view["Category"] == cat]
        if lv != "All":
            view = view[view["Priority"] == lv]
        if q.strip():
            view = view[view["Issue"].str.contains(q.strip(), case=False, regex=False)]
        view = view.reset_index(drop=True)
        shown = view.assign(Priority=view["Priority"].map(iss.LEVEL_ICON)).drop(columns=["Intentional"])
        ikey = f"{prefix}_iss_tbl_{abs(hash((cat, lv, q))) % 10**8}_{run_id}"
        event = st.dataframe(shown, width="stretch", hide_index=True, height=ui.table_height(len(shown), 400),
                             on_select="rerun", selection_mode="single-row", key=ikey,
                             column_config={"% of URLs": st.column_config.NumberColumn(format="%.1f%%"),
                                            "Issue": st.column_config.TextColumn(width="large"),
                                            "Note": st.column_config.TextColumn(width="medium")})
        sel = event.selection.rows if event and event.selection else []
    if view.empty:
        st.info("No issues match these filters.")
        return
    pick = view.iloc[sel[0]] if sel and sel[0] < len(view) else view.iloc[0]
    issue_detail(df, pick, table, prefix, run_id, ctx["graph"]["df"])
    inspector(df, rows, ctx, prefix, settings, img_df, slot="_iss")


# Issues that are about links on a page: their detail lists the links themselves, not only the pages
LINK_ISSUES = {"Broken internal links": ("Internal", "broken"), "Broken external links": ("External", "broken"),
               "Internal links to redirects": ("Internal", "redirect")}
SITEWIDE_SHARE = 0.5   # a broken link on this share of the crawled pages or more sits in the menu, header or footer
OCCURRENCE_COLS = ["Found On Page", "Link URL", "Anchor Text", "Status Code", "Result", "Final URL", "Link Type", "Nofollow"]
BY_LINK_COLS = ["Link URL", "Result", "Status Code", "Pages With This Link", "Where", "Anchor Texts", "Example Pages",
                "Final URL"]


def link_issue_rows(graph_df: pd.DataFrame, issue: str) -> pd.DataFrame:
    """Every occurrence of the links behind a link issue: the page it is on, the link, its anchor and status."""
    kind, what = LINK_ISSUES[iss.base_name(issue)]
    if graph_df is None or graph_df.empty:
        return pd.DataFrame(columns=OCCURRENCE_COLS)
    res = graph_df["Result"].astype(str)
    mask = graph_df["Link Type"].astype(str).eq(kind) & (res.map(crawl.is_broken) if what == "broken"
                                                          else res.str.startswith("Redirect ("))
    out = graph_df[mask].rename(columns={"Source Page": "Found On Page"})
    return out[OCCURRENCE_COLS].astype({"Found On Page": str, "Link URL": str}).reset_index(drop=True)


def link_issue_groups(occ: pd.DataFrame, n_pages: int) -> pd.DataFrame:
    """One row per broken (or redirecting) link URL: how many pages have it, the anchors used and where it sits."""
    if occ.empty:
        return pd.DataFrame(columns=BY_LINK_COLS)
    g = occ.groupby("Link URL", sort=False).agg(**{
        "Result": ("Result", "first"), "Status Code": ("Status Code", "first"),
        "Pages With This Link": ("Found On Page", "nunique"),
        "Anchor Texts": ("Anchor Text", lambda s: " | ".join(list(dict.fromkeys(a or "(no anchor text)" for a in s))[:5])),
        "Example Pages": ("Found On Page", lambda s: " | ".join(list(dict.fromkeys(s))[:3])),
        "Final URL": ("Final URL", "first"),
    }).reset_index()
    share = g["Pages With This Link"] / max(n_pages, 1)
    g["Where"] = [("Sitewide: menu, header or footer. Fix it once in the template" if sh >= SITEWIDE_SHARE else
                   "Many pages: probably a template or sidebar" if n >= 10 else "In the page content")
                  for sh, n in zip(share, g["Pages With This Link"])]
    return g.sort_values("Pages With This Link", ascending=False)[BY_LINK_COLS].reset_index(drop=True)


def issue_detail(df: pd.DataFrame, pick, table: pd.DataFrame, prefix: str, run_id, graph_df=None):
    state = st.session_state
    name, lvl = pick["Issue"], pick["Priority"]
    what, fix = iss.advice(name)
    rows_idx = table[(table["Issue"] == name) & (table["Priority"] == lvl)]["Row"].unique()
    with _card("iss_detail", name):
        st.html(f'<div class="tk-insp-head">{chip(lvl, iss.LEVEL_TONE[lvl])}{chip(pick["Category"], "grey")}'
                f'{chip(f"{len(rows_idx):,} URL" + ("s" if len(rows_idx) != 1 else ""), "info")}'
                + (chip("Probably intentional", "grey") if pick.get("Intentional") else "") + "</div>")
        c1, c2, c3 = st.columns(3)
        c1.markdown(f"**What it means**  \n{what}")
        c2.markdown(f"**SEO impact**  \n{iss.IMPACT[lvl]}"
                    + ("  \nThese pages look like pages meant to stay out of Google, so this is probably intentional."
                       if pick.get("Intentional") else ""))
        c3.markdown(f"**How to fix**  \n{fix}")
        if iss.base_name(name) in LINK_ISSUES:
            link_issue_view(df, name, lvl, prefix, run_id, graph_df)
            return
        cols = [c for c in ("URL", "Status Code", "Indexable", "Indexability Reason", "Title", "Crawl Depth", "Inlinks",
                            "Linked From") if c in df.columns]
        urls = df.iloc[rows_idx][cols].reset_index(drop=True).rename(columns={"Linked From": "First Found On"})
        dkey = f"{prefix}_iss_urls_{abs(hash((name, lvl))) % 10**8}_{run_id}"
        event = st.dataframe(urls, width="stretch", hide_index=True, height=ui.table_height(len(urls), 360),
                             on_select="rerun", selection_mode="single-row", key=dkey,
                             column_config={"URL": st.column_config.LinkColumn("URL", pinned=True, width="large"),
                                            "First Found On": st.column_config.LinkColumn("First Found On")})
        sel = event.selection.rows if event and event.selection else []
        if sel and sel[0] < len(urls):
            state[f"{prefix}_inspect"] = urls.iloc[sel[0]]["URL"]
        stem = re.sub(r"[^a-z0-9]+", "-", f"{lvl} {name}".lower()).strip("-")[:60]
        export = urls.assign(Issue=name, Priority=lvl, **{"How to fix": fix})
        ui.download(st, "⬇ Download these URLs (CSV)", lambda: core.to_csv_bytes(export), f"issue-{stem}.csv",
                    "text/csv", f"{prefix}_iss_dl", (run_id, name, lvl, len(urls)))
        st.caption("Tick a URL to open it in the URL Inspector below. First Found On is the page the crawl first found "
                   "the URL on.")


def link_issue_view(df: pd.DataFrame, name: str, lvl: str, prefix: str, run_id, graph_df):
    """The detail of a link issue: the broken links themselves, grouped by link and as every occurrence."""
    state = st.session_state
    occ = link_issue_rows(graph_df, name)
    if occ.empty:
        st.info("The link details are not in this run. Turn on Check every link in Crawl options and crawl again.")
        return
    n_html = int(_txt(df, "Content Type").str.contains("html").sum()) or len(df)
    groups = link_issue_groups(occ, n_html)
    sitewide = int(groups["Where"].str.startswith("Sitewide").sum())
    n_on = occ["Found On Page"].nunique()
    views_n = {"By link": f"By link ({len(groups):,} URLs)", "Every occurrence": f"Every occurrence ({len(occ):,})"}
    st.html(f'<div class="tk-insp-head">{chip(f"{len(groups):,} different link URLs", "bad")}'
            f'{chip(f"{len(occ):,} links on {n_on:,} pages", "grey")}'
            + (chip(f"{sitewide} sitewide (menu, header or footer)", "warn") if sitewide else "") + "</div>")
    if sitewide:
        st.caption("A sitewide link sits in the menu, header or footer, so one fix in the template clears it on every page.")
    v = st.segmented_control("Link view", list(views_n), default="By link", format_func=views_n.get,
                             key=f"{prefix}_iss_lv_{run_id}", label_visibility="collapsed") or "By link"
    table = groups if v == "By link" else occ
    st.dataframe(table, width="stretch", hide_index=True, height=ui.table_height(len(table), 380),
                 column_config={"Link URL": st.column_config.LinkColumn("Link URL", pinned=True, width="large"),
                                "Found On Page": st.column_config.LinkColumn("Found On Page", width="large"),
                                "Final URL": st.column_config.LinkColumn("Final URL"),
                                "Anchor Texts": st.column_config.TextColumn(width="medium"),
                                "Example Pages": st.column_config.TextColumn(width="large"),
                                "Where": st.column_config.TextColumn(width="medium")})
    stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50]
    row = st.container(horizontal=True)
    ui.download(row, "⬇ Download by link (CSV)", lambda: core.to_csv_bytes(groups), f"{stem}-by-link.csv", "text/csv",
                f"{prefix}_iss_lg", (run_id, name, len(groups)))
    ui.download(row, "⬇ Download every occurrence (CSV)", lambda: core.to_csv_bytes(occ), f"{stem}-every-occurrence.csv",
                "text/csv", f"{prefix}_iss_lo", (run_id, name, len(occ)))
    st.caption("By link: each broken URL once, with how many pages link to it, the anchor texts and example pages. "
               "Every occurrence: one row per page and link, with its anchor text, for your developer's fix list.")


# --------------------------------------------------------------------------
# Bulk downloads
# --------------------------------------------------------------------------
REDIRECT_COLS = ["URL", "Status Code", "Redirect Type", "Redirect Hops", "Final URL", "Final Status Code",
                 "Redirect Chain", "Fetch Error", "Inlinks", "Linked From"]
WORKBOOK_LINK_ROWS = 200_000   # most link rows in the audit workbook (the CSV has them all)


def redirect_table(df: pd.DataFrame) -> pd.DataFrame:
    hops = _num(df, "Redirect Hops").fillna(0)
    err = _txt(df, "Fetch Error").str.lower()
    mask = (hops > 0) | err.str.contains("loop|too many redirects", regex=True)
    out = df.loc[mask, [c for c in REDIRECT_COLS if c in df.columns]].copy()
    out.insert(1, "Kind", ["Redirect loop" if ("loop" in e or "too many" in e) else
                           ("Redirect chain" if h >= 2 else "Redirect")
                           for e, h in zip(err[mask], hops[mask])])
    return out.reset_index(drop=True)


def audit_workbook(df: pd.DataFrame, ctx: dict, ictx: dict, links_df, comp, info: dict, title: str) -> bytes:
    """One Excel file with everything: summary by priority, every result tab, redirects, links and the sitemap check."""
    from openpyxl import Workbook
    aux = ctx["aux"]
    table = df.copy()
    for col in ("Type", "URL Length", "URL Problems"):
        table[col] = aux[col]
    table["Priority"] = ictx["row_priority"].values
    n = len(df)
    numbers = {"Site health (out of 100)": health_score(df), "URLs crawled": n,
               "Indexable URLs": int((df["Indexable"] == "Yes").sum()),
               **{f"URLs with {lvl.lower()}-priority issues": int(ictx["table"].loc[ictx["table"]["Priority"] == lvl, "Row"].nunique())
                  for lvl in iss.LEVELS}}
    wb = Workbook(write_only=True)
    iss.priority_sheet(wb, title, info, numbers, ictx["summary"])
    all_cols = ["URL", "Priority", "Type", "Status Code", "Indexable", "Indexability Reason", "Title", "Meta Description",
                "H1", "Word Count", "Crawl Depth", "Inlinks", "Link Score", "Canonical URL", "Response Time (ms)",
                "Severity", "Critical", "Warnings", "Notices"]
    core._plain_sheet(wb, "All pages", table[[c for c in all_cols if c in table.columns]])
    for name in TABS:
        if name in ("Internal", "External"):
            continue
        cols, base, _ = tab_spec(name, table, aux)
        if base.sum():
            core._plain_sheet(wb, name[:31], table.loc[base, [c for c in cols if c in table.columns]])
    red = redirect_table(df)
    if len(red):
        core._plain_sheet(wb, "Redirects", red)
    if links_df is not None and not links_df.empty:
        broken = links_df[links_df["Result"].map(crawl.is_broken)]
        if len(broken):
            occ = broken.rename(columns={"Source Page": "Found On Page"})
            core._plain_sheet(wb, "Broken links by URL", link_issue_groups(occ, len(df)))
            core._plain_sheet(wb, "Broken links", occ)
    if comp is not None and not comp.empty:
        core._plain_sheet(wb, "Sitemap vs crawl", comp)
    g = ctx["graph"]["df"]
    if len(g):
        core._plain_sheet(wb, "Links", g.head(WORKBOOK_LINK_ROWS).astype(object))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def downloads_card(df: pd.DataFrame, ctx: dict, ictx: dict, links_df, comp, info: dict, prefix: str, run_id,
                   site: str = ""):
    with _card("downloads", "Downloads", "Every file opens in Excel and Google Sheets"):
        row = st.container(horizontal=True)
        stem = "site-crawl"
        ui.download(row, "⬇ Download full audit workbook (Excel)",
                    lambda: audit_workbook(df, ctx, ictx, links_df, comp, {"Site": site, **info}, "Site crawl audit"),
                    f"{stem}-audit.xlsx", core.XLSX_MIME, f"{prefix}_wb", (run_id, tuple(ictx["patterns"])), heavy=True)
        ui.download(row, "⬇ Download issues, one sheet each (Excel)",
                    lambda: iss.issues_excel(df, ictx["table"], {"Site": site, **info},
                                             {"URLs crawled": len(df), "Site health (out of 100)": health_score(df)},
                                             graph_df=ctx["graph"]["df"]),
                    f"{stem}-issues.xlsx", core.XLSX_MIME, f"{prefix}_issx", (run_id, tuple(ictx["patterns"])), heavy=True)
        g = ctx["graph"]["df"]
        if len(g):
            ui.download(row, f"⬇ Download all inlinks and outlinks ({len(g):,}, CSV)", lambda: core.to_csv_bytes(g.astype(object)),
                        f"{stem}-all-links.csv", "text/csv", f"{prefix}_alllinks", (run_id, len(g)), heavy=True)
        if links_df is not None and not links_df.empty:
            broken = links_df[links_df["Result"].map(crawl.is_broken)]
            occ = broken.rename(columns={"Source Page": "Found On Page"})
            by_url = link_issue_groups(occ, len(df))
            ui.download(row, f"⬇ Download broken links: page, link and anchor ({len(broken):,}, CSV)",
                        lambda: core.to_csv_bytes(occ), f"{stem}-broken-links.csv", "text/csv",
                        f"{prefix}_broken", (run_id, len(broken)))
            ui.download(row, f"⬇ Download broken links by URL ({len(by_url):,}, CSV)",
                        lambda: core.to_csv_bytes(by_url), f"{stem}-broken-links-by-url.csv", "text/csv",
                        f"{prefix}_broken_url", (run_id, len(by_url)))
        red = redirect_table(df)
        ui.download(row, f"⬇ Download redirect chains and loops ({len(red):,}, CSV)", lambda: core.to_csv_bytes(red),
                    f"{stem}-redirects.csv", "text/csv", f"{prefix}_redir", (run_id, len(red)))
        st.caption(f"The audit workbook has a summary by priority, every result tab, redirects, broken links, the "
                   f"sitemap check and the first {WORKBOOK_LINK_ROWS:,} links. The inlinks and outlinks CSV has every link.")
