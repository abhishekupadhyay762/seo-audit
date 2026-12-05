"""
SEO Audit Toolkit - more Site crawl views (used by page_crawl.py)

  links_view()      internal link analysis: link counts per page, anchor text, generic anchors and a fix list
                    of broken links and links to redirects, grouped by the page they are on
  sitemap_view()    the full sitemap vs crawl report
  files_view()      images plus CSS and JavaScript files (broken, redirected, large)
  history_view()    compare this crawl with an earlier download of a crawl of the same site
  gsc_view()        add Google Search Console clicks and impressions from a Pages export (no API)
  CONFIG_PRESETS    the ready-made crawl configurations
"""

import io
import re
import zipfile

import pandas as pd
import streamlit as st

import seo_checks as checks
import seo_core as core
import seo_crawl as crawl
import seo_ui as ui
import seo_views as views

GENERIC_ANCHORS = {
    "click here", "here", "read more", "more", "learn more", "this", "link", "view more", "know more", "see more",
    "continue reading", "details", "more info", "more details", "read", "go", "find out more", "click", "view",
    "view details", "this page", "website", "page", "visit", "check it out", "explore", "discover more",
}
MANY_OUTLINKS = 150


def _anchor_key(a) -> str:
    return re.sub(r"\s+", " ", str(a or "")).strip().lower()


def _counts(idx: dict, df: pd.DataFrame, mask: pd.Series) -> dict:
    """{crawl key: number of rows of df (positions in idx) where mask is True}."""
    m = mask.to_numpy()
    return {k: int(m[v].sum()) for k, v in idx.items()}


# --------------------------------------------------------------------------
# Internal link analysis
# --------------------------------------------------------------------------
def link_tables(df: pd.DataFrame, ctx: dict) -> dict:
    g = ctx["graph"]
    gdf = g["df"]
    internal = (gdf["Link Type"] == "Internal") if len(gdf) else pd.Series(dtype=bool)
    out_int = _counts(g["by_source"], gdf, internal) if len(gdf) else {}
    out_ext = _counts(g["by_source"], gdf, ~internal) if len(gdf) else {}
    keys = df["URL"].map(crawl.crawl_key)
    anchors_to = {}
    if len(gdf):
        gi = gdf[internal]
        tgt = gi["Link URL"].astype(str).map(crawl.crawl_key)
        for k, a in zip(tgt, gi["Anchor Text"]):
            a = _anchor_key(a)
            if a:
                d = anchors_to.setdefault(k, {})
                d[a] = d.get(a, 0) + 1
    pages = pd.DataFrame({
        "URL": df["URL"],
        "Indexable": df["Indexable"],
        "Inlinks": views._num(df, "Inlinks").fillna(0).astype(int),
        "Internal Outlinks": keys.map(lambda k: out_int.get(k, 0)).astype(int),
        "External Outlinks": keys.map(lambda k: out_ext.get(k, 0)).astype(int),
        "Link Score": views._num(df, "Link Score"),
        "Crawl Depth": views._num(df, "Crawl Depth"),
        "Top Anchors Pointing Here": keys.map(lambda k: ", ".join(
            a for a, _ in sorted(anchors_to.get(k, {}).items(), key=lambda t: -t[1])[:3])),
        "Distinct Anchors": keys.map(lambda k: len(anchors_to.get(k, {}))),
    })
    anchors = pd.DataFrame(columns=["Anchor Text", "Links", "Pages Linked To", "Generic"])
    if len(gdf) and internal.any():
        gi = gdf[internal].assign(_a=gdf.loc[internal, "Anchor Text"].map(_anchor_key))
        agg = gi.groupby("_a", observed=True).agg(Links=("Link URL", "size"), Pages=("Link URL", "nunique")).reset_index()
        agg.columns = ["Anchor Text", "Links", "Pages Linked To"]
        agg["Generic"] = agg["Anchor Text"].map(lambda a: "Empty" if a == "" else ("Yes" if a in GENERIC_ANCHORS else "No"))
        agg["Anchor Text"] = agg["Anchor Text"].replace("", "(no anchor text)")
        anchors = agg.sort_values("Links", ascending=False).reset_index(drop=True)
    return {"pages": pages, "anchors": anchors, "internal": internal}


