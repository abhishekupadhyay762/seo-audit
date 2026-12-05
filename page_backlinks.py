"""
Backlink gap - upload Semrush backlink exports for your site and up to five competitors. Finds the domains that link
to competitors but not to you, grades every link (High, Medium, Low, Spam) and works out its type (guest post,
business listing, directory ...). The work is done in seo_backlinks.py; the shared look is in seo_ui.py.
"""

import time

import pandas as pd
import streamlit as st

import seo_backlinks as bl
import seo_core as core
import seo_outreach as out
import seo_ui as ui
import seo_views as views

CONTACT_LIMIT = 150   # most sites opened per click of "Find contact pages"

DESCRIPTION = (
    "Upload the Semrush backlink exports of your site and up to five competitors. See which sites link to your "
    "competitors but not to you, how good each link is, what type of link it is and what to do to get it."
)
COVERS = [
    ("Action plan", "A short to-do list: links to build yourself, guest posts, lists to join, outreach, digital PR and "
                    "links to win back, each with steps, a pitch idea, where to start and an outreach sheet."),
    ("The gap", "Domains that link to your competitors but not to you, sorted by priority, with the link to copy."),
    ("Quality of every link", "High, Medium, Low or Spam, with the reasons in plain words."),
    ("Type of every link", "Guest post, business listing, directory, listicle, press release, forum, profile, wiki, "
                           "edu, social and more, with what to do for each."),
    ("Quick wins", "Business listings, directories and profiles your competitors have, which need no outreach."),
    ("Competitor top pages", "The competitor pages that attract the most links: ideas for linkable content."),
    ("Your spam links", "Spam domains linking to you, with a disavow file to review (only if you really need one)."),
]
EXPORT_STEPS = """
**Backlinks file (one per site, needed)**
1. In Semrush open **SEO › Backlink Analytics**, enter the domain (for example `competitor.com`, root domain) and
   click **Analyze**.
2. Open the **Backlinks** tab.
3. Choose **Active** links (leave out Lost) and turn on **1 link per domain**. A big site can have 100,000+ backlinks;
   one link per domain keeps the file small (one row for each linking domain) and the gap is counted by domain anyway.
4. Click **Export** at the top right of the table and choose **CSV** or **Excel**, with all rows (up to the limit of
   your plan).
5. Repeat for your site and each competitor (up to five).

**Referring domains file (one per site, optional but recommended)**
1. In the same report open the **Referring Domains** tab and click **Export** (CSV or Excel).
2. It adds the Authority Score of each whole linking domain, its IP address and country. The backlinks file only has
   the score of the one linking page, and Semrush gives most pages a score of 0, so the grades are much more
   accurate with these files.

Drop all the files in the box at once. The tool sees which file belongs to which site from the target URLs. The
exact button names in Semrush can change slightly over time. Ahrefs backlink exports also work.
"""
GRADES = """
- **High**: a strong site (Authority Score 20+), a dofollow link in the text, on a page with few outbound links.
- **Medium**: a real site and page, with less authority, a nofollow link or a busier page. Profiles, free blogs,
  open article sites and forums are never more than Medium, because anyone can make them.
- **Low**: a weak site (domain Authority Score under 10), an image, sitewide or form link, a page with hundreds of
  outbound links, or one warning sign (cheap new domain such as .shop or .xyz, no page title, random domain name).
- **Spam**: a link network or link-selling page, 1,000+ outbound links on a weak site, gambling, adult or pharma
  words, anchors with look-alike domains of the brand, or three or more warning signs together.

The type comes from the linking domain, the page address, its title and the link itself (for example a company
profile page that names the brand is a business listing). The **Why** columns explain every grade and type. Change
the limits at the top of `seo_backlinks.py`.
"""
NONE = "None: compare competitors only"
LINK = st.column_config.LinkColumn


