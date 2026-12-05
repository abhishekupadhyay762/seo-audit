"""
Content clusters - one site's content in three views: the services as L1 > L2 > L3 > L4 with the links between
the levels; the blog posts as pillars, sub-pillars and cluster posts; and each service with the blog posts about it.
Case studies, resources and other pages are left out.
The engines are seo_sites.py (reading and sorting the pages), seo_structure.py (the three views) and seo_cluster.py
(topic grouping and pillars); the shared look is in seo_ui.py.
"""

import re
import time

import streamlit as st

import seo_cluster as cl
import seo_core as core
import seo_sites as ss
import seo_structure as stc
import seo_ui as ui

DESCRIPTION = (
    "Enter a website (its sitemap is read) or paste URLs. The tool finds the service pages and blog posts and shows "
    "them three ways: services as L1 > L2 > L3, blog posts as pillars and clusters, and services with their blog posts."
)
COVERS = [
    ("Services as L1 > L2 > L3 > L4", "From the breadcrumbs, menus, URL folders and links, even with flat URLs."),
    ("Links between the levels", "Service pages their parent does not link to, and the reverse, with the sentence to use."),
    ("Blog pillars and clusters", "Each blog topic's pillar guide, its sub-pillars and the posts under them."),
    ("Competing pillars", "Two guides on the same topic that compete for the same searches."),
    ("Services and blog posts", "Which posts support each service, services with no posts, posts about no service."),
    ("Only what matters", "Case studies, resources, news and other pages are left out. No API needed."),
]
SOURCES = ["The site's sitemap (recommended)", "Crawl the site", "A list of URLs"]
VIEWS = ["Services structure", "Blog clusters", "Services and blogs"]
STRICT_HELP = {
    "Loose": "Bigger topics: posts that share part of a topic are grouped together.",
    "Balanced": "The default. Works for most blogs.",
    "Strict": "Smaller, tighter topics: only posts on the same narrow subject are grouped.",
}
GRADE_COLORS = {"Strong": ui.GOOD, "Developing": ui.WARN, "Weak": ui.BAD}
LINK = st.column_config.LinkColumn
TEXT = st.column_config.TextColumn


def authority_bars(clusters, limit: int = 15):
    """One bar per cluster: its authority score, coloured by grade, the score as text too."""
    if clusters.empty:
        return
    rows = clusters.head(limit)
    bars = "".join(
        f'<div class="tk-meter"><span title="{ui.esc(r["Cluster"])}">{ui.esc(r["Cluster"][:28])}</span>'
        f'<div class="tk-meter-track" role="img" aria-label="{ui.esc(r["Cluster"])}: {r["Authority Score"]} of 100, '
        f'{r["Grade"]}"><div class="tk-meter-fill" style="width:{r["Authority Score"]}%; '
        f'background:{GRADE_COLORS.get(r["Grade"], ui.GREY)}"></div></div>'
        f'<span class="tk-meter-val">{r["Authority Score"]} / 100</span></div>'
        for _, r in rows.iterrows()
    )
    legend = "".join(f'<span><i style="background:{c}"></i>{g}</span>' for g, c in GRADE_COLORS.items())
    more = f" The first {limit} of {len(clusters):,} are shown; the table has them all." if len(clusters) > limit else ""
    st.html(f'<p class="tk-status-label">Topical authority score per blog topic.{ui.esc(more)}</p>'
            f'<div class="tk-meters" style="max-width:52rem">{bars}</div><div class="tk-legend">{legend}</div>')


def _public(df):
    return df[[c for c in df.columns if not c.startswith("_")]]


# --------------------------------------------------------------------------
# Changes made on screen (pillar, merge, move). Callbacks run before the page is drawn again.
# --------------------------------------------------------------------------
def _add_change(change):
    st.session_state.setdefault("cc_changes", []).append(change)


def _set_pillar(cid, choices_key, members):
    pick = st.session_state.get(choices_key)
    _add_change(("pillar", cid, -1 if pick == "none" else members[pick]))


def _merge(cid, other_key, ids):
    other = st.session_state.get(other_key)
    if other in ids:
        _add_change(("merge", cid, other))