def fix_list(links_df: pd.DataFrame) -> pd.DataFrame:
    """Broken links and links to redirects, one row per page that holds them."""
    cols = ["Source Page", "Broken Internal", "Internal To Redirects", "Broken External", "Links To Fix"]
    if links_df is None or links_df.empty:
        return pd.DataFrame(columns=cols)
    res = links_df["Result"].astype(str)
    broken = res.map(crawl.is_broken)
    redirect = res.str.startswith("Redirect (")
    internal = links_df["Link Type"].astype(str) == "Internal"
    bad = links_df[broken | (redirect & internal)].assign(
        _bi=(broken & internal), _ri=(redirect & internal), _be=(broken & ~internal))
    if bad.empty:
        return pd.DataFrame(columns=cols)
    out = bad.groupby("Source Page", observed=True).agg(
        **{"Broken Internal": ("_bi", "sum"), "Internal To Redirects": ("_ri", "sum"), "Broken External": ("_be", "sum"),
           "Links To Fix": ("Link URL", lambda s: " | ".join(map(str, list(s)[:5])) + (" ..." if len(s) > 5 else ""))}
    ).reset_index()
    out["Source Page"] = out["Source Page"].astype(str)
    out["_total"] = out["Broken Internal"] * 3 + out["Broken External"] + out["Internal To Redirects"]
    return out.sort_values("_total", ascending=False).drop(columns="_total").reset_index(drop=True)


