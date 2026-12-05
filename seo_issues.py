"""
SEO Audit Toolkit - issue priorities and the Issues dashboard (used by the Site crawl)

Every check still has its own severity (Critical / Warning / Notice, used in the Excel and Word files).
On top of that, this file gives each issue a PRIORITY that says how urgently to fix it:

  Critical   stops pages being crawled or indexed, or sends visitors to errors
  High       can keep pages out of Google or split ranking signals
  Medium     weakens rankings, click-through or crawl efficiency
  Low        small improvements

The priority also looks at the page's purpose: on pages that are meant to stay out of Google (thank-you,
cart, login, tag archives ...) a noindex, a robots.txt block or thin content is expected, so those issues
drop to Low and are marked as probably intentional. The list of such pages can be edited on screen.

To change the priority of an issue, edit PRIORITY below.
"""

import io
import re
from urllib.parse import urlsplit

import pandas as pd

import seo_core as core
import seo_report as report

LEVELS = ["Critical", "High", "Medium", "Low"]
LEVEL_RANK = {lvl: i for i, lvl in enumerate(LEVELS)}
LEVEL_ICON = {"Critical": "🔴 Critical", "High": "🟠 High", "Medium": "🟡 Medium", "Low": "🔵 Low"}
LEVEL_FILL = {"Critical": "F8CBAD", "High": "FCE4D6", "Medium": "FFF2CC", "Low": "DDEBF7"}
LEVEL_TONE = {"Critical": "bad", "High": "warn", "Medium": "warn", "Low": "info"}
IMPACT = {
    "Critical": "Stops pages from being crawled or indexed, or sends visitors and Google to errors. Fix these first.",
    "High": "Can keep pages out of Google, send ranking signals to the wrong URL or hide content from Google.",
    "Medium": "Weakens rankings, click-through from search results or how efficiently Google crawls the site.",
    "Low": "A small improvement. Fix it when the more serious issues are done.",
}
INTENTIONAL_NOTE = "Probably intentional: this page is meant to stay out of Google"

# Priority by issue name (names as the checks raise them; a name with a detail in brackets matches too)
PRIORITY = {
    "Critical": [
        "5xx server error", "4xx client error", "Redirect loop / too many redirects", "Redirect to an invalid target",
        "Redirects to an error page", "Fetch failed", "Broken internal links", "Canonical points to an error page",
        "Canonical points to a noindex page", "Invalid element in <head> hides tags from Google",
    ],
    "High": [
        "Noindex", "Blocked by robots.txt", "robots.txt could not be read", "Title missing", "Multiple canonical tags",
        "Canonical points to a redirect", "Canonical points to a URL blocked by robots.txt", "Canonical chain",
        "Canonical target could not be fetched", "Non-indexable URL in the sitemap", "Not HTTPS", "Viewport tag missing",
        "Exact duplicate content", "Possibly JS-rendered", "Meta refresh redirect", "Orphan page",
        "In the sitemap, not reached by the crawl", "Unexpected status code", "Smartphone and desktop versions differ",
        "Hreflang return link missing", "Invalid hreflang code", "Hreflang alternate is broken or redirects",
        "Hreflang alternate is not indexable",
    ],
    "Medium": [
        "Duplicate title", "Duplicate meta description", "H1 missing", "H1 empty", "Thin content", "Near-duplicate content",
        "Meta description missing", "Redirect chain", "Temporary redirect", "Internal links to redirects",
        "Broken external links", "Broken images", "Mixed content", "Form sends data over http", "Multiple title tags",
        "Multiple meta descriptions", "Canonical missing", "Relative canonical URL", "Invalid JSON-LD schema",
        "Invalid element in <head>", "Indexable page missing from the sitemap", "Paginated page canonicalised to page 1",
        "Duplicate hreflang codes", "No self-referencing hreflang", "Very large HTML", "HTML could not be read",
        "Same keyword targeted by several URLs", "Keyword not in title", "Broken CSS or JavaScript files",
    ],
    "Low": [
        "Canonicalised to another URL", "URL redirects", "Images missing alt attribute", "Images without width/height",
        "Large images", "Title too long", "Title too short", "Meta description too long", "Meta description too short",
        "Multiple H1", "Heading levels skipped", "Lang attribute missing", "No schema markup",
        "Open Graph tags incomplete", "HSTS header missing", "No x-default hreflang", "Deep page",
        "Only one internal link points here", "Links with empty anchor text", "Non-HTML file",
    ],
}
_BY_NAME = {name: lvl for lvl, names in PRIORITY.items() for name in names}
_BY_SEVERITY = {core.CRITICAL: "High", core.WARNING: "Medium", core.NOTICE: "Low"}
_DETAIL = re.compile(r"\s*\([^()]*\)\s*$")

