"""
Content gap - your site next to up to five competitors: the services and blog topics they cover and you do not
(and industry and location pages), each placed under your own service lines. Every other kind of page is only
counted and listed. The analysis is in seo_gap.py and seo_sites.py; the shared look is in seo_ui.py.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor

import streamlit as st

import seo_core as core
import seo_gap as gap
import seo_sites as ss
import seo_ui as ui

DESCRIPTION = (
    "Enter your website and up to five competitors (three is usually enough). The tool finds every site's service "
    "pages and blog posts and shows the services and blog topics the competitors cover and you do not, placed under "
    "your own service lines."
)
COVERS = [
    ("Services gap", "Competitor services you have no page for, under your service line they belong to, with all URLs."),
    ("New service lines", "Competitor services that fit none of your lines, grouped by the competitor's own line."),
    ("Blog gap by service", "Blog posts matched to your services: how many each site has, and the posts you have no match for."),
    ("Industries and locations", "Industry and city pages the competitors have and you do not."),
    ("Everything else counted", "Case studies, resources, news, events, catalogs and other pages: counted and listed only."),
    ("Finds pages anywhere", "Reads menus, breadcrumbs, folders and schema, so services without /services/ are found too."),
]
MODES = {"Deep": "Deep: reads the pages (recommended)",
         "Quick": "Quick: URLs only (fast and rough, no menus or breadcrumbs of inner pages)"}
LINK = st.column_config.LinkColumn
TEXT = st.column_config.TextColumn


def _public(df):
    return df[[c for c in df.columns if not c.startswith("_")]]


def _labels(sites: list) -> list:
    out = []
    for s in sites:
        name = s["host"] or re.sub(r"^https?://", "", s["entered"]).split("/")[0] or "site"
        while name in out:
            name += " (2)"
        out.append(name)
    return out


def read_sites(entered: list, deep: bool, service_limit: int, blog_limit: int, settings: dict) -> list:
    """Reads every site at the same time (each site is a different server, so no site gets more requests at once
    than the sidebar allows), with one progress bar per site."""
    status = [[0, 0] for _ in entered]
    names = ["Your site" if n == 0 else f"Competitor {n}" for n in range(len(entered))]

    def work(n, raw):
        def on_progress(done, total):
            status[n][0], status[n][1] = done, total
        try:
            return ss.collect(ui.session(settings), raw, settings, deep, service_limit, blog_limit, on_progress,
                              ui.robots(settings))
        except Exception as e:  # collect() reports its own problems; this is a last safety net
            site = ss.new_site(raw)
            site["error"] = f"Could not be read ({e.__class__.__name__})."
            return site

    bars = [st.progress(0.0, text=f"{names[n]} ({raw}): reading the sitemap and menu...")
            for n, raw in enumerate(entered)]
    started = time.time()
    with ThreadPoolExecutor(max_workers=len(entered)) as pool:
        futures = [pool.submit(work, n, raw) for n, raw in enumerate(entered)]
        while not all(f.done() for f in futures):
            for n, raw in enumerate(entered):
                done, total = status[n]
                if futures[n].done():
                    bars[n].progress(1.0, text=f"{names[n]} ({raw}): done, {done:,} pages read")
                elif total:
                    eta = (time.time() - started) / max(done, 1) * (total - done)
                    bars[n].progress(min(done / total, 1.0), text=f"{names[n]} ({raw}): {done:,} of {total:,} pages "
                                     f"read, about {int(eta // 60)}m {int(eta % 60)}s left")
            time.sleep(0.5)
        sites = [f.result() for f in futures]
    for bar in bars:
        bar.empty()
    return sites


def run(your: str, comp_text: str, deep: bool, service_limit: int, blog_limit: int, settings: dict):
    state = st.session_state
    comps = [c.strip() for c in re.split(r"[\n,]+", comp_text or "") if c.strip()]
    comps = list(dict.fromkeys(comps))
    if len(comps) > gap.MAX_COMPETITORS:
        st.warning(f"Only the first {gap.MAX_COMPETITORS} competitors are compared.")
        comps = comps[:gap.MAX_COMPETITORS]
    entered = [your.strip()] + comps
    sites = read_sites(entered, deep, service_limit, blog_limit, settings)
    for n, (raw, site) in enumerate(zip(entered, sites)):
        if site["error"]:
            st.warning(f"{raw}: {site['error']}" + (" It is left out of the comparison." if n else ""))
    if sites[0]["error"] or not sites[0]["pages"]:
        st.error("Your site could not be read, so there is nothing to compare. Check the address.")
        return
    if not any(not s["error"] and s["pages"] for s in sites[1:]):
        st.error("None of the competitors could be read, so there is nothing to compare.")
        return
    labels = _labels(sites)
    state["gp_sites"], state["gp_labels"], state["gp_run_id"] = sites, labels, time.time()
    state["gp_quick"] = not deep
    state["gp_folders"] = gap.folder_table(sites, labels)
    state["gp_info"] = {"Your site": labels[0], "Competitors": ", ".join(labels[1:]),
                        "Mode": "Deep (pages read)" if deep else "Quick (URLs only)",
                        "Service pages read per site (most)": service_limit if deep else 0,
                        "Blog posts read per site (most)": blog_limit if deep else 0, **ui.run_info(settings)}
    state.pop("gp_result", None)
    st.toast("Comparison ready", icon="✅")


def results():
    state = st.session_state
    sites, labels, run_id = state["gp_sites"], state["gp_labels"], state["gp_run_id"]
    quick = state.get("gp_quick", False)
    folders = state["gp_folders"]

    with st.expander("Check and correct page types", expanded=False):
        st.caption("How each site's URLs were sorted, and why. If a group is wrong (for example a competitor's "
                   "/expertise/ folder holds services), choose the right type in Use As: every table and download "
                   "updates. Only Service, Industry, Location, Category and Blog post pages are compared.")
        st.data_editor(
            folders.drop(columns=["_site"]), key=f"gp_types_{run_id}", hide_index=True, width="stretch",
            height=ui.table_height(len(folders), 420),
            disabled=["Site", "URL Group", "Pages", "Detected As", "Mixed", "Why", "Example"],
            column_config={"Use As": st.column_config.SelectboxColumn("Use As", options=ss.ALL_TYPES, required=True),
                           "Example": LINK("Example", width="medium"), "Why": TEXT(width="medium")})
    edits = (state.get(f"gp_types_{run_id}") or {}).get("edited_rows", {})
    overrides = {}
    for i, change in edits.items():
        i = int(i)
        if "Use As" in change and 0 <= i < len(folders):
            overrides[(int(folders.iloc[i]["_site"]), folders.iloc[i]["URL Group"])] = change["Use As"]

    if quick:
        st.info("Quick mode reads only the URLs: services that are found only from menus and breadcrumbs, and blog "
                "topics, are rougher. Run Deep for the full comparison.")
    key = (run_id, tuple(sorted(overrides.items())))
    cached = state.get("gp_result")
    if not cached or cached[0] != key:
        with st.spinner("Comparing the sites..."):
            state["gp_result"] = (key, gap.analyse(sites, labels, overrides, gap.DEFAULT_STRICTNESS, quick))
    result = state["gp_result"][1]
    comps = result["comps"]
    info = dict(state.get("gp_info", {}))
    if overrides:
        info["Page types changed by you"] = len(overrides)

    nums = result["numbers"]
    ui.cards({k: nums[k] for k in ("Competitors compared", "Services missing", "New service lines",
                                   "Blog topics missing", "Competitor posts with no match", "High priority gaps")})
    st.markdown("**Pages per type**")
    st.dataframe(result["counts"], width="stretch", hide_index=True, height=ui.table_height(len(result["counts"]), 560))
    st.caption("Only the rows marked Compared are compared between the sites; the others are counted and listed in "
               "Other content. The homepage, utility and listing pages and pages that do not load are left out.")

    services, blog, posts = result["services"], result["blog"], result["posts"]
    gaps = result["gaps"]

    def n_missing(df):
        return int(df["Your Status"].isin(["Missing"]).sum()) if len(df) else 0
    extra = [t for t in ("Category",) if len(result["offers"][t])]
    names = [f"All gaps ({len(gaps):,})", f"Services gap ({n_missing(services)} missing)",
             f"Blog gap by topic ({n_missing(blog)} missing)", f"Blog gap by post ({nums['Competitor posts with no match']})",
             f"Industries ({nums['Industry pages missing']} missing)", f"Locations ({nums['Location pages missing']} missing)"]
    names += [f"Categories ({n_missing(result['offers']['Category'])} missing)" for _ in extra]
    names += ["Your service lines", f"Other content ({len(result['other']):,})", f"All pages ({len(result['pages']):,})",
              "Sites"]
    tabs = st.tabs(names)
    comp_cfg = {f"{labels[n]} Pages": TEXT(f"{labels[n]} Pages", width="large") for n in comps}
    with tabs[0]:
        if gaps.empty:
            st.success("No gaps: you cover every service and blog topic the competitors cover.")
        else:
            st.dataframe(gaps, width="stretch", hide_index=True, height=ui.table_height(len(gaps), 520),
                         column_config={"Topic": TEXT(pinned=True), "Fits Under": TEXT(width="medium"),
                                        "Example Competitor Page": LINK("Example Competitor Page", width="medium"),
                                        "Priority Score": st.column_config.ProgressColumn(
                                            "Priority Score", min_value=0, max_value=100, format="%d")})
            st.caption("Every gap in one list, highest priority first: a ready list for the content plan. Priority is "
                       "High when most competitors have it, Medium when some do, Low when one does.")
    with tabs[1]:
        if services.empty:
            st.info("No service pages were found on the competitors' sites.")
        else:
            show = st.radio("Show", ["Gaps only", "Everything"], horizontal=True, key=f"gp_sv_show_{run_id}")
            view = services if show == "Everything" else \
                services[services["Your Status"].isin(["Missing", "Possible match"])]
            st.dataframe(_public(view), width="stretch", hide_index=True, height=ui.table_height(len(view), 560),
                         column_config={"Fits Under": TEXT(pinned=True, width="medium"), "Service": TEXT(pinned=True),
                                        "Your Closest Page": LINK("Your Closest Page", width="medium"), **comp_cfg})
            st.caption("Fits Under: the line of your services this belongs to (from your menu, breadcrumbs and pages), "
                       "or New service line when it fits none of yours. Missing: you have no page for it. Possible "
                       "match: one of yours is close, check it. The Pages columns list every competitor URL.")
    with tabs[2]:
        if blog.empty:
            st.info("No blog posts were found on any of the sites.")
        else:
            cfg = {"Topic": TEXT(pinned=True), "Service Line": TEXT(width="medium"), "Your Posts": TEXT(width="large")}
            cfg.update({f"{labels[n]} Posts You Have No Match For": TEXT(width="large") for n in comps})
            cfg.update({f"{labels[n]} All Posts": TEXT(width="large") for n in [0] + list(comps)})
            st.dataframe(_public(blog), width="stretch", hide_index=True, height=ui.table_height(len(blog), 560),
                         column_config=cfg)
            st.caption("Topics are your services: each post is matched to the service it is about. The number columns "
                       "are each site's posts on it. 'No match' columns list the competitor posts that have no similar "
                       "post on your blog; the All Posts columns list every post of each site on the topic. Posts about none of your "
                       "services are grouped at the end.")
    with tabs[3]:
        if posts.empty:
            st.info("No competitor blog posts were found.")
        else:
            show = st.radio("Show", ["No match on your blog", "All competitor posts"], horizontal=True,
                            key=f"gp_po_show_{run_id}")
            view = posts if show == "All competitor posts" else posts[posts["Your Status"] == "No match on your blog"]
            st.dataframe(view, width="stretch", hide_index=True, height=ui.table_height(len(view), 560),
                         column_config={"Competitor Post": TEXT(pinned=True, width="medium"), "URL": LINK("URL"),
                                        "Your Closest Post": LINK("Your Closest Post")})
    for k, t in ((4, "Industry"), (5, "Location")):
        with tabs[k]:
            df = result["offers"][t]
            if df.empty:
                st.info(f"No {t.lower()} pages were found on any of the sites.")
            else:
                st.dataframe(_public(df), width="stretch", hide_index=True, height=ui.table_height(len(df), 460),
                             column_config={"Topic": TEXT(pinned=True), "Your Closest Page": LINK("Your Closest Page"),
                                            **comp_cfg})
    k = 6
    for t in extra:
        with tabs[k]:
            df = result["offers"][t]
            st.dataframe(_public(df), width="stretch", hide_index=True, height=ui.table_height(len(df), 460),
                         column_config={"Topic": TEXT(pinned=True), "Your Closest Page": LINK("Your Closest Page"),
                                        **comp_cfg})
        k += 1
    with tabs[k]:
        tree = result["tree"]
        if tree.empty:
            st.info("No service pages were found on your site.")
        else:
            st.dataframe(tree, width="stretch", hide_index=True, height=ui.table_height(len(tree), 520),
                         column_config={"Service": TEXT(pinned=True, width="large"), "URL": LINK("URL", width="medium")})
            st.caption("Your services as L1 > L2 > L3, from your breadcrumbs, menus, URL folders and links. Gaps are "
                       "placed under these lines. The Content clusters tool shows this tree in full, with the links "
                       "between the levels.")
    with tabs[k + 1]:
        other = result["other"]
        if other.empty:
            st.info("No other pages.")
        else:
            site_pick = st.multiselect("Sites", labels, default=labels, key=f"gp_other_sites_{run_id}")
            kinds = sorted(other["Page Type"].unique())
            type_pick = st.multiselect("Types", kinds, default=kinds, key=f"gp_other_types_{run_id}")
            view = other[other["Site"].isin(site_pick) & other["Page Type"].isin(type_pick)]
            st.dataframe(view, width="stretch", hide_index=True, height=ui.table_height(len(view), 460),
                         column_config={"URL": LINK("URL", pinned=True, width="medium"), "Title": TEXT(width="medium")})
            st.caption("Case studies, resources, news, events, catalogs, company and career pages, drafts and other "
                       "pages: counted and listed only, not compared.")
    with tabs[k + 2]:
        pages = result["pages"]
        site_pick = st.multiselect("Sites", labels, default=labels, key=f"gp_pages_sites_{run_id}")
        type_pick = st.multiselect("Types", ss.ALL_TYPES, default=ss.COMPARED, key=f"gp_pages_types_{run_id}")
        view = pages[pages["Site"].isin(site_pick) & pages["Type"].isin(type_pick)]
        st.dataframe(view, width="stretch", hide_index=True, height=ui.table_height(len(view), 520),
                     column_config={"URL": LINK("URL", pinned=True, width="medium"), "Title": TEXT(width="medium"),
                                    "Why": TEXT(width="medium")})
    with tabs[k + 3]:
        st.dataframe(_public(result["sites"]), width="stretch", hide_index=True,
                     column_config={"Address": LINK("Address"), "Notes": TEXT(width="large")})

    sig = key
    row = st.container(horizontal=True)
    ui.download(row, "⬇ Download all gaps (CSV)", lambda: core.to_csv_bytes(gaps), "content-gaps.csv", "text/csv",
                "gp_csv", sig)
    ui.download(row, "⬇ Download Excel", lambda: gap.gap_excel(result, info, _apply_use_as(folders, overrides)),
                "content-gap.xlsx", core.XLSX_MIME, "gp_xlsx", sig, heavy=True)
    ui.download(row, "⬇ Download report (Word)", lambda: gap.gap_report(result, info, ui.branding()),
                "content-gap-report.docx", ui.DOCX_MIME, "gp_docx", sig, heavy=True)
    st.caption("The Excel file opens in Google Sheets and the Word report in Google Docs (File > Open > Upload).")


def _apply_use_as(folders, overrides):
    out = folders.copy()
    for i in range(len(out)):
        k = (int(out.iloc[i]["_site"]), out.iloc[i]["URL Group"])
        if k in overrides:
            out.iat[i, out.columns.get_loc("Use As")] = overrides[k]
    return out


def main():
    settings = ui.crawl_settings(show_max=False)
    ui.page_header("content-gap", "Content gap", DESCRIPTION)

    with st.container(key="deck_gap"):
        your = st.text_input("Your website", placeholder="yoursite.com   or   https://yoursite.com/sitemap.xml",
                             key="gp_your")
        comp_text = st.text_area(f"Competitor websites, one per line ({gap.RECOMMENDED_COMPETITORS} recommended, "
                                 f"up to {gap.MAX_COMPETITORS})", height=120, key="gp_comps",
                                 placeholder="competitor-one.com\ncompetitor-two.com\ncompetitor-three.com")
        mode = st.radio("Mode", list(MODES), format_func=MODES.get, horizontal=True, key="gp_mode")
        c1, c2 = st.columns(2)
        service_limit = c1.number_input("Service, industry and other pages to read per site (most)", 50, 10_000,
                                        ss.SERVICE_LIMIT, step=100, key="gp_svc_limit",
                                        help="Read in Deep mode. Every URL in each sitemap is counted either way.")
        blog_limit = c2.number_input("Blog posts to read per site (most)", 0, 10_000, gap.BLOG_READ, step=100,
                                     key="gp_blog_limit",
                                     help=f"{gap.BLOG_READ} is enough for the blog topic gap and keeps the run short. "
                                          "When a site has more, posts are picked evenly through its sitemap; the others "
                                          "are still counted and matched by their URL words.")
        st.caption("All the sites are read at the same time. Case studies, resources, news and other pages are not "
                   "read: they are counted from the sitemap. Big sites can take 10 to 20 minutes in Deep mode; if a "
                   "site blocks the tool (403 or 429), lower Requests at the same time and add a Pause per request in "
                   "the sidebar.")
        go = st.button("Find content gaps", type="primary")

    work = st.container()  # progress and messages go here, so the results below keep their place
    with work:
        if go:
            if not your.strip():
                st.warning("Enter your website.")
            elif not comp_text.strip():
                st.warning("Enter at least one competitor website.")
            else:
                run(your, comp_text, mode == "Deep", int(service_limit), int(blog_limit), settings)

    if not st.session_state.get("gp_sites"):
        ui.covers("What the comparison shows", COVERS)
        return
    results()


if __name__ == "__main__":
    main()
