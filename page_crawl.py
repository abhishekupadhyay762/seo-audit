"""
Site crawl - start at a page, follow the internal links, check every page found.
Also compares the crawl with the sitemap and checks where every link leads.
The crawl itself is in seo_crawl.py; the results view is in seo_ui.py.
"""

import time

import streamlit as st

import pandas as pd

import seo_core as core
import seo_crawl as crawl
import seo_report as report
import seo_tech as tech
import seo_ui as ui
import seo_extra as extra
import seo_views as views

DESCRIPTION = (
    "Start at the homepage and follow internal links like a search engine. Every page found is checked, compared "
    "with the sitemap, and every link is tested."
)
COVERS = [
    ("Crawl overview", "A site health score, response codes, indexability, crawl depth, response times and the top issues to fix first."),
    ("Screaming Frog-style result tabs", "Internal, External, Response codes, URL, Page titles, Meta description, H1, H2, Content, "
                                         "Images, Canonicals, Directives, Hreflang, Pagination and Structured data, each with filters."),
    ("URL Inspector", "Tick any URL to see its details, every page linking to it (inlinks), every link on it (outlinks), "
                      "images, Google snippet preview, HTTP headers, issues and source."),
    ("Pages found by links", "Every page reachable from the start page, how many clicks deep it is and how many pages link to it."),
    ("Crawl versus sitemap", "Orphan pages that only the sitemap knows about, and indexable pages the sitemap is missing."),
    ("Broken links", "Every internal and external link that leads to an error, with the page it is on and its anchor text."),
    ("Links to redirects", "Internal links that point at a redirect instead of the final URL."),
    ("Canonical and hreflang", "Whether canonical targets and hreflang alternates answer 200, are indexable and link back."),
    ("Full on-page data", "Title, meta description, headings, content, images, schema and issues for every page."),
    ("On-page score", "A score out of 100 for every page, so you can fix the weakest pages first."),
    ("Site structure and link score", "Pages per folder and click depth, an internal link score for every page and a site diagram."),
    ("Duplicate content", "Exact and near-duplicate pages, and repeated titles, H1s and meta descriptions."),
    ("Images and security", "Optional: broken and oversized images, http files on https pages and insecure forms."),
]