def _move(page_key_, target_key):
    page, target = st.session_state.get(page_key_), st.session_state.get(target_key)
    if page is not None:
        _add_change(("move", page, "" if target == "unclustered" else target))


def _reset():
    st.session_state["cc_changes"] = []


def cluster_explorer(result: dict, model: dict):
    """One cluster at a time: its pillar, its pages, its links to add, and the controls to correct it."""
    info = result["info"]
    if not info:
        return
    st.markdown("#### Look at one topic")
    labels = {c["id"]: f"{c['name']} ({c['pages']} pages, {c['grade'].lower()} {c['authority']}/100)" for c in info}
    cid = st.selectbox("Topic", list(labels), format_func=labels.get, key="cc_pick")
    if cid not in labels:
        return
    c = next(i for i in info if i["id"] == cid)
    pages = result["pages"]
    rows = pages[pages["_c"] == cid]
    if c["pillar"] is not None:
        pillar = model["pages"][c["pillar"]]
        name = (pillar["clean_title"] or "Pillar").replace("[", "(").replace("]", ")").replace("*", "")
        st.markdown(f"**Pillar post:** [{name}]({pillar['url'].replace(')', '%29')}) ({c['pillar_how'].lower()})")
    else:
        st.warning(f"No pillar post yet. Write a complete guide on {c['name']} and link it to all {c['pages']} "
                   "posts, or choose an existing post as the pillar below.")
    parts = " · ".join(f"{k} {v:g}" for k, v in c["parts"].items())
    st.caption(f"Authority score {c['authority']}/100 ({c['grade']}): {parts}. What to do: {'; '.join(c['todo'])}.")
    cols = ["Role", "URL", "Title", "Page Type", "Words", "Topic Fit (%)", "Pillar Score", "Links To Pillar",
            "Links From Pillar", "Content Links In"]
    st.dataframe(rows[cols], width="stretch", hide_index=True, height=ui.table_height(len(rows), 380),
                 column_config={"URL": LINK("URL", pinned=True, width="medium"), "Title": TEXT(width="medium")})
    links = result["missing"][result["missing"]["_c"] == cid]
    if len(links):
        st.markdown(f"**Links to add in this topic ({len(links)})**")
        st.dataframe(_public(links).drop(columns=["Cluster"]), width="stretch", hide_index=True,
                     height=ui.table_height(len(links), 320),
                     column_config={"Add Link On": LINK("Add Link On", width="medium"),
                                    "Link To": LINK("Link To", width="medium"),
                                    "Sentence To Link From": TEXT(width="large"), "Note": TEXT(width="medium")})

    with st.expander("Correct this topic"):
        st.caption("The tool reads words, not meaning. If a topic is not right, fix it here: every table, score and "
                   "download updates. Changes last until you run a new check or change the strictness.")
        members = c["members"]
        names = {n: model["pages"][m]["clean_title"] or model["pages"][m]["url"] for n, m in enumerate(members)}
        a1, a2 = st.columns([3, 1], vertical_alignment="bottom")
        choices = ["none"] + list(names)
        a1.selectbox("Pillar post of this topic", choices, key=f"cc_pillar_{cid}",
                     format_func=lambda n: "No pillar (mark it as missing)" if n == "none" else names[n],
                     index=(members.index(c["pillar"]) + 1) if c["pillar"] is not None else 0)
        a2.button("Set pillar", key=f"cc_set_{cid}", on_click=_set_pillar, args=(cid, f"cc_pillar_{cid}", members))
        others = {i["id"]: i["name"] for i in info if i["id"] != cid}
        if others:
            b1, b2 = st.columns([3, 1], vertical_alignment="bottom")
            b1.selectbox("Merge another topic into this one", list(others), format_func=others.get, key=f"cc_merge_{cid}")
            b2.button("Merge", key=f"cc_do_merge_{cid}", on_click=_merge, args=(cid, f"cc_merge_{cid}", list(others)))
        m1, m2, m3 = st.columns([3, 2, 1], vertical_alignment="bottom")
        m1.selectbox("Move a post out of this topic", members, format_func=lambda m: model["pages"][m]["clean_title"]
                     or model["pages"][m]["url"], key=f"cc_move_page_{cid}")
        targets = {"unclustered": "No topic", **others}
        m2.selectbox("To", list(targets), format_func=targets.get, key=f"cc_move_to_{cid}")
        m3.button("Move", key=f"cc_do_move_{cid}", on_click=_move, args=(f"cc_move_page_{cid}", f"cc_move_to_{cid}"))
        if st.session_state.get("cc_changes"):
            st.button(f"Undo all my changes ({len(st.session_state['cc_changes'])})", key="cc_reset", on_click=_reset)