# Issues that stay serious on any page, even one meant to stay out of Google
ALWAYS_SERIOUS = {"5xx server error", "4xx client error", "Redirect loop / too many redirects", "Fetch failed",
                  "Redirect to an invalid target", "Redirects to an error page", "Broken internal links"}

# Pages meant to stay out of Google. A word on its own matches a whole folder or page name in the address
# (thank-you matches /thank-you/ and /contact/thank-you); anything with / ? or = is matched as plain text.
DEFAULT_INTENTIONAL = [
    "thank-you", "thankyou", "thanks", "cart", "checkout", "my-account", "account", "login", "log-in", "signin",
    "sign-in", "register", "wp-admin", "wp-login.php", "search", "tag", "author", "feed", "order-received",
    "unsubscribe", "print", "?s=", "add-to-cart=",
]


def base_name(name: str) -> str:
    return _DETAIL.sub("", name)


def priority_of(name: str, severity: str) -> str:
    """The priority of an issue (without the page's purpose)."""
    for key in (name, base_name(name)):
        if key in _BY_NAME:
            return _BY_NAME[key]
    for key, lvl in _BY_NAME.items():
        if name.startswith(key):
            return lvl
    return _BY_SEVERITY.get(severity, "Low")


def parse_patterns(text: str) -> list:
    return [p.strip().lower() for p in re.split(r"[\n,]+", text or "") if p.strip()]


def is_intentional(url: str, patterns: list) -> bool:
    """True when the URL looks like a page meant to stay out of Google (see DEFAULT_INTENTIONAL)."""
    if not patterns:
        return False
    low = (url or "").lower()
    try:
        p = urlsplit(low)
    except ValueError:
        return False
    segments = [s for s in p.path.split("/") if s]
    for pat in patterns:
        if any(ch in pat for ch in "/?="):
            if pat in low:
                return True
        elif pat in segments:
            return True
    return False


def issue_table(df: pd.DataFrame, patterns: list) -> pd.DataFrame:
    """One row per URL and issue: Row, URL, Issue, Severity, Priority, Intentional, Category."""
    import seo_views as views  # the categories live with the overview chart
    recs = []
    intentional_rows = {}
    for i, (url, issues) in enumerate(zip(df["URL"], df["_issues"])):
        if not issues:
            continue
        intent = intentional_rows.setdefault(i, is_intentional(url, patterns))
        for sev, name in dict.fromkeys(issues):
            lvl = priority_of(name, sev)
            planned = intent and base_name(name) not in ALWAYS_SERIOUS and lvl != "Low"
            recs.append((i, url, name, sev, "Low" if planned else lvl, planned))
    out = pd.DataFrame(recs, columns=["Row", "URL", "Issue", "Severity", "Priority", "Intentional"])
    out["Category"] = out["Issue"].map(views.issue_category) if len(out) else pd.Series(dtype=str)
    return out


def summary(issues: pd.DataFrame, total: int) -> pd.DataFrame:
    """One row per issue and priority (an issue can sit at two levels when some pages are intentional)."""
    cols = ["Priority", "Issue", "Category", "URLs", "% of URLs", "Note"]
    if issues.empty:
        return pd.DataFrame(columns=cols)
    g = (issues.groupby(["Priority", "Issue", "Category", "Intentional"], observed=True)["Row"].nunique()
         .rename("URLs").reset_index())
    g["% of URLs"] = (100 * g["URLs"] / max(total, 1)).round(1)
    g["Note"] = g["Intentional"].map({True: INTENTIONAL_NOTE, False: ""})
    g["_rank"] = g["Priority"].map(LEVEL_RANK)
    g = g.sort_values(["_rank", "URLs", "Issue"], ascending=[True, False, True])
    return g[cols + ["Intentional"]].reset_index(drop=True)