def run_crawl(target: str, opts: dict, settings: dict):
    state = st.session_state
    for key in ("cr_results", "cr_final", "cr_links", "cr_comp", "cr_meta", "cr_dup", "cr_images", "cr_graph",
                "cr_views", "cr_inspect", "cr_resources_df", "cr_lt", "cr_issues_cache"):
        state.pop(key, None)
    session = ui.session(settings)
    with st.spinner("Opening the start page..."):
        start, notes, error = crawl.resolve_start(session, target, settings["timeout"])
    if error:
        st.error(error)
        return
    robots = ui.robots(settings)
    sitemap_urls, sitemap_note = [], ""
    if opts["sitemap"]:
        with st.spinner("Reading the sitemap..."):
            disc = core.discover_sitemaps(session, start, settings["timeout"])
            if not disc["error"]:
                robots.store(disc["origin"], disc["robots_status"], disc["robots_text"], disc["robots_error"])
                if disc["fallback"]:
                    sitemap_note = "No XML sitemap was found, so the crawl could not be compared with one."
                else:
                    files, entries = core.read_sitemaps(session, disc, settings["timeout"])
                    sitemap_urls = list(dict.fromkeys(e["URL"] for e in entries))
                    sitemap_note = f"{len(sitemap_urls):,} URLs read from the sitemap."

    holder = st.empty()  # the live progress card; cleared when the crawl ends
    box = holder.container(key="card_crawling")
    box.html(f'<p class="tk-card-title">Crawling {ui.esc(start)}</p>'
             '<p class="tk-card-sub">You can watch the pages arrive below. Large sites take a while.</p>')
    status = box.empty()
    feed = views.LiveFeed(box.empty(), start)
    started = time.time()

    def on_crawl(n, depth, elapsed):
        rate = n / max(elapsed, 1) * 60
        with status:
            views.kpis([
                {"label": "Pages checked", "value": n, "sub": f"of at most {opts['max_pages']:,}"},
                {"label": "Clicks from start page", "value": depth, "sub": f"of at most {opts['max_depth']}"},
                {"label": "Elapsed", "value": f"{int(elapsed // 60)}m {int(elapsed % 60):02d}s", "sub": ""},
                {"label": "Speed", "value": f"{rate:,.0f}", "sub": "pages per minute"},
            ])

    extras = {"score": opts["score"], **opts["extras"]}
    page_opts = ui.check_opts(extras, settings, robots)
    if opts.get("resources"):
        page_opts = {**page_opts, "resources": True}
    result = crawl.crawl_site(session, start, settings, robots, opts["max_pages"], opts["max_depth"],
                              opts["robots"], opts["skip_params"], on_crawl, page_opts, opts["include"], opts["exclude"],
                              on_page=feed.add, subdomains=opts.get("subdomains", False),
                              keep_params=opts.get("keep_params"))
    holder.empty()
    comp = None
    by_links = len(result["rows"])  # pages reached by following links; sitemap-only pages are added next
    if opts["sitemap"] and sitemap_urls:
        on_progress, done = ui.progress("Sitemap pages the crawl did not reach, checked")
        comp = crawl.compare_sitemap(session, result, sitemap_urls, settings, robots, on_progress, page_opts)
        done()
    rows = result["rows"]
    links_df = None
    if opts["links"]:
        links_df = ui.run_link_checks(rows, result["links"], settings, session, opts["external"])
    if opts["targets"]:
        ui.run_target_checks(rows, settings, robots, session)
    tech.apply_link_scores(rows, result["links"])
    dup, img = ui.finish_checks(rows, settings, session, extras)
    res_df = None
    if opts.get("resources"):
        on_progress, done = ui.progress("CSS and JavaScript files checked")
        res_df = crawl.check_resources(session, rows, settings, on_progress)
        done()

    state["cr_extras"] = extras
    state["cr_dup"], state["cr_images"], state["cr_resources_df"] = dup, img, res_df
    state["cr_results"] = dict(enumerate(rows))
    state["cr_run_id"] = time.time()
    state["cr_total"] = len(rows)
    state["cr_links"] = links_df
    # every link found, for the URL Inspector's inlinks and outlinks (with their status when links were checked)
    state["cr_graph"] = links_df if links_df is not None else crawl.link_table(result["links"])
    state["cr_comp"] = comp
    state["cr_info"] = {"Start page": start, **ui.run_info(settings), "Most pages": f"{opts['max_pages']:,}",
                        "Most clicks deep": opts["max_depth"], "Follows robots.txt": "Yes" if opts["robots"] else "No",
                        "Subdomains": "Yes" if opts.get("subdomains") else "No"}
    state["cr_meta"] = {"start": start, "notes": notes + ([sitemap_note] if sitemap_note else []),
                        "stopped": result["stopped"], "skipped": result["skipped"],
                        "by_links": by_links, "from_sitemap": len(rows) - by_links,
                        "minutes": round((time.time() - started) / 60, 1)}
    st.toast("Crawl complete", icon="✅")


def report_sections(comp, links_df, structure=None, dup=None, img_df=None):
    """Extra report sections. Gets the data passed in: the report is built outside the page run."""
    sections = [s for s in (tech.structure_section(structure) if structure else {},
                            tech.duplicates_section(dup) if dup else {}) if s]
    if comp is not None and not comp.empty:
        sections.append({
            "title": "Crawl compared with the sitemap",
            "intro": "Pages only the sitemap knows about (orphans) and indexable pages the sitemap does not list.",
            "header": ["Page", "Finding"],
            "rows": [[report.url_label(r["URL"]), r["Finding"]] for r in comp.head(80).to_dict("records")],
        })
    for extra in (ui.broken_link_section(links_df), ui.image_section(img_df)):
        if extra:
            sections.append(extra)
    return sections