# --------------------------------------------------------------------------
# Services structure: changing a page's parent
# --------------------------------------------------------------------------
def _set_parent(page_key_, parent_key_):
    page, parent = st.session_state.get(page_key_), st.session_state.get(parent_key_)
    if page:
        st.session_state.setdefault("cc_parents", {})[page] = "" if parent == "top" else parent


def _reset_parents():
    st.session_state["cc_parents"] = {}


def services_section(struct: dict, sv: dict, run_id):
    n = sv["numbers"]
    ui.cards(n)
    df = sv["df"]
    if df.empty:
        st.info("No service pages were found. Check the page types under Pages left out: if services were sorted as "
                "something else, use the Content gap tool's page type table to see why, or paste the service URLs.")
        return
    tabs = st.tabs(["Structure", f"Links to add ({len(sv['links'])})", f"Industry pages ({len(sv['industries'])})"])
    with tabs[0]:
        st.dataframe(_public(df), width="stretch", hide_index=True, height=ui.table_height(len(df), 640),
                     column_config={"Service": TEXT(pinned=True, width="large"), "URL": LINK("URL", width="medium"),
                                    "Line": TEXT(width="medium"), "Issues": TEXT(width="medium")})
        st.caption("L1 is a service line, L2 a service under it, and so on. Placed By says how the level was found: "
                   "the page's breadcrumb, the site's menu, its URL folder, a link from a broader service page, or "
                   "its URL words. Linked From Parent / Links To Parent: Yes when the link is in the page text; a link "
                   "in the menu or footer only counts for less.")
    with tabs[1]:
        links = sv["links"]
        if links.empty:
            st.success("Every service page links to the page above it, and every page above links to it.")
        else:
            st.dataframe(links, width="stretch", hide_index=True, height=ui.table_height(len(links), 520),
                         column_config={"Add Link On": LINK("Add Link On", pinned=True, width="medium"),
                                        "Link To": LINK("Link To", width="medium"),
                                        "Sentence To Link From": TEXT(width="large"), "Note": TEXT(width="medium")})
            st.caption("Each service should link down to its sub-services in its text, and each sub-service up to its "
                       "parent. Add the link on the words in Anchor Text To Use, in the sentence shown.")
    with tabs[2]:
        if sv["industries"].empty:
            st.info("No industry pages were found.")
        else:
            st.dataframe(sv["industries"], width="stretch", hide_index=True,
                         column_config={"URL": LINK("URL", width="medium")})
    with st.expander("Correct the structure"):
        st.caption("If a service sits under the wrong parent, choose the right one: the tree, links and downloads update.")
        names = {r["key"]: ("    " * (r["level"] - 1)) + r["name"] for r in sv["tree"]}
        c1, c2, c3 = st.columns([3, 3, 1], vertical_alignment="bottom")
        c1.selectbox("Service page", list(names), format_func=lambda k: names[k].strip(), key=f"cc_move_svc_{run_id}")
        parents = {"top": "Top level (L1)", **{k: v.strip() for k, v in names.items()}}
        c2.selectbox("Its parent", list(parents), format_func=parents.get, key=f"cc_move_parent_{run_id}")
        c3.button("Apply", key=f"cc_move_apply_{run_id}", on_click=_set_parent,
                  args=(f"cc_move_svc_{run_id}", f"cc_move_parent_{run_id}"))
        if st.session_state.get("cc_parents"):
            st.button(f"Undo all my changes ({len(st.session_state['cc_parents'])})", key="cc_parents_reset",
                      on_click=_reset_parents)