def read_files(files: list) -> list:
    """Reads each uploaded file once (kept in the session by name and size)."""
    state = st.session_state
    cache = state.setdefault("bl_read", {})
    out = []
    for f in files[: bl.MAX_FILES]:
        key = (f.name, f.size)
        if key not in cache:
            try:
                cache[key] = bl.read_export(f.name, f.getvalue())
            except Exception as e:
                cache[key] = {"kind": "error", "name": f.name, "error": str(e)}
        out.append(cache[key])
    if len(files) > bl.MAX_FILES:
        st.warning(f"Only the first {bl.MAX_FILES} files are read.")
    return out


def files_table(read: list) -> pd.DataFrame:
    rows = []
    for r in read:
        if r["kind"] == "error":
            rows.append({"File": r["name"], "Type": "Could not be read", "Site": "", "Rows": None, "Note": r["error"]})
        else:
            rows.append({"File": r["name"], "Type": "Backlinks" if r["kind"] == "backlinks" else "Referring domains",
                         "Site": r["site"] or "Any site (domain scores)", "Rows": r["rows"], "Note": r["note"]})
    return pd.DataFrame(rows)


def action_plan_cached(result: dict, run_id) -> pd.DataFrame:
    """The action plan for the current topics (rebuilt only when the run or the topics change)."""
    state = st.session_state
    if f"bl_topics_{run_id}" not in state:
        state[f"bl_topics_{run_id}"] = ", ".join(out.auto_topics(result))
    topics = out.parse_topics(state[f"bl_topics_{run_id}"])
    key = (run_id, tuple(topics))
    cached = state.get("bl_plan")
    if not cached or cached[0] != key:
        state["bl_plan"] = (key, out.action_plan(result, topics))
    return state["bl_plan"][1]