def show_structure(df: pd.DataFrame, tables: dict):
    st.markdown("**Pages by clicks from the start page**")
    ui.depth_bars(tables["depth"])
    st.caption("Important pages should be within three clicks of the homepage. Pages found only through the sitemap "
               "(orphans) have no click depth and are not counted here.")
    st.markdown("**Folders**")
    folders = tables["folders"]
    st.dataframe(folders, width="stretch", hide_index=True, height=ui.table_height(len(folders), 400),
                 column_config={"Average Link Score": st.column_config.ProgressColumn(
                     "Average Link Score", min_value=0, max_value=100, format="%d")})
    st.markdown("**Indexable pages with the weakest internal linking**")
    st.dataframe(tables["buried"], width="stretch", hide_index=True, height=ui.table_height(len(tables["buried"]), 400),
                 column_config={"URL": st.column_config.LinkColumn("URL", pinned=True, width="medium"),
                                "Link Score": st.column_config.ProgressColumn("Link Score", min_value=0, max_value=100,
                                                                              format="%d")})
    st.caption("Link Score (0 to 100) measures how much internal linking points at a page, counting links from "
               "strongly linked pages for more (like PageRank). It compares pages within this crawl only. Nofollow "
               "links are left out. Give important pages with a low score links from the menu, hub pages or related posts.")
    st.markdown("**Site diagram**")
    limit = st.select_slider("Pages in the diagram", [50, 100, 150, 250], value=100, key="cr_tree_limit")
    depth = st.select_slider("Clicks from the start page", [1, 2, 3, 4, 5], value=3, key="cr_tree_depth")
    st.graphviz_chart(tech.crawl_tree_dot(df, limit, depth), width="stretch")
    st.caption("Each page sits under the page the crawl first found it on. Green: indexable. Amber: redirect. "
               "Red: error. Grey: not indexable (noindex, canonical elsewhere or blocked).")


DEFAULTS = {"cr_max_pages": 500, "cr_max_depth": 10, "cr_robots": True, "cr_skip_params": True,
            "cr_keep_params": "page, p, paged", "cr_sitemap": True, "cr_targets": True, "cr_check_links": True,
            "cr_external": True, "cr_score": True, "cr_opt_dup": True, "cr_opt_img": False, "cr_opt_sec": False,
            "cr_resources": False, "cr_subdomains": False, "cr_include": "", "cr_exclude": ""}