def links_view(df: pd.DataFrame, ctx: dict, links_df, prefix: str, run_id, info: dict):
    state = st.session_state
    key = (run_id, len(df), id(ctx["graph"]["df"]))
    if state.get(f"{prefix}_lt", (None,))[0] != key:
        state[f"{prefix}_lt"] = (key, link_tables(df, ctx), fix_list(links_df))
    _, t, fixes = state[f"{prefix}_lt"]
    pages, anchors = t["pages"], t["anchors"]
    n_int = int(t["internal"].sum()) if len(t["internal"]) else 0
    generic = int(anchors.loc[anchors["Generic"] != "No", "Links"].sum()) if len(anchors) else 0
    summ = crawl.link_summary(links_df) if links_df is not None else None
    views.kpis([
        {"label": "Internal links", "value": n_int, "sub": f"{int(len(ctx['graph']['df']) - n_int):,} external"},
        {"label": "Pages with one inlink", "value": int((pages["Inlinks"] == 1).sum()), "sub": "easy to lose in a redesign",
         "tone": "warn" if (pages["Inlinks"] == 1).any() else "good"},
        {"label": "Pages with no inlinks", "value": int((pages["Inlinks"] == 0).sum()), "sub": "orphans (start page excluded)",
         "tone": "bad" if (pages["Inlinks"] == 0).sum() > 1 else "good"},
        {"label": "Generic or empty anchors", "value": generic, "sub": "click here, read more ...",
         "tone": "warn" if generic else "good"},
        {"label": "Broken links", "value": summ["Broken"] if summ else "-", "sub": "Check every link was off" if not summ else
         f"{summ['To redirects']:,} to redirects", "tone": "bad" if summ and summ["Broken"] else ""},
    ])
    view = st.segmented_control("Links view", ["Pages", "Anchor text", "Fix list by page", "Every link checked"],
                                default="Pages", key=f"{prefix}_lv_{run_id}", label_visibility="collapsed") or "Pages"
    if view == "Pages":
        st.caption("Inlinks = pages linking here. Pages with few inlinks or deep in the site get less attention from "
                   "Google; link to important ones from the menu, hub pages or related posts.")
        filt = {"All": pages["URL"].notna(), "No inlinks": pages["Inlinks"] == 0, "One inlink": pages["Inlinks"] == 1,
                "Deep (4+ clicks)": pages["Crawl Depth"] > 3, "No internal outlinks (dead ends)": pages["Internal Outlinks"] == 0,
                f"Over {MANY_OUTLINKS} outlinks": pages["Internal Outlinks"] + pages["External Outlinks"] > MANY_OUTLINKS}
        pick = st.pills("Pages filter", list(filt), default="All", key=f"{prefix}_lvp_{run_id}", label_visibility="collapsed",
                        format_func=lambda o: f"{o} ({int(filt[o].sum()):,})") or "All"
        shown = pages[filt[pick]].sort_values("Inlinks")
        st.dataframe(shown, width="stretch", hide_index=True, height=360,
                     column_config={"URL": st.column_config.LinkColumn("URL", pinned=True, width="medium"),
                                    "Link Score": st.column_config.ProgressColumn("Link Score", min_value=0, max_value=100,
                                                                                  format="%d")})
        ui.download(st, "⬇ Download (CSV)", lambda: core.to_csv_bytes(shown), "internal-links-pages.csv", "text/csv",
                    f"{prefix}_lv_dl", (run_id, pick))
    elif view == "Anchor text":
        st.caption("The words used to link to pages inside the site. Descriptive anchors tell Google what the target "
                   "page is about; generic ones (click here, read more) and empty ones (image links without alt) do not.")
        filt = {"All": anchors["Generic"].notna(), "Generic": anchors["Generic"] == "Yes", "Empty": anchors["Generic"] == "Empty"}
        pick = st.pills("Anchor filter", list(filt), default="All", key=f"{prefix}_lva_{run_id}", label_visibility="collapsed",
                        format_func=lambda o: f"{o} ({int(filt[o].sum()):,})") or "All"
        shown = anchors[filt[pick]].reset_index(drop=True)
        event = st.dataframe(shown, width="stretch", hide_index=True, height=320, on_select="rerun",
                             selection_mode="single-row", key=f"{prefix}_lva_t_{pick}_{run_id}")
        sel = event.selection.rows if event and event.selection else []
        if sel and sel[0] < len(shown):
            a = shown.iloc[sel[0]]["Anchor Text"]
            a = "" if a == "(no anchor text)" else a
            g = ctx["graph"]["df"]
            hits = g[t["internal"] & (g["Anchor Text"].map(_anchor_key) == a)][["Source Page", "Link URL", "Anchor Text"]]
            st.markdown(f"**Links with the anchor “{a or '(no anchor text)'}”** ({len(hits):,})")
            st.dataframe(hits, width="stretch", hide_index=True, height=ui.table_height(len(hits), 260),
                         column_config={"Source Page": st.column_config.LinkColumn("Source Page"),
                                        "Link URL": st.column_config.LinkColumn("Link URL")})
        else:
            st.caption("Tick an anchor to see every link that uses it.")
        ui.download(st, "⬇ Download anchors (CSV)", lambda: core.to_csv_bytes(shown), "anchor-text.csv", "text/csv",
                    f"{prefix}_lva_dl", (run_id, pick))
    elif view == "Fix list by page":
        if links_df is None:
            st.info("Links were not checked. Turn on Check every link in Crawl options and crawl again.")
            return
        st.caption("Each page that holds broken links or internal links to redirects, worst first. Edit these pages "
                   "to point the links straight at working, final URLs.")
        if fixes.empty:
            st.success("No broken links and no internal links to redirects.")
            return
        st.dataframe(fixes, width="stretch", hide_index=True, height=360,
                     column_config={"Source Page": st.column_config.LinkColumn("Source Page", pinned=True, width="medium"),
                                    "Links To Fix": st.column_config.TextColumn(width="large")})
        ui.download(st, "⬇ Download fix list (CSV)", lambda: core.to_csv_bytes(fixes), "links-fix-list.csv", "text/csv",
                    f"{prefix}_lvf_dl", run_id)
    else:
        if links_df is None:
            st.info("Links were not checked. Turn on Check every link in Crawl options and crawl again.")
        else:
            ui.links_view(links_df, prefix, "site-crawl", info)


# --------------------------------------------------------------------------
# Sitemap vs crawl
# --------------------------------------------------------------------------
SITEMAP_NOTES = {
    "In the sitemap, no internal links (orphan)": "No crawled page links here. Link to it from a related page, or "
                                                  "remove it from the sitemap if it is no longer needed.",
    "Indexable, missing from the sitemap": "Add it to the sitemap so Google finds and recrawls it.",
    "Redirect in the sitemap": "List the final URL instead of the redirect.",
    "Broken URL in the sitemap": "Remove it from the sitemap, or restore the page.",
    "Noindex URL in the sitemap": "Remove it from the sitemap, or remove the noindex if the page should rank.",
    "Canonicalised URL in the sitemap": "List the canonical URL instead.",
    "Blocked by robots.txt, in the sitemap": "Remove it from the sitemap, or allow it in robots.txt.",
}