# --------------------------------------------------------------------------
# Blog clusters
# --------------------------------------------------------------------------
def blog_section(struct: dict, bv: dict, run_id):
    result = bv.get("result")
    if result is None:
        st.info("Too few blog posts were found to group them by topic.")
        return
    ui.cards(bv["numbers"])
    authority_bars(result["clusters"])
    roles, competing = bv["roles"], bv["competing"]
    tabs = st.tabs(["Pillars and posts", f"Topics ({len(result['clusters'])})", f"Links to add ({len(result['missing'])})",
                    f"Topics without a pillar ({len(result['no_pillar'])})", f"Competing pillars ({len(competing)})",
                    f"Posts in no topic ({len(result['unclustered'])})"])
    with tabs[0]:
        st.dataframe(_public(roles), width="stretch", hide_index=True, height=ui.table_height(len(roles), 640),
                     column_config={"Post": TEXT(pinned=True, width="large"), "URL": LINK("URL", width="medium"),
                                    "Under": TEXT(width="medium")})
        st.caption("Pillar: the complete guide of a topic. Sub-pillar: a guide on a narrower part of it, linked from "
                   "the pillar (for example Web scraping under Data collection). Cluster post: a post on one question, "
                   "which should link to the pillar or sub-pillar it sits under. One topic should have one pillar.")
    with tabs[1]:
        clusters = result["clusters"]
        st.dataframe(_public(clusters), width="stretch", hide_index=True, height=ui.table_height(len(clusters), 460),
                     column_config={"Cluster": TEXT("Topic", pinned=True), "Pillar Page": LINK("Pillar Post", width="medium"),
                                    "Authority Score": st.column_config.ProgressColumn(
                                        "Authority Score", min_value=0, max_value=100, format="%d"),
                                    "Top Terms": TEXT(width="medium"), "What To Do": TEXT(width="large")})
    with tabs[2]:
        missing = result["missing"]
        if missing.empty:
            st.success("Every post links to its pillar, and every pillar links to its posts.")
        else:
            st.dataframe(_public(missing), width="stretch", hide_index=True, height=ui.table_height(len(missing), 520),
                         column_config={"Cluster": TEXT("Topic"),
                                        "Add Link On": LINK("Add Link On", pinned=True, width="medium"),
                                        "Link To": LINK("Link To", width="medium"),
                                        "Sentence To Link From": TEXT(width="large"), "Note": TEXT(width="medium")})
    with tabs[3]:
        npl = result["no_pillar"]
        if npl.empty:
            st.success("Every topic has a pillar post.")
        else:
            st.dataframe(_public(npl), width="stretch", hide_index=True, height=ui.table_height(len(npl), 420),
                         column_config={"Cluster": TEXT("Topic"),
                                        "Closest Existing Page": LINK("Closest Existing Post", width="medium"),
                                        "What To Do": TEXT(width="large"), "Cluster Pages": TEXT("Posts", width="large")})
            st.caption("Write a complete guide on the topic and link it to every post, or turn the closest post into "
                       "the guide (choose it as the pillar in Look at one topic, below).")
    with tabs[4]:
        if competing.empty:
            st.success("No two guides compete for the same topic.")
        else:
            st.dataframe(competing, width="stretch", hide_index=True,
                         column_config={"Page": LINK("Page"), "Competes With": LINK("Competes With"),
                                        "What To Do": TEXT(width="large")})
    with tabs[5]:
        un = result["unclustered"]
        if un.empty:
            st.success("Every post is in a topic.")
        else:
            st.dataframe(un, width="stretch", hide_index=True, height=ui.table_height(len(un), 420),
                         column_config={"URL": LINK("URL", pinned=True, width="medium"), "Suggestion": TEXT(width="large")})
    st.divider()
    cluster_explorer(result, struct["blog_model"])