def crawl_options():
    """The Crawl options panel (a pop-up button next to Start crawl). Returns the chosen options."""
    state = st.session_state
    for key, value in DEFAULTS.items():  # first visit: the usual options
        state.setdefault(key, value)
    with st.popover("Crawl options", icon=":material/tune:", width="stretch"):
        st.selectbox("Configuration preset", list(extra.CONFIG_PRESETS), index=None, key="cr_preset",
                     placeholder="Choose a ready-made set of options", on_change=extra.apply_preset,
                     help="Quick audit: 200 pages, core checks. Full audit: every check. Blog only: /blog/ pages. "
                          "Large site: up to 10,000 pages with the slow checks off. You can change any option after.")
        c3, c4 = st.columns(2)
        max_pages = c3.number_input("Most pages to crawl", 10, 10_000, step=100, key="cr_max_pages",
                                    help="Large sites take a while. Start with a few hundred pages.")
        max_depth = c4.number_input("Most clicks from the start page", 1, 50, key="cr_max_depth")
        st.markdown("**What to check**")
        o1, o2, o3 = st.columns(3)
        check_links = o1.checkbox("Check every link", key="cr_check_links")
        external = o1.checkbox("Include external links", key="cr_external")
        check_targets = o1.checkbox("Check canonical and hreflang targets", key="cr_targets")
        add_score = o2.checkbox("Add the on-page score", key="cr_score",
                                help="A score out of 100 for every page, from the same checks as the Page audit tool.")
        use_sitemap = o2.checkbox("Compare with the sitemap", key="cr_sitemap")
        resources = o3.checkbox("Check CSS and JavaScript files", key="cr_resources",
                                help="Requests every stylesheet and script the pages load: broken, redirected and large files.")
        extras = ui.extra_checks([o2, o3, o3], "cr")
        st.markdown("**Which URLs**")
        u1, u2 = st.columns(2)
        follow_robots = u1.checkbox("Follow robots.txt", key="cr_robots",
                                    help="Pages robots.txt blocks for Googlebot are listed but not requested.")
        subdomains = u2.checkbox("Crawl subdomains too", key="cr_subdomains",
                                 help="Also follow links to blog.example.com, shop.example.com ... when starting on example.com.")
        skip_params = u1.checkbox("Skip URLs with ?parameters", key="cr_skip_params",
                                  help="Filter and sort links can create thousands of near-copies of a page.")
        keep_params = u2.text_input("...but keep these parameters", key="cr_keep_params", disabled=not skip_params,
                                    help="URLs whose parameters are all in this list are still crawled (for example "
                                         "pagination: page, p, paged). Separate with commas.")
        f1, f2 = st.columns(2)
        include = f1.text_input("Only crawl URLs containing", placeholder="/blog/", key="cr_include",
                                help="Separate several with commas. The start page is always crawled.")
        exclude = f2.text_input("Skip URLs containing", placeholder="/tag/, /author/, /cart", key="cr_exclude",
                                help="Separate several with commas. Links on skipped pages are not followed.")
    split = lambda t: [p.strip() for p in (t or "").split(",") if p.strip()]
    return {"max_pages": int(max_pages), "max_depth": int(max_depth), "robots": follow_robots,
            "skip_params": skip_params, "keep_params": split(keep_params) if skip_params else [], "sitemap": use_sitemap,
            "links": check_links, "external": external, "targets": check_targets, "score": add_score, "extras": extras,
            "include": split(include), "exclude": split(exclude), "subdomains": subdomains, "resources": resources}