def row_priority(issues: pd.DataFrame, n_rows: int) -> pd.Series:
    """The most urgent priority on each URL ("" for no issue)."""
    out = pd.Series("", index=range(n_rows), dtype=object)
    if issues.empty:
        return out
    best = issues.assign(_r=issues["Priority"].map(LEVEL_RANK)).groupby("Row")["_r"].min()
    out.loc[best.index] = best.map(dict(enumerate(LEVELS))).values
    return out


def advice(name: str):
    """(what it means, how to fix) for an issue."""
    return report.advice_for(name)


# --------------------------------------------------------------------------
# Excel: one sheet per issue
# --------------------------------------------------------------------------
def _sheet_name(name: str, used: set) -> str:
    clean = re.sub(r"[\[\]\:\*\?\/\\]", " ", name)
    clean = re.sub(r"\s+", " ", clean).strip()[:28] or "Issue"
    out, n = clean, 2
    while out.lower() in used:
        out = f"{clean[:25]} {n}"
        n += 1
    used.add(out.lower())
    return out


def priority_sheet(wb, title: str, info: dict, numbers: dict, summ: pd.DataFrame):
    """Summary sheet with the issues by priority (coloured priority cells)."""
    from openpyxl.styles import Font, PatternFill
    ws = wb.create_sheet("Summary")
    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 58
    for col in "CDEF":
        ws.column_dimensions[col].width = 16
    ws.column_dimensions["F"].width = 50
    bold = Font(bold=True)
    ws.append([core._text_cell(ws, title, font=Font(bold=True, size=14))])
    for k, v in info.items():
        ws.append([core._text_cell(ws, k, font=bold), str(v)])
    ws.append([])
    for k, v in numbers.items():
        ws.append([core._text_cell(ws, k, font=bold), v])
    ws.append([])
    head = ["Priority", "Issue", "Category", "URLs", "% of URLs", "Note"]
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", start_color="1F4E78")
    ws.append([core._text_cell(ws, c, font=head_font, fill=head_fill) for c in head])
    for r in summ.to_dict("records"):
        ws.append([core._text_cell(ws, r["Priority"], fill=PatternFill("solid", start_color=LEVEL_FILL[r["Priority"]])),
                   core._text_cell(ws, r["Issue"]), r["Category"], int(r["URLs"]), float(r["% of URLs"]), r["Note"]])
    if summ.empty:
        ws.append(["No issues found"])
    return ws


def issues_excel(df: pd.DataFrame, issues: pd.DataFrame, info: dict, numbers: dict,
                 cols=("URL", "Status Code", "Indexable", "Indexability Reason", "Title"), graph_df=None) -> bytes:
    """Summary of the issues by priority, then one sheet per issue listing the URLs that have it.
    Link issues (broken links, links to redirects) list every link instead: the page it is on, the link, its anchor
    text and status, so the fix list is complete."""
    from openpyxl import Workbook
    import seo_views as views
    summ = summary(issues, len(df))
    wb = Workbook(write_only=True)
    priority_sheet(wb, "SEO issues by priority", info, numbers, summ)
    used = {"summary"}
    cols = [c for c in cols if c in df.columns]
    for r in summ.to_dict("records"):
        rows = issues[(issues["Issue"] == r["Issue"]) & (issues["Priority"] == r["Priority"])]["Row"].unique()
        what, fix = advice(r["Issue"])
        if base_name(r["Issue"]) in views.LINK_ISSUES and graph_df is not None and len(graph_df):
            table = views.link_issue_rows(graph_df, r["Issue"])
            pages = set(df.iloc[rows]["URL"])
            table = table[table["Found On Page"].isin(pages)].copy()
            table.insert(0, "Priority", r["Priority"])
            table["How to fix"] = fix
            core._plain_sheet(wb, _sheet_name(f"{r['Priority']} - {r['Issue']}", used), table)
            continue
        table = df.iloc[rows][cols].copy()
        table.insert(1, "Priority", r["Priority"])
        table["How to fix"] = fix
        core._plain_sheet(wb, _sheet_name(f"{r['Priority']} - {r['Issue']}", used), table)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