def action_plan_tab(result: dict, run_id):
    state = st.session_state
    plan = action_plan_cached(result, run_id)
    st.caption("Your to-do list: every worthwhile gap domain, grouped by how the link is built, with the steps, a pitch "
               "idea and where to start. Spam, link farms, scraped pages, comments and bookmarks are left out.")
    st.text_input("Your services and topics (for the Relevance column)", key=f"bl_topics_{run_id}",
                  help="Filled in from the pages your site and your competitors get links to. Edit it: comma-separated "
                       "words or phrases, for example: data entry, document processing, claims processing.")
    if plan.empty:
        st.info("No worthwhile gap domains were found. Add more competitors or lower the gap rule.")
        return
    counts = plan["Plan"].value_counts()
    views.kpis([{"label": p, "value": int(counts.get(p, 0)), "icon": out.PLAN_INFO[p][0], "tint": out.PLAN_INFO[p][1],
                 "sub": out.PLAN_INFO[p][2]} for p in out.PLANS if p in counts or p != "Win back"])
    options = ["All"] + [p for p in out.PLANS if p in counts]
    pick = st.pills("Plan", options, default="All", key=f"bl_plan_pick_{run_id}", label_visibility="collapsed",
                    format_func=lambda o: f"{o} ({len(plan) if o == 'All' else int(counts[o]):,})") or "All"
    c1, c2, c3, c4 = st.columns(4)
    short = c1.toggle("Top 25 per plan", value=True, key=f"bl_plan_short_{run_id}",
                      help="The best 25 targets of each plan. Turn off to see every target.")
    good = c2.toggle("High and Medium quality only", value=True, key=f"bl_plan_good_{run_id}")
    dof = c3.toggle("Dofollow only", value=False, key=f"bl_plan_dof_{run_id}")
    rel = c4.toggle("Relevant only", value=False, key=f"bl_plan_rel_{run_id}",
                    help="Only targets whose page matches your services and topics (or profiles, where it is not needed).")
    view = plan
    if pick != "All":
        view = view[view["Plan"] == pick]
    if good:
        view = view[view["Quality"].isin(["High", "Medium"])]
    if dof:
        view = view[view["Follow"] == "dofollow"]
    if rel:
        view = view[view["Relevance"].isin(["High", "Medium", "Not needed"])]
    if short:
        view = out.shortlist(view, 25)
    contacts = state.get(f"bl_contacts_{run_id}")
    if contacts is not None and len(contacts):
        view = view.merge(contacts, on="Referring Domain", how="left")
    cols = ["Plan", "Referring Domain", "Score", "Effort", "Quality", "Relevance", "Link Type", "Follow",
            "Competitors Linking", "Accepts Guest Posts", "What To Do", "Pitch Idea", "Start Here", "Find Contact"] + \
        [c for c in ("Contact Page", "Write For Us Page", "Emails") if c in view.columns] + \
        ["Example Link", "Example Title", "Time", "Topics Matched", "Linked Competitors"]
    st.dataframe(view[cols], width="stretch", hide_index=True, height=ui.table_height(len(view), 520),
                 column_config={
                     "Referring Domain": st.column_config.TextColumn(pinned=True),
                     "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d", width="small"),
                     "What To Do": st.column_config.TextColumn(width="large"),
                     "Pitch Idea": st.column_config.TextColumn(width="large"),
                     "Start Here": LINK(width="small", display_text="Open site"),
                     "Find Contact": LINK(width="small", display_text="Search site"),
                     "Contact Page": LINK(width="small"), "Write For Us Page": LINK(width="small"),
                     "Example Link": LINK(width="medium")})
    st.caption(f"{len(view):,} of {len(plan):,} targets shown. Score = quality, relevance, how many competitors have the "
               "link, dofollow and how easy it is. Open the Example Link first: it shows where the competitor is linked.")

    outreach = view[~view["Plan"].eq("Build it yourself")]["Referring Domain"].unique().tolist()
    n_find = min(len(outreach), CONTACT_LIMIT)
    row = st.container(horizontal=True)
    if n_find and row.button(f"Find contact pages and e-mails for {n_find} outreach targets",
                             key=f"bl_find_contacts_{run_id}",
                             help="Opens each site's homepage (and contact page) to find the contact, write for us and "
                                  "advertise pages and any e-mail address shown. About 1-2 seconds per site."):
        on_progress, done = ui.progress("Sites checked")
        settings = {"workers": 10, "timeout": 10}
        found = out.contacts_for(outreach[:n_find], settings, on_progress)
        done()
        old = state.get(f"bl_contacts_{run_id}")
        state[f"bl_contacts_{run_id}"] = found if old is None else pd.concat(
            [old[~old["Referring Domain"].isin(found["Referring Domain"])], found], ignore_index=True)
        st.rerun()
    found_now = state.get(f"bl_contacts_{run_id}")
    n_contacts = 0 if found_now is None else len(found_now)
    info = {**bl.run_info(result), "Topics": ", ".join(out.parse_topics(state[f"bl_topics_{run_id}"])),
            "Shown": f"{pick}; {'top 25 per plan' if short else 'all targets'}"
                     f"{'; High and Medium only' if good else ''}{'; dofollow only' if dof else ''}"
                     f"{'; relevant only' if rel else ''}"}
    sheet_rows = view.drop(columns=[c for c in ("Contact Page", "Write For Us Page", "Emails", "Advertise / Partner Page",
                                                "Checked") if c in view.columns])
    ui.download(row, "⬇ Download outreach sheet (Excel)",
                lambda: out.outreach_excel(sheet_rows, info, state.get(f"bl_contacts_{run_id}")),
                f"backlink-action-plan-{(result['yours'] or 'sites').split('.')[0]}.xlsx", core.XLSX_MIME,
                "bl_plan_xlsx", (run_id, len(view), pick, short, good, dof, rel, n_contacts), heavy=True)
    ui.download(row, "⬇ Download (CSV)", lambda: core.to_csv_bytes(view[cols]), "backlink-action-plan.csv", "text/csv",
                "bl_plan_csv", (run_id, len(view), pick, short, good, dof, rel))
    st.caption("The outreach sheet has one tab per plan with Status, Date contacted and Notes columns, and opens in "
               "Google Sheets.")