def sitemap_findings(df: pd.DataFrame, comp) -> pd.DataFrame:
    rows = []
    in_sm = views._txt(df, "In Sitemap") == "Yes"
    reason = views._txt(df, "Indexability Reason")
    hops = views._num(df, "Redirect Hops").fillna(0)
    final = views._num(df, "Final Status Code")
    for i in df.index[in_sm]:
        r = df.loc[i]
        if r.get("Robots.txt") == "Blocked":
            f = "Blocked by robots.txt, in the sitemap"
        elif hops[i] > 0:
            f = "Redirect in the sitemap"
        elif pd.isna(final[i]) or final[i] >= 400:
            f = "Broken URL in the sitemap"
        elif reason[i].startswith("Noindex"):
            f = "Noindex URL in the sitemap"
        elif r.get("Canonical Status") == "Different":
            f = "Canonicalised URL in the sitemap"
        else:
            continue
        rows.append((f, r["URL"], r.get("Status Code"), reason[i], r.get("Canonical URL", "") or r.get("Final URL", "")))
    if comp is not None and not comp.empty:
        for c in comp.to_dict("records"):
            f = c["Finding"]
            if f.startswith(("Orphan", "In the sitemap")):
                f = "In the sitemap, no internal links (orphan)"
            elif f.startswith("Found by the crawl"):
                f = "Indexable, missing from the sitemap"
            rows.append((f, c["URL"], c.get("Status Code"), "" if c.get("Indexable") == "Yes" else "Not indexable", ""))
    out = pd.DataFrame(rows, columns=["Finding", "URL", "Status Code", "Indexability Reason", "Canonical or Final URL"])
    out["What to do"] = out["Finding"].map(SITEMAP_NOTES)
    return out.drop_duplicates(["Finding", "URL"]).reset_index(drop=True)


def sitemap_view(df: pd.DataFrame, comp, prefix: str, run_id):
    if comp is None and not (views._txt(df, "In Sitemap") == "Yes").any():
        st.info("The crawl was not compared with a sitemap. Turn on Compare with the sitemap in Crawl options and crawl again.")
        return
    f = sitemap_findings(df, comp)
    in_sm = int((views._txt(df, "In Sitemap") == "Yes").sum())
    views.kpis([{"label": "Sitemap URLs crawled", "value": in_sm, "sub": "found in both"}] + [
        {"label": k, "value": int((f["Finding"] == k).sum()), "sub": "",
         "tone": "bad" if (f["Finding"] == k).any() else "good"} for k in list(SITEMAP_NOTES)[:5]])
    if f.empty:
        st.success("The sitemap and the crawl agree: every sitemap URL is linked, indexable and answers 200, and "
                   "every indexable page is in the sitemap.")
        return
    counts = f["Finding"].value_counts()
    options = ["All"] + [k for k in SITEMAP_NOTES if k in counts]
    pick = st.pills("Finding", options, default="All", key=f"{prefix}_smf_{run_id}", label_visibility="collapsed",
                    format_func=lambda o: f"{o} ({len(f) if o == 'All' else int(counts[o]):,})") or "All"
    shown = f if pick == "All" else f[f["Finding"] == pick]
    st.dataframe(shown, width="stretch", hide_index=True, height=360,
                 column_config={"URL": st.column_config.LinkColumn("URL", pinned=True, width="medium"),
                                "Canonical or Final URL": st.column_config.LinkColumn("Canonical or Final URL"),
                                "What to do": st.column_config.TextColumn(width="large")})
    ui.download(st, "⬇ Download sitemap findings (CSV)", lambda: core.to_csv_bytes(shown), "sitemap-vs-crawl.csv",
                "text/csv", f"{prefix}_smf_dl", (run_id, pick))