def main():
    settings = ui.crawl_settings(show_max=False)
    ui.page_header("site-crawl", "Site crawl", DESCRIPTION)

    with st.container(key="deck_crawl"):
        c_form, c_opts = st.columns([6, 1.25], vertical_alignment="bottom")
        with c_form, st.form("cr_start", border=False):
            c1, c2 = st.columns([5, 1.2], vertical_alignment="bottom")
            target = c1.text_input("Start page or domain", placeholder="example.com   or   https://example.com/blog/",
                                   label_visibility="collapsed", key="cr_target")
            go = c2.form_submit_button("Start crawl", type="primary", width="stretch")
        go = go or st.session_state.pop("cr_target_go", False)  # started from the Overview page
        with c_opts:
            opts = crawl_options()
    work = st.container()  # progress and messages go here, so the results below keep their place
    with work:
        if go:
            run_crawl(target, opts, settings)

    state = st.session_state
    if not state.get("cr_results"):
        ui.covers("What the crawl covers", COVERS)
        return

    meta = state.get("cr_meta", {})
    notes = list(meta.get("notes", []))
    skipped = meta.get("skipped", {})
    if skipped.get("parameters") or skipped.get("files") or skipped.get("filtered"):
        n_par, n_file, n_filt = skipped.get("parameters", 0), skipped.get("files", 0), skipped.get("filtered", 0)
        notes.append(f"Not crawled: {n_par:,} URL{'s' if n_par != 1 else ''} with parameters, "
                     f"{n_file:,} link{'s' if n_file != 1 else ''} to files"
                     + (f", {n_filt:,} left out by your URL filters" if n_filt else "") + ".")
    if meta.get("minutes") is not None:
        notes.append("Crawl took " + (f"{meta['minutes']} min." if meta["minutes"] >= 1 else "under a minute."))
    if notes:
        st.caption(" · ".join(notes))
    if meta.get("stopped"):
        extra_note = ""
        if meta.get("from_sitemap"):
            extra_note = (f" The other {meta['from_sitemap']:,} URLs in the results come from the sitemap: they were "
                          "checked too, but not reached through links, so their inlinks and click depth are unknown.")
        st.warning("Following links: " + meta["stopped"][0].lower() + meta["stopped"][1:]
                   + " Raise the limit in Crawl options to crawl further." + extra_note)

    extras = state.get("cr_extras", {})
    groups = core.with_extras(core.CRAWL_GROUPS, **extras)
    df = ui.results_table("cr", groups)
    links_df, comp = state.get("cr_links"), state.get("cr_comp")
    dup, img_df, res_df = state.get("cr_dup"), state.get("cr_images"), state.get("cr_resources_df")
    run_id = state.get("cr_run_id")
    key = (run_id, len(df))
    if state.get("cr_structure", (None,))[0] != key:
        state["cr_structure"] = (key, tech.structure_tables(df))
    structure = state["cr_structure"][1]
    rows = [state["cr_results"][i] for i in sorted(state["cr_results"])]
    graph = state.get("cr_graph")
    ctx = views.prepare(state, "cr", df, rows, graph)
    ictx = views.issue_ctx(state, "cr", df)
    remember_run(state, meta, df)
    n_kinds = len({base for items in df["_issues"] for _, base in items})  # stays the same when priorities change
    broken_files = (crawl.image_summary(img_df)["Broken"] if img_df is not None else 0) + \
        (int(res_df["Result"].str.startswith("Broken").sum()) if res_df is not None else 0)
    names = ["Overview", f"Issues ({n_kinds:,})", "Crawl data",
             f"Links ({crawl.link_summary(links_df)['Broken']:,} broken)" if links_df is not None else "Links",
             "Site structure", ui.dup_tab_label(dup) if dup else "Duplicates",
             f"Images & files ({broken_files:,} broken)" if (img_df is not None or res_df is not None) else "Images & files",
             "Sitemap vs crawl", "Search Console", "History", "All results & downloads"]
    tabs = st.tabs(names)
    info = state.get("cr_info", {})
    with tabs[0]:
        views.overview(df, ctx, comp, meta, ictx)
    with tabs[1]:
        views.issues_view(df, rows, ctx, ictx, "cr", run_id, settings, img_df, info)
    with tabs[2]:
        views.explorer(df, ctx, "cr", run_id, links_df)
        views.inspector(df, rows, ctx, "cr", settings, img_df)
    with tabs[3]:
        extra.links_view(df, ctx, links_df, "cr", run_id, info)
    with tabs[4]:
        show_structure(df, structure)
    with tabs[5]:
        ui.duplicates_view(dup, "cr", "site-crawl", info,
                           f"Pages {tech.DUP_THRESHOLD}% or more alike count as near copies. To try another threshold, "
                           "use the Duplicate content tool.")
    with tabs[6]:
        extra.files_view(img_df, res_df, "cr", run_id, info)
    with tabs[7]:
        extra.sitemap_view(df, comp, "cr", run_id)
    with tabs[8]:
        extra.gsc_view(df, "cr", run_id)
    with tabs[9]:
        extra.history_view(df, groups, "cr", run_id)
    with tabs[10]:
        views.downloads_card(df, ctx, ictx, links_df, comp, info, "cr", run_id, site=meta.get("start", ""))
        ui.render_results(df, "cr", groups, ui.overview_cols(core.CRAWL_OVERVIEW_COLS, extras), info,
                          "site-crawl", "Site crawl", site=meta.get("start", ""),
                          report_sections=lambda: report_sections(comp, links_df, structure, dup, img_df))


def remember_run(state, meta: dict, df):
    """Keeps a short list of the crawls run in this session, for the overview's Recent crawls card."""
    runs = state.setdefault("recent_crawls", [])
    rid = state.get("cr_run_id")
    if any(r["_id"] == rid for r in runs):
        return
    runs.insert(0, {"_id": rid, "Site": meta.get("start", ""), "URLs": len(df), "Health": views.health_score(df),
                    "Critical": int((df["Severity"] == core.CRITICAL).sum()),
                    "Date": time.strftime("%d %b %Y, %H:%M", time.localtime(rid or time.time()))})
    del runs[10:]

if __name__ == "__main__":
    main()