def results(result: dict):
    state = st.session_state
    run_id = state.get("bl_run_id")
    nums = bl.summary_numbers(result)
    strict = f"Gap domains linking to {result['min_comps']}+ competitors (not spam)"
    cards = {"Gap domains (not spam)": nums["Gap domains (not spam)"]}
    if strict in nums:
        cards[f"Linking to {result['min_comps']}+ competitors"] = nums[strict]
    cards["High or Medium gaps"] = nums["High or Medium quality gap domains"]
    cards["Quick wins"] = nums["Quick wins"]
    if result["yours"]:
        cards["Win back"] = nums["Win back (links you lost)"]
        cards["Spam linking to you"] = nums["Spam domains linking to you"]
    ui.cards(cards)
    for s in result["sites"]:
        mix = bl.quality_mix(result, s)
        ui.status_bar(mix, bl.QUALITY_COLORS,
                      f"{s}{' (you)' if s == result['yours'] else ''}: quality of {sum(mix.values()):,} active linking domains")
    if not result["has_domain_as"]:
        st.info("The grades use the Authority Score of each linking page, because no Referring Domains export was "
                "added. Semrush gives most pages a score of 0, so add the Referring Domains exports (see How to export "
                "the files) for sharper High and Medium grades.")

    gaps = bl.gap_rows(result)
    qw = bl.quick_wins(result)
    spam = bl.your_spam(result)
    if result.get("trimmed"):
        st.caption("Files with every backlink were trimmed to the best " + str(bl.MAX_LINKS_PER_DOMAIN) + " links per "
                   "linking domain: " + "; ".join(f"{s} {a:,} of {b:,} links" for s, (b, a) in result["trimmed"].items())
                   + ". Use Semrush's 1 link per domain option for smaller files.")
    plan_all = action_plan_cached(result, run_id)
    names = [f"Action plan ({len(plan_all):,})", "Gap list", f"Quick wins ({len(qw):,})", "Sites compared",
             "Link types", "Competitor top pages"]
    if result["yours"]:
        names.append(f"Your spam links ({len(spam):,})")
    names += ["All linking domains", "All links"]
    tabs = st.tabs(names)
    site_cols = [c for c in result["gap"].columns if c in [bl._site_col(s, result["yours"]) for s in result["sites"]]]
    link_cfg = {"Example Link": LINK(width="medium"), "Links To": LINK(width="medium"),
                "Priority": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d", width="small"),
                "Referring Domain": st.column_config.TextColumn(pinned=True),
                "Action": st.column_config.TextColumn(width="large"),
                "Example Title": st.column_config.TextColumn(width="medium")}

    with tabs[0]:
        action_plan_tab(result, run_id)
    with tabs[1]:
        c1, c2, c3 = st.columns([2, 3, 2])
        qual = c1.multiselect("Quality", bl.QUALITIES, ["High", "Medium"], key=f"bl_q_{run_id}")
        skip = {t for t, (ease, _) in bl.TYPE_INFO.items() if ease == 0}
        types_here = [t for t in bl.TYPES if t in set(gaps["Link Type"])]
        kinds = c2.multiselect("Link type", types_here, [t for t in types_here if t not in skip], key=f"bl_t_{run_id}",
                               placeholder="All types")
        cats = c3.multiselect("Category", sorted(gaps["Category"].unique()), key=f"bl_c_{run_id}",
                              placeholder="All gap categories")
        c4, c5 = st.columns([1, 3])
        dofollow = c4.toggle("Dofollow only", key=f"bl_f_{run_id}")
        find = c5.text_input("Find a domain or word", key=f"bl_s_{run_id}", placeholder="for example: directory, .edu")
        view = gaps
        if qual:
            view = view[view["Quality"].isin(qual)]
        if kinds:
            view = view[view["Link Type"].isin(kinds)]
        if cats:
            view = view[view["Category"].isin(cats)]
        if dofollow:
            view = view[view["Follow"] == "dofollow"]
        if find.strip():
            f = find.strip().lower()
            view = view[view["Referring Domain"].str.contains(f, regex=False)
                        | view["Example Title"].str.lower().str.contains(f, regex=False)]
        st.caption(f"{len(view):,} of {len(gaps):,} gap domains shown. Gap: links to at least {result['min_comps']} "
                   f"competitor{'s' if result['min_comps'] != 1 else ''} and not to you. Win back: linked to you "
                   "before, still links to a competitor. Open the example link before you act on it.")
        shown = ["Referring Domain", "Priority", "Quality", "Link Type", "Category", "Competitors Linking"] + site_cols + \
            ["Authority", "Follow", "Action", "Example Link", "Example Title", "Anchor", "Links To", "Why (quality)",
             "Why (type)"]
        st.dataframe(view[shown], width="stretch", hide_index=True, height=ui.table_height(len(view), 560),
                     column_config=link_cfg)

    with tabs[2]:
        if qw.empty:
            st.info("No business listings, directories or profiles were found in the gap.")
        else:
            st.caption("Business listings, directories, profiles, app stores and press release sites your competitors "
                       "are on and you are not. Most need no outreach: create the profile with the same company name, "
                       "address and description everywhere.")
            st.dataframe(qw[["Referring Domain", "Priority", "Quality", "Link Type", "Category"] + site_cols +
                            ["Action", "Example Link", "Example Title"]],
                         width="stretch", hide_index=True, height=ui.table_height(len(qw), 520), column_config=link_cfg)

    with tabs[3]:
        ov = result["overview"]
        st.dataframe(ov, width="stretch", hide_index=True, height=ui.table_height(len(ov), 520),
                     column_config={"Measure": st.column_config.TextColumn(pinned=True)})
        st.caption("Counted by linking domain (the best link from each domain). Real domains are the ones that are not "
                   "spam.")
    with tabs[4]:
        st.dataframe(result["types"], width="stretch", hide_index=True, height=ui.table_height(len(result["types"]), 620),
                     column_config={"What to do": st.column_config.TextColumn(width="large"),
                                    "Link Type": st.column_config.TextColumn(pinned=True)})
        st.caption("Active linking domains of each type per site, and the gap domains (not spam) of each type.")
    with tabs[5]:
        tp = result["top_pages"]
        if tp.empty:
            st.info("No competitor pages with real links were found.")
        else:
            st.caption("The competitor pages with the most real (non-spam) linking domains. Better content on the same "
                       "topic gives you a reason to ask those sites for a link.")
            st.dataframe(tp, width="stretch", hide_index=True, height=ui.table_height(len(tp), 520),
                         column_config={"Page": LINK(width="large")})
    i = 6
    if result["yours"]:
        with tabs[i]:
            if spam.empty:
                st.success("No spam links to your site were found.")
            else:
                st.caption("Google says it ignores most spam links by itself. Disavow only links you or an earlier agency "
                           "built or bought, or after a manual action in Search Console. Review the disavow file before "
                           "uploading it to Google's disavow tool.")
                st.dataframe(spam, width="stretch", hide_index=True, height=ui.table_height(len(spam), 520),
                             column_config={"Source URL": LINK(width="medium"), "Target URL": LINK(width="medium")})
        i += 1
    with tabs[i]:
        g = result["gap"]
        st.caption("Every linking domain from every file, with its category: Gap, Shared, Only you, Win back or Lost.")
        st.dataframe(g, width="stretch", hide_index=True, height=ui.table_height(len(g), 560), column_config=link_cfg)
    with tabs[i + 1]:
        links = bl.all_links(result)
        st.caption(f"{len(links):,} links from all the files, one row per link, with the quality and type of each.")
        st.dataframe(links, width="stretch", hide_index=True, height=ui.table_height(len(links), 560),
                     column_config={"Source URL": LINK(width="medium"), "Target URL": LINK(width="medium")})

    brand = ui.branding()
    row = st.container(horizontal=True)
    stem = "backlink-gap" + (f"-{result['yours'].split('.')[0]}" if result["yours"] else "")
    ui.download(row, "⬇ Download Excel", lambda: bl.excel_bytes(result), f"{stem}.xlsx", core.XLSX_MIME, "bl_xlsx",
                run_id, heavy=True)
    ui.download(row, "⬇ Download report (Word)", lambda: bl.build_report(result, brand), f"{stem}-report.docx",
                ui.DOCX_MIME, "bl_docx", run_id, heavy=True)
    ui.download(row, "⬇ Download gap list (CSV)", lambda: bl.gap_csv(result), f"{stem}-gap-list.csv", "text/csv",
                "bl_csv", run_id)
    if result["yours"] and not spam.empty:
        ui.download(row, "⬇ Download disavow file (review first)", lambda: bl.disavow_text(result),
                    f"disavow-{result['yours']}.txt", "text/plain", "bl_disavow", run_id)
    st.caption("The Excel file opens in Google Sheets and Excel; the report opens in Google Docs and Word.")