# --------------------------------------------------------------------------
# Images and CSS / JavaScript files
# --------------------------------------------------------------------------
def files_view(img_df, res_df, prefix: str, run_id, info: dict):
    if img_df is None and res_df is None:
        st.info("Images and files were not checked. Turn on Check images and/or Check CSS and JavaScript files in "
                "Crawl options and crawl again.")
        return
    kinds = [k for k, d in (("Images", img_df), ("CSS and JavaScript", res_df)) if d is not None]
    kind = st.segmented_control("Files", kinds, default=kinds[0], key=f"{prefix}_fv_{run_id}",
                                label_visibility="collapsed") or kinds[0]
    if kind == "Images":
        ui.images_view(img_df, prefix, "site-crawl", info)
        return
    res = res_df
    views.kpis([{"label": "Files checked", "value": len(res), "sub": f"{int((res['Type'] == 'CSS').sum()):,} CSS, "
                 f"{int((res['Type'] == 'JavaScript').sum()):,} JavaScript"},
                {"label": "Broken", "value": int(res["Result"].str.startswith("Broken").sum()), "sub": "missing or erroring",
                 "tone": "bad" if res["Result"].str.startswith("Broken").any() else "good"},
                {"label": "Large", "value": int(res["Result"].str.startswith("Large").sum()), "sub": "slow to load",
                 "tone": "warn" if res["Result"].str.startswith("Large").any() else "good"},
                {"label": "Total size", "value": f"{float(res['Size (KB)'].fillna(0).sum()) / 1024:,.1f} MB", "sub": "all files once"}])
    filt = {"All": res["Result"].notna(), "Problems": res["Result"] != "OK", "CSS": res["Type"] == "CSS",
            "JavaScript": res["Type"] == "JavaScript"}
    pick = st.pills("File filter", list(filt), default="All", key=f"{prefix}_fvp_{run_id}", label_visibility="collapsed",
                    format_func=lambda o: f"{o} ({int(filt[o].sum()):,})") or "All"
    shown = res[filt[pick]].drop(columns=["_pages"])
    st.dataframe(shown, width="stretch", hide_index=True, height=360,
                 column_config={"Resource": st.column_config.LinkColumn("Resource", pinned=True, width="large"),
                                "Example Page": st.column_config.LinkColumn("Example Page")})
    ui.download(st, "⬇ Download files (CSV)", lambda: core.to_csv_bytes(shown), "css-js-files.csv", "text/csv",
                f"{prefix}_fv_dl", (run_id, pick))


# --------------------------------------------------------------------------
# History: compare with an earlier crawl
# --------------------------------------------------------------------------
class _Named(io.BytesIO):
    def __init__(self, data: bytes, name: str):
        super().__init__(data)
        self.name = name


def _health_of(frame: pd.DataFrame):
    if "Severity" not in frame.columns or frame.empty:
        return None
    sev = frame["Severity"].astype(str).str.replace(r"^\W+\s*", "", regex=True)
    crit, warn = int((sev == core.CRITICAL).sum()), int((sev == core.WARNING).sum())
    return max(0, round(100 * (len(frame) - crit - 0.5 * warn) / len(frame)))


def history_view(df: pd.DataFrame, groups: dict, prefix: str, run_id):
    state = st.session_state
    st.caption("Upload the CSV, Excel or full audit workbook you downloaded from an earlier crawl of this site to see "
               "what was fixed, what is new and how site health moved. Keep one download per month to track progress.")
    file = st.file_uploader("An earlier crawl download (CSV or Excel)", type=["csv", "xlsx"], key=f"{prefix}_hist_file")
    if file is None:
        return
    try:
        before = checks.load_export(file)
        current = core.visible(df)
        after = checks.load_export(_Named(core.to_csv_bytes(current, [c for c in core.all_cols(groups) if c in current.columns]),
                                          "current.csv"))
        res = checks.compare_runs(before, after)
    except Exception as e:
        st.error(f"This file could not be compared: {e}")
        return
    n = res["numbers"]
    hb, ha = _health_of(before), _health_of(after)
    views.kpis([
        {"label": "Site health", "value": f"{ha}" if ha is not None else "-",
         "sub": f"was {hb} ({ha - hb:+d})" if hb is not None and ha is not None else "",
         "tone": ("good" if ha >= hb else "bad") if hb is not None and ha is not None else ""},
        {"label": "URLs", "value": n["URLs after"], "sub": f"was {n['URLs before']:,}"},
        {"label": "New URLs", "value": n["New URLs"], "sub": "not in the earlier crawl"},
        {"label": "Removed URLs", "value": n["Removed URLs"], "sub": "only in the earlier crawl"},
        {"label": "Issues fixed", "value": n["Issues fixed"], "sub": "on URLs in both", "tone": "good"},
        {"label": "New issues", "value": n["New issues"], "sub": "on URLs in both", "tone": "bad" if n["New issues"] else "good"},
    ])
    v = st.segmented_control("History view", ["Issue trend", "Changed URLs", "All changes", "New URLs", "Removed URLs"],
                             default="Issue trend", key=f"{prefix}_hv_{run_id}", label_visibility="collapsed") or "Issue trend"
    table = {"Issue trend": res["trend"], "Changed URLs": res["per_url"], "All changes": res["changes"],
             "New URLs": res["added"], "Removed URLs": res["removed"]}[v]
    if v == "Issue trend":
        table = table.assign(Direction=table["Change"].map(lambda c: "Better" if c < 0 else ("Worse" if c > 0 else "Same")))
    st.dataframe(table, width="stretch", hide_index=True, height=360,
                 column_config={"URL": st.column_config.LinkColumn("URL", pinned=True, width="medium")})
    row = st.container(horizontal=True)
    ui.download(row, "⬇ Download comparison (Excel)",
                lambda: checks.compare_excel_bytes(res, {"Earlier crawl": file.name, "This crawl": "Current results"}),
                "crawl-comparison.xlsx", core.XLSX_MIME, f"{prefix}_hist_xlsx", (run_id, file.name), heavy=True)


