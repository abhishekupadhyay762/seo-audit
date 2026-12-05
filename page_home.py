"""
Overview - the workspace home: start an audit, see this session's crawls and open any tool.
"""

import streamlit as st

import seo_ui as ui
import seo_views as views

DESCRIPTION = "Crawl, audit and fix any website from one workspace. Start an audit below or open a tool from the menu."

START = {  # audit type -> (page file, the input that receives the address)
    "Full site crawl": ("page_crawl.py", "cr_target"),
    "Sitemap audit": ("page_sitemap.py", "sm_target"),
    "Single page audit": ("page_audit.py", "pa_url"),
}

TOOL_NOTES = {
    "Sitemap audit": "Every URL in the sitemap, sitemap problems, page checks",
    "Site crawl": "Screaming Frog-style crawl, issues, links, URL Inspector",
    "Bulk URL check": "Paste or upload URLs and check them all",
    "Page audit": "One page in depth with a score out of 100",
    "Content check": "Readability and content quality",
    "Keyword check": "Keyword use in title, H1, URL and content",
    "Competitor comparison": "Your page next to competitors, with a brief",
    "Link opportunities": "Internal links worth adding",
    "Duplicate content": "Exact and near-duplicate pages",
    "Schema check": "Structured data and rich result fields",
    "Custom search": "Find text or extract anything (XPath, CSS, regex)",
    "AI crawlers and robots.txt": "Which search and AI bots can reach the site",
    "Redirect check": "Old to new URL mapping for migrations",
    "Backlink gap": "Semrush exports: the links competitors have",
    "Staging vs live": "What changes before a redesign goes live",
    "Compare runs": "What was fixed and what is new",
    "Open a saved run": "Reopen a download without crawling again",
}


def start_audit(url: str, kind: str):
    page, key = START[kind]
    st.session_state[key] = url.strip()
    st.session_state[f"{key}_go"] = True  # the tool starts straight away
    st.switch_page(page)


def main(groups: dict):
    ui.page_header("", "SEO Audit Overview", DESCRIPTION)
    state = st.session_state
    with st.container(key="deck_home"):
        st.html(f'<div class="tk-card-head">{ui.ico("rocket_launch", "blue")}<div><p class="tk-card-title">Start a new '
                'audit</p><p class="tk-card-sub">Enter a domain or URL, choose the kind of audit and go</p></div></div>')
        with st.form("home_start", border=False):
            c1, c2, c3 = st.columns([4, 1.6, 1.1], vertical_alignment="bottom")
            url = c1.text_input("Website or URL", placeholder="https://example.com", label_visibility="collapsed")
            kind = c2.selectbox("Audit type", list(START), label_visibility="collapsed")
            go = c3.form_submit_button("Start audit", type="primary", width="stretch")
        if go:
            if url.strip():
                start_audit(url, kind)
            else:
                st.warning("Enter a domain or URL first.")

    runs = state.get("recent_crawls", [])
    last = runs[0] if runs else None
    views.kpis([
        {"label": "Site health", "value": f"{last['Health']}/100" if last else "-", "ring": last["Health"] if last else 0,
         "sub": last["Site"].split("//")[-1][:34] if last else "Run a crawl to see it", "wide": True},
        {"label": "URLs crawled", "value": last["URLs"] if last else 0, "sub": "last crawl", "icon": "travel_explore"},
        {"label": "Critical issues", "value": last["Critical"] if last else 0, "sub": "URLs, last crawl", "icon": "error",
         "tint": "red"},
        {"label": "Crawls this session", "value": len(runs), "sub": "kept until you close the tab", "icon": "history",
         "tint": "teal"},
        {"label": "Tools", "value": sum(len(p) for p in groups.values()), "sub": "no API keys needed", "icon": "build",
         "tint": "purple"},
    ])

    with st.container(key="card_home_recent"):
        st.html(f'<div class="tk-card-head">{ui.ico("history", "teal")}<div><p class="tk-card-title">Recent audits</p>'
                '<p class="tk-card-sub">Crawls run in this session. Download them from each crawl to keep them.</p></div></div>')
        if runs:
            import pandas as pd
            table = pd.DataFrame(runs).drop(columns=["_id"])
            table["Health"] = table["Health"].astype(int)
            st.dataframe(table, width="stretch", hide_index=True, height=ui.table_height(len(table), 240),
                         column_config={"Site": st.column_config.LinkColumn("Site", width="large"),
                                        "Health": st.column_config.ProgressColumn("Health", min_value=0, max_value=100,
                                                                                  format="%d")})
        else:
            st.caption("No audits yet in this session. Start one above.")

    names = [n for n in groups if n and n != "Workspace"]
    tints = ["blue", "purple", "green", "orange", "teal", "pink"]
    icons = {"Crawl & audit": "travel_explore", "Content & keywords": "article", "Technical SEO": "build",
             "Off-page": "add_link", "Compare & history": "compare_arrows"}
    cols = st.columns(3)
    for i, name in enumerate(names):
        with cols[i % 3], st.container(key=f"card_home_{i}"):
            st.html(f'<div class="tk-card-head">{ui.ico(icons.get(name, "apps"), tints[i % len(tints)])}'
                    f'<div><p class="tk-card-title">{ui.esc(name)}</p></div></div>')
            for pg in groups[name]:
                st.page_link(pg)
                note = TOOL_NOTES.get(getattr(pg, "title", ""), "")
                if note:
                    st.html(f'<p class="tk-tool-d">{ui.esc(note)}</p>')