def main():
    ui.page_header("backlink-gap", "Backlink gap", DESCRIPTION)
    state = st.session_state

    with st.container(key="deck_backlinks"):
        files = st.file_uploader("Semrush backlink exports (CSV or Excel): your site and up to five competitors",
                                 type=["csv", "xlsx", "xls"], accept_multiple_files=True, key="bl_files",
                                 help="One backlinks file per site. Add the Referring Domains exports too for better "
                                      "quality grades.")
        with st.expander("How to export the files from Semrush"):
            st.markdown(EXPORT_STEPS)
        with st.expander("How quality and type are decided"):
            st.markdown(GRADES)
        read = read_files(files or [])
        go = False
        if read:
            st.dataframe(files_table(read), width="stretch", hide_index=True,
                         column_config={"Rows": st.column_config.NumberColumn(format="%d")})
            sites = list(dict.fromkeys(r["site"] for r in read if r["kind"] == "backlinks"))
            if len(sites) < 2:
                st.info("Add the backlinks files of at least two sites: yours and one or more competitors.")
            else:
                c1, c2, c3 = st.columns([2, 2, 2])
                yours = c1.selectbox("Your site", sites + [NONE], index=None, placeholder="Choose your site",
                                     key="bl_yours", help="The other sites are the competitors.")
                n_comp = len(sites) - (1 if yours and yours != NONE else 0)
                n_comp = min(n_comp, bl.MAX_COMPETITORS)
                options = list(range(1, n_comp + 1))
                min_comps = c2.selectbox("Count a domain as a gap when it links to at least", options,
                                         index=min(1, len(options) - 1),
                                         format_func=lambda n: f"{n} competitor{'s' if n != 1 else ''}", key="bl_min",
                                         help="Domains that link to several competitors are the most likely to link to "
                                              "you too. Domains linking to fewer competitors are still listed, as "
                                              "'Gap (fewer competitors)'.")
                c3.write("")
                count_lost = c3.checkbox("Count lost links as links", key="bl_lost",
                                         help="Off: only active links count. Lost links are still shown, and links you "
                                              "lost are listed as 'Win back'.")
                go = st.button("Find the backlink gap", type="primary", disabled=yours is None)

    work = st.container()  # progress and messages go here, so the results below keep their place
    with work:
        if go:
            ok = [r for r in read if r["kind"] != "error"]
            mine = "" if yours == NONE else yours
            comps = [s for s in sites if s != mine]
            if len(comps) > bl.MAX_COMPETITORS:
                st.info(f"Only the first {bl.MAX_COMPETITORS} competitors are compared: "
                        + ", ".join(comps[: bl.MAX_COMPETITORS]) + ".")
                keep = set(comps[: bl.MAX_COMPETITORS]) | {mine}
                ok = [r for r in ok if r["kind"] == "domains" or r["site"] in keep]
            with st.spinner("Grading the links and finding the gap..."):
                try:
                    result = bl.analyse(ok, mine, min_comps, count_lost)
                except Exception as e:
                    st.error(f"The files could not be compared: {e}")
                    result = None
            if result is not None:
                state["bl_result"], state["bl_run_id"] = result, time.time()
                st.toast("Backlink gap ready", icon="✅")

    result = state.get("bl_result")
    if not result:
        ui.covers("What the backlink gap shows", COVERS)
        return
    results(result)


if __name__ == "__main__":
    main()