# --------------------------------------------------------------------------
# Services and blogs
# --------------------------------------------------------------------------
def combined_section(cv: dict):
    if not len(cv.get("df", [])):
        st.info("Services and blog posts are both needed for this view.")
        return
    ui.cards(cv["numbers"])
    df, orphans = cv["df"], cv["orphans"]
    tabs = st.tabs(["By service", f"Posts about no service ({len(orphans)})"])
    with tabs[0]:
        show = st.radio("Show", ["Everything", "Services with no posts", "Posts not linking to their service"],
                        horizontal=True, key="cc_comb_show")
        view = df if show == "Everything" else (df[df["Blog Posts About It"] == 0] if show == "Services with no posts"
                                                 else df[df["Blog Posts About It"] > df["Posts Linking To It"]])
        st.dataframe(_public(view), width="stretch", hide_index=True, height=ui.table_height(len(view), 640),
                     column_config={"Service": TEXT(pinned=True, width="large"), "URL": LINK("URL", width="medium"),
                                    "Posts": TEXT(width="large"), "Post URLs": TEXT(width="large")})
        st.caption("Blog posts support a service when they are about it (matched by their text). Each post should link "
                   "to its service page, and the service page to its best posts. Services with no posts are blog "
                   "topics to write.")
    with tabs[1]:
        if orphans.empty:
            st.success("Every blog post is about one of the services.")
        else:
            st.dataframe(orphans, width="stretch", hide_index=True, height=ui.table_height(len(orphans), 420),
                         column_config={"URL": LINK("URL", pinned=True, width="medium"), "What To Do": TEXT(width="large")})


# --------------------------------------------------------------------------
# The page
# --------------------------------------------------------------------------
def _keep_strictness(key):
    st.session_state["cc_strictness"] = st.session_state.get(key, cl.DEFAULT_STRICTNESS)


def results(struct: dict):
    state = st.session_state
    run_id = state.get("cc_run_id")
    view = st.segmented_control("View", VIEWS, default=VIEWS[0], key=f"cc_view_{run_id}") or VIEWS[0]

    fixed = state.get("cc_parents", {})
    key = (run_id, tuple(sorted(fixed.items())))
    if not state.get("cc_sv") or state["cc_sv"][0] != key:
        state["cc_sv"] = (key, stc.services_view(struct, fixed))
    sv = state["cc_sv"][1]

    strictness = state.get("cc_strictness", cl.DEFAULT_STRICTNESS)
    changes = tuple(state.get("cc_changes", []))
    if state.get("cc_changes_for") != (run_id, strictness):
        state["cc_changes"], state["cc_changes_for"] = [], (run_id, strictness)
        changes = ()
    bkey = (run_id, strictness, changes)
    if not state.get("cc_bv") or state["cc_bv"][0] != bkey:
        with st.spinner("Grouping the blog posts by topic..."):
            state["cc_bv"] = (bkey, stc.blog_view(struct, strictness, list(changes)))
    bv = state["cc_bv"][1]
    ckey = key
    if not state.get("cc_cv") or state["cc_cv"][0] != ckey:
        state["cc_cv"] = (ckey, stc.combined_view(struct, sv["tree"]))
    cv = state["cc_cv"][1]

    if view == VIEWS[0]:
        services_section(struct, sv, run_id)
    elif view == VIEWS[1]:
        s1, s2 = st.columns([2, 3], vertical_alignment="bottom")
        s1.radio("Topic strictness", list(cl.STRICTNESS), index=list(cl.STRICTNESS).index(strictness), horizontal=True,
                 key=f"cc_strict_{run_id}", on_change=_keep_strictness, args=(f"cc_strict_{run_id}",),
                 help=" ".join(f"{k}: {v}" for k, v in STRICT_HELP.items()))
        s2.caption(STRICT_HELP[strictness])
        blog_section(struct, bv, run_id)
    else:
        combined_section(cv)

    with st.expander(f"Pages left out ({len(struct['left_out'])})"):
        st.caption("Only service, industry and blog pages are used here. Everything else (case studies, resources, "
                   "news, company pages, drafts, the homepage, utility and listing pages, pages that do not load) is "
                   "listed with the reason.")
        st.dataframe(struct["left_out"], width="stretch", hide_index=True,
                     height=ui.table_height(len(struct["left_out"]), 380),
                     column_config={"URL": LINK("URL", pinned=True, width="medium"), "Why": TEXT(width="medium")})

    info = {**state.get("cc_info", {}), "Blog topic strictness": strictness}
    if fixed:
        info["Service parents changed by you"] = len(fixed)
    if changes:
        info["Blog topic changes by you"] = len(changes)
    sig = (key, bkey)
    row = st.container(horizontal=True)
    ui.download(row, "\u2b07 Download Excel", lambda: stc.structure_excel(sv, bv, cv, struct["left_out"], info),
                "content-clusters.xlsx", core.XLSX_MIME, "cc_xlsx", sig, heavy=True)
    ui.download(row, "\u2b07 Download report (Word)", lambda: stc.structure_report(sv, bv, cv, info, ui.branding()),
                "content-structure-report.docx", ui.DOCX_MIME, "cc_docx", sig, heavy=True)
    st.caption("The Excel file opens in Google Sheets and the Word report in Google Docs (File > Open > Upload).")