# --------------------------------------------------------------------------
# Google Search Console Pages export (no API)
# --------------------------------------------------------------------------
GSC_NAMES = {"top pages": "URL", "pages": "URL", "page": "URL", "url": "URL", "clicks": "Clicks",
             "impressions": "Impressions", "ctr": "CTR", "position": "Position"}


def read_gsc(file) -> pd.DataFrame:
    """Reads a Search Console Performance > Pages export: the CSV, the Excel file or the zip of CSVs."""
    raw, name = file.getvalue(), file.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            pick = next((n for n in z.namelist() if n.lower().endswith("pages.csv")), None)
            if pick is None:
                raise ValueError("the zip has no Pages.csv. Export Performance > Pages from Search Console.")
            df = pd.read_csv(io.BytesIO(z.read(pick)), encoding="utf-8-sig")
    elif name.endswith(".xlsx"):
        xl = pd.ExcelFile(io.BytesIO(raw))
        sheet = next((s for s in xl.sheet_names if s.lower() == "pages"), xl.sheet_names[0])
        df = xl.parse(sheet)
    else:
        df = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    df = df.rename(columns={c: GSC_NAMES.get(str(c).strip().lower(), c) for c in df.columns})
    if "URL" not in df.columns or "Impressions" not in df.columns:
        raise ValueError("this is not a Pages export (it needs the Top pages and Impressions columns).")
    for c in ("Clicks", "Impressions", "Position"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    if "CTR" in df.columns:
        df["CTR"] = pd.to_numeric(df["CTR"].astype(str).str.rstrip("%"), errors="coerce")
        if df["CTR"].max() <= 1:
            df["CTR"] = df["CTR"] * 100
    return df[[c for c in ("URL", "Clicks", "Impressions", "CTR", "Position") if c in df.columns]].dropna(subset=["URL"])


def gsc_view(df: pd.DataFrame, prefix: str, run_id):
    st.caption("No API needed: in Search Console open Performance, choose the Pages tab, then Export (CSV, Excel or "
               "Google Sheets downloaded as Excel). Upload the file to add clicks and impressions to every crawled URL.")
    file = st.file_uploader("Search Console Pages export", type=["csv", "xlsx", "zip"], key=f"{prefix}_gsc_file")
    if file is None:
        return
    try:
        gsc = read_gsc(file)
    except Exception as e:
        st.error(f"This file could not be read: {e}")
        return
    gsc["_k"] = gsc["URL"].astype(str).map(core.norm_url)
    crawl_tbl = df[["URL", "Status Code", "Indexable", "Indexability Reason", "Inlinks", "Crawl Depth", "Title"]].copy() \
        if "Crawl Depth" in df.columns else df[["URL", "Status Code", "Indexable", "Indexability Reason", "Title"]].copy()
    crawl_tbl["_k"] = crawl_tbl["URL"].map(core.norm_url)
    merged = crawl_tbl.merge(gsc.drop(columns=["URL"]), on="_k", how="outer", indicator=True)
    merged["URL"] = merged["URL"].fillna(merged["_k"])
    merged["In Crawl"] = merged["_merge"].map({"both": "Yes", "left_only": "Yes", "right_only": "No"})
    for c in ("Clicks", "Impressions"):
        merged[c] = merged[c].fillna(0)
    merged = merged.drop(columns=["_k", "_merge"])
    imp, pos, ctr = merged["Impressions"], merged.get("Position"), merged.get("CTR")
    finds = {
        "All": merged["URL"].notna(),
        "In Search Console, not found by the crawl": merged["In Crawl"] == "No",
        "Indexable, no impressions": (merged["In Crawl"] == "Yes") & (merged["Indexable"] == "Yes") & (imp == 0),
        "Not indexable, still getting impressions": (merged["Indexable"] == "No") & (imp > 0),
        "Low CTR (under 1%, 100+ impressions)": (imp >= 100) & (ctr < 1) if ctr is not None else imp < 0,
        "Striking distance (position 8 to 20)": pos.between(8, 20) if pos is not None else imp < 0,
    }
    views.kpis([{"label": "Clicks", "value": int(merged["Clicks"].sum()), "sub": "in the export period"},
                {"label": "Impressions", "value": int(imp.sum()), "sub": f"{int((imp > 0).sum()):,} URLs seen"}] +
               [{"label": k, "value": int(m.sum()), "sub": "", "tone": "warn" if m.any() else "good"}
                for k, m in list(finds.items())[1:4]])
    pick = st.pills("GSC filter", list(finds), default="All", key=f"{prefix}_gscf_{run_id}", label_visibility="collapsed",
                    format_func=lambda o: f"{o} ({int(finds[o].sum()):,})") or "All"
    shown = merged[finds[pick]].sort_values("Impressions", ascending=False)
    st.dataframe(shown, width="stretch", hide_index=True, height=360,
                 column_config={"URL": st.column_config.LinkColumn("URL", pinned=True, width="medium"),
                                "CTR": st.column_config.NumberColumn(format="%.2f%%"),
                                "Position": st.column_config.NumberColumn(format="%.1f")})
    st.caption("URLs in Search Console that the crawl did not find are often orphan pages, old URLs or pages linked "
               "only from outside. Striking-distance pages rank on page 1 or 2 and are the quickest wins.")
    ui.download(st, "⬇ Download (CSV)", lambda: core.to_csv_bytes(shown), "crawl-with-search-console.csv", "text/csv",
                f"{prefix}_gsc_dl", (run_id, pick, file.name))


# --------------------------------------------------------------------------
# Crawl configuration presets
# --------------------------------------------------------------------------
CONFIG_PRESETS = {
    "Quick audit": {"max_pages": 200, "max_depth": 5, "robots": True, "skip_params": True, "sitemap": True,
                    "targets": False, "links": True, "external": False, "score": False, "dup": False, "img": False,
                    "sec": False, "res": False, "subdomains": False, "include": "", "exclude": ""},
    "Full audit": {"max_pages": 2000, "max_depth": 10, "robots": True, "skip_params": True, "sitemap": True,
                   "targets": True, "links": True, "external": True, "score": True, "dup": True, "img": True,
                   "sec": True, "res": True, "subdomains": False, "include": "", "exclude": ""},
    "Blog only": {"max_pages": 1000, "max_depth": 10, "robots": True, "skip_params": True, "sitemap": False,
                  "targets": True, "links": True, "external": True, "score": True, "dup": True, "img": False,
                  "sec": False, "res": False, "subdomains": False, "include": "/blog/", "exclude": "/tag/, /author/"},
    "Large site (fast)": {"max_pages": 10000, "max_depth": 20, "robots": True, "skip_params": True, "sitemap": True,
                          "targets": False, "links": False, "external": False, "score": False, "dup": False,
                          "img": False, "sec": False, "res": False, "subdomains": False, "include": "", "exclude": ""},
}
CONFIG_KEYS = {"max_pages": "cr_max_pages", "max_depth": "cr_max_depth", "robots": "cr_robots",
               "skip_params": "cr_skip_params", "sitemap": "cr_sitemap", "targets": "cr_targets", "links": "cr_check_links",
               "external": "cr_external", "score": "cr_score", "dup": "cr_opt_dup", "img": "cr_opt_img",
               "sec": "cr_opt_sec", "res": "cr_resources", "subdomains": "cr_subdomains", "include": "cr_include",
               "exclude": "cr_exclude"}


def apply_preset():
    name = st.session_state.get("cr_preset")
    for field, value in CONFIG_PRESETS.get(name, {}).items():
        st.session_state[CONFIG_KEYS[field]] = value