def main():
    settings = ui.crawl_settings(show_max=False)
    ui.page_header("content-clusters", "Content clusters", DESCRIPTION)
    state = st.session_state

    with st.container(key="deck_clusters"):
        src = st.radio("Pages to read", SOURCES, horizontal=True, key="cc_src")
        target, url_text = "", ""
        if src == SOURCES[2]:
            url_text = st.text_area("URLs, one per line", height=150, key="cc_urls",
                                    placeholder="https://example.com/services/data-entry\nhttps://example.com/blog/post-1")
        else:
            target = st.text_input("Website or sitemap URL" if src == SOURCES[0] else "Start page or domain",
                                   key="cc_target", placeholder="example.com   or   https://example.com/sitemap.xml")
        f1, f2 = st.columns(2)
        include = f1.text_input("Only URLs containing", key="cc_inc", placeholder="/data-",
                                help="Separate several with commas. Leave empty for every URL.")
        exclude = f2.text_input("Skip URLs containing", key="cc_exc", placeholder="/tag/, /author/")
        c1, c2 = st.columns(2)
        svc_limit = c1.number_input("Service, industry and other pages to read (most)", 50, 10_000, 2000, step=100,
                                    key="cc_svc_limit")
        blog_limit = c2.number_input("Blog posts to read (most)", 0, 10_000, 2000, step=100, key="cc_blog_limit",
                                     help="When the site has more, posts are picked evenly.")
        st.caption("Case studies, resources, news and other pages are not read. A big site takes several minutes; "
                   "if it blocks the tool (403 or 429), lower Requests at the same time and add a Pause per request "
                   "in the sidebar.")
        go = st.button("Build content clusters", type="primary")

    work = st.container()  # progress and messages go here, so the results below keep their place
    with work:
        if go:
            urls = [u.strip() for u in re.split(r"[\n,]+", url_text or "") if u.strip()]
            urls = [core.normalize_url(u) for u in urls if core.looks_like_url(u)]
            if src != SOURCES[2] and not target.strip():
                st.warning("Enter the website or its sitemap URL.")
            elif src == SOURCES[2] and not urls:
                st.warning("Paste the URLs to read, one per line.")
            else:
                on_progress, done = ui.progress("Pages read")
                with st.spinner("Reading the sitemap and menus..."):
                    site = ss.collect(ui.session(settings), target or (urls[0] if urls else ""), settings, True,
                                      int(svc_limit), int(blog_limit), on_progress, ui.robots(settings),
                                      {SOURCES[0]: "auto", SOURCES[1]: "crawl", SOURCES[2]: "list"}[src], urls,
                                      [p.strip() for p in include.split(",") if p.strip()],
                                      [p.strip() for p in exclude.split(",") if p.strip()])
                done()
                if site["error"]:
                    st.error(site["error"])
                else:
                    with st.spinner("Building the structure..."):
                        struct = stc.build(site)
                    state["cc_struct"], state["cc_run_id"] = struct, time.time()
                    state["cc_info"] = {"Site": site["host"], "Pages from": site["source"], "URLs found": site["found"],
                                        "Pages read": site["read"], **ui.run_info(settings)}
                    for k in ("cc_sv", "cc_bv", "cc_cv", "cc_changes", "cc_changes_for", "cc_parents", "cc_strictness"):
                        state.pop(k, None)
                    for note in site["notes"]:
                        st.warning(note)
                    st.toast("Content clusters ready", icon="\u2705")

    struct = state.get("cc_struct")
    if not struct:
        ui.covers("What the report shows", COVERS)
        return
    results(struct)


if __name__ == "__main__":
    main()
