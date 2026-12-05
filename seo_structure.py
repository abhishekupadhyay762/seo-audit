"""
SEO Audit Toolkit - engine for the Content clusters tool (no screen code in this file)

Three ways to look at one site's content (case studies, resources and other pages are left out):

  1. services_view()   service pages as L1 > L2 > L3 > L4 (from breadcrumbs, menus, URL folders, links and URL
                       words; see seo_sites.service_tree), the links between each level and the one above it, and
                       the links to add (with the sentence to link from)
  2. blog_view()       blog posts grouped by topic: the pillar of each topic, sub-pillars (a pillar of a narrower
                       topic linked from a broader pillar, or a guide inside a big topic), the cluster posts, pillars
                       that compete for the same topic, and the links to add (the Content clusters engine,
                       seo_cluster.py, in blog mode)
  3. combined_view()   each service with the blog posts about it: services no post supports, posts that do not link
                       to their service, and posts about none of the services
  4. structure_excel(), structure_report()   the downloads (Excel opens in Google Sheets, Word in Google Docs)
"""

import io
from collections import Counter, defaultdict
from datetime import date

import numpy as np
import pandas as pd

import seo_checks as checks
import seo_cluster as cl
import seo_gap as gap
import seo_report as report
import seo_sites as ss

# --------------------------------------------------------------------------
# Settings you can safely change
# --------------------------------------------------------------------------
BLOG_TO_SERVICE = 0.12     # a blog post this close to a service page (mostly by text) is about that service
SUB_MIN = 6                # a topic with this many posts or more is checked for sub-topics with their own guide
COMPETING = 0.5            # two guides this alike in title in one topic compete for the same searches


def _about(vec, posts: list, services: list):
    """For each post index: (service index, score) of the service it is about, or None (text first, title too)."""
    if not posts or not services:
        return {}
    H = vec.head(posts, services)
    S = H.copy()
    if vec.B.shape[1]:
        both = np.outer(vec.has_body[posts], vec.has_body[services])
        S = np.where(both > 0, 0.3 * H + 0.7 * (vec.B[posts] @ vec.B[services].T), H)
    out = {}
    for k, i in enumerate(posts):
        j = int(np.argmax(S[k]))
        out[i] = (services[j], float(S[k, j])) if S[k, j] >= BLOG_TO_SERVICE else None
    return out


def _url(u: str) -> str:
    return (u or "").rstrip("/").lower()


def build(site: dict) -> dict:
    """Everything the three views need, from a site read with seo_sites.collect()."""
    ss.apply_types([site], {})
    brands = cl._brands([p["title"] for p in site["pages"] if p["title"]])
    for p in site["pages"]:
        p["_label"] = gap._label(p, brands)
    services = [p for p in site["pages"] if p["type"] == "Service"]
    industries = [p for p in site["pages"] if p["type"] == "Industry"]
    blogs = [p for p in site["pages"] if p["type"] == "Blog post"]
    compared = services + industries + blogs
    rows = [p["row"] for p in compared if p.get("row") is not None]
    model = cl.prepare(rows, include_archives=True) if rows else None   # for link suggestions
    blog_rows = [p["row"] for p in blogs if p.get("row") is not None]
    blog_model = cl.prepare(blog_rows, include_archives=True) if blog_rows else None
    ss.SURFACES.clear()
    content = [(0, p) for p in services + blogs]
    vec = gap._Vectors(content, {0: brands}, False) if content else None
    left = [{"URL": p["url"], "Type": p["type"], "Why": p["why"]} for p in site["pages"]
            if p["type"] not in ("Service", "Industry", "Blog post")]
    about = _about(vec, list(range(len(services), len(content))), list(range(len(services)))) if vec else {}
    post_service = {_url(content[i][1]["url"]): content[a[0]][1] for i, a in about.items() if a}
    service_parent = {r["key"]: r["parent"] for r in ss.service_tree(site, brands)} if services else {}
    return {"site": site, "brands": brands, "services": services, "industries": industries, "blogs": blogs,
            "model": model, "blog_model": blog_model, "vec": vec, "content": content, "post_service": post_service,
            "service_parent": service_parent,
            "left_out": pd.DataFrame(left, columns=["URL", "Type", "Why"])}


def _idx(model, url):
    if model is None:
        return None
    return model["by_key"].get(cl.page_key(url))


def _suggest(model, src_url, dst_url, extra=()):
    a, b = _idx(model, src_url), _idx(model, dst_url)
    if a is None or b is None:
        return "", "", "This page was not read, so no sentence could be suggested."
    return cl._link_suggestion(model, a, b, list(extra))


# --------------------------------------------------------------------------
# 1. Services structure
# --------------------------------------------------------------------------
def services_view(struct: dict, parents_fixed: dict = None) -> dict:
    site, brands = struct["site"], struct["brands"]
    tree = ss.service_tree(site, brands, parents_fixed)
    pages = {p["key"]: p for p in site["pages"]}
    by_key = {r["key"]: r for r in tree}
    rows, links = [], []
    for r in tree:
        p = pages[r["key"]]
        parent = by_key.get(r["parent"])
        pp = pages.get(r["parent"]) if parent else None
        from_parent = to_parent = ""
        if pp is not None:
            from_parent = "Yes" if r["key"] in pp.get("links_content", {}) else (
                "Menu or footer only" if r["key"] in pp.get("links_all", set()) else ("Not read" if not pp["read"] else "No"))
            to_parent = "Yes" if r["parent"] in p.get("links_content", {}) else (
                "Menu or footer only" if r["parent"] in p.get("links_all", set()) else ("Not read" if not p["read"] else "No"))
            if from_parent in ("No", "Menu or footer only") and pp["read"]:
                anchor, sentence, note = _suggest(struct["model"], pp["url"], p["url"])
                links.append({"Level": f"L{r['level'] - 1} → L{r['level']}", "Add Link On": pp["url"],
                              "Link To": p["url"], "Anchor Text To Use": anchor, "Sentence To Link From": sentence,
                              "Note": note, "Line": " > ".join(r["path"][:-1])})
            if to_parent in ("No", "Menu or footer only") and p["read"]:
                anchor, sentence, note = _suggest(struct["model"], p["url"], pp["url"])
                links.append({"Level": f"L{r['level']} → L{r['level'] - 1}", "Add Link On": p["url"],
                              "Link To": pp["url"], "Anchor Text To Use": anchor, "Sentence To Link From": sentence,
                              "Note": note, "Line": " > ".join(r["path"][:-1])})
        issues = []
        if r["level"] == 1 and r["children"] == 0:
            issues.append("Stand-alone service (no sub-services)")
        if from_parent == "No":
            issues.append("Its parent does not link to it")
        if to_parent == "No":
            issues.append("It does not link to its parent")
        if p["words"] is not None and p["words"] < 300:
            issues.append("Thin page (under 300 words)")
        rows.append({"Level": f"L{r['level']}", "Service": ("    " * (r["level"] - 1)) + r["name"], "URL": r["url"],
                     "Parent": parent["name"] if parent else "", "Sub-services": r["children"],
                     "Linked From Parent": from_parent, "Links To Parent": to_parent, "Words": p["words"],
                     "Placed By": r["how"], "Line": " > ".join(r["path"]), "Issues": "; ".join(issues),
                     "_key": r["key"], "_level": r["level"]})
    df = pd.DataFrame(rows, columns=["Level", "Service", "URL", "Parent", "Sub-services", "Linked From Parent",
                                     "Links To Parent", "Words", "Placed By", "Line", "Issues", "_key", "_level"])
    links_df = pd.DataFrame(links, columns=["Line", "Level", "Add Link On", "Link To", "Anchor Text To Use",
                                            "Sentence To Link From", "Note"])
    industries = pd.DataFrame([{"Industry": ss.page_name(p, brands), "URL": p["url"], "Words": p["words"]}
                               for p in struct["industries"]], columns=["Industry", "URL", "Words"])
    levels = Counter(r["level"] for r in tree)
    numbers = {"Service pages": len(tree), "Service lines (L1)": levels.get(1, 0),
               "Deepest level": f"L{max(levels)}" if levels else "-",
               "Not linked from parent": int((df["Linked From Parent"] == "No").sum()) if len(df) else 0,
               "Not linking to parent": int((df["Links To Parent"] == "No").sum()) if len(df) else 0,
               "Industry pages": len(industries)}
    return {"tree": tree, "df": df, "links": links_df, "industries": industries, "numbers": numbers}


# --------------------------------------------------------------------------
# 2. Blog clusters
# --------------------------------------------------------------------------
def _service_names(struct: dict, model: dict, clusters: list) -> dict:
    """Topic id -> name of the service most of its posts are about ('Local SEO'), when at least half of them are.
    Two topics about the same service keep their own names."""
    ps, parent = struct.get("post_service", {}), struct.get("service_parent", {})

    def chain(key):  # the service and every service above it
        out, seen = [], set()
        while key and key not in seen:
            out.append(key)
            seen.add(key)
            key = parent.get(key)
        return out
    names, used = {}, Counter()
    for c in clusters:
        cover = Counter()
        for m in c["members"]:
            page = ps.get(_url(model["pages"][m]["url"]))
            if page is not None:
                cover.update(chain(page["key"]))
        # the most specific service that half or more of the posts are about (itself or a service under it)
        fits = [k for k, n in cover.items() if n * 2 >= len(c["members"])]
        if not fits:
            continue
        key = max(fits, key=lambda k: (cover[k], len(chain(k))))
        page = next((p for p in struct["services"] if p["key"] == key), None)
        if page is None:
            continue
        names[c["id"]] = cl.topic_phrase(ss.page_name(page, struct["brands"])) or ss.page_name(page, struct["brands"])
        used[names[c["id"]]] += 1
    return {k: v for k, v in names.items() if used[v] == 1}


def blog_view(struct: dict, strictness: str, changes: list = None) -> dict:
    """Topic clusters of the blog posts, with pillar, sub-pillars and cluster posts."""
    model = struct["blog_model"]
    if model is None or len(model["pages"]) < 2:
        return {"result": None, "clusters": [], "roles": pd.DataFrame(), "competing": pd.DataFrame(), "numbers": {}}
    base = cl.find_clusters(model, strictness)
    clusters = cl.apply_changes(base, changes)
    result = cl.analyse(model, clusters, strictness, blog_mode=True, names=_service_names(struct, model, clusters))
    pages = model["pages"]
    info = {i["id"]: i for i in result["info"]}
    threshold = cl.STRICTNESS.get(strictness, cl.STRICTNESS[cl.DEFAULT_STRICTNESS])
    role, under = {}, {}  # page index -> role / the page it sits under
    for i in result["info"]:
        for m in i["members"]:
            role[m] = "Cluster post"
            if i["pillar"] is not None:
                under[m] = i["pillar"]
        if i["pillar"] is not None:
            role[i["pillar"]] = "Pillar"
            under.pop(i["pillar"], None)
    # a) a pillar linked from another topic's pillar, on a close topic, is a sub-pillar of it
    parent_topic = {}
    pillars = [i for i in result["info"] if i["pillar"] is not None]
    for b in pillars:
        best = None
        for a in pillars:
            if a["id"] == b["id"] or parent_topic.get(a["id"]) == b["id"]:
                continue
            pb = pages[b["pillar"]]
            if pb["key"] not in model["out_content"][a["pillar"]]:
                continue
            ca, cb = model["X"][a["members"]].mean(axis=0), model["X"][b["members"]].mean(axis=0)
            na, nb = float(np.linalg.norm(ca)), float(np.linalg.norm(cb))
            sim = float(ca @ cb) / (na * nb) if na and nb else 0.0
            if sim >= threshold * 0.5 and len(a["members"]) >= len(b["members"]) and (best is None or sim > best[0]):
                best = (sim, a)
        if best:
            parent_topic[b["id"]] = best[1]["id"]
            role[b["pillar"]] = "Sub-pillar"
            under[b["pillar"]] = best[1]["pillar"]
    # b) a big topic: a guide that leads a smaller group of its posts is a sub-pillar inside it
    for i in result["info"]:
        members = i["members"]
        if len(members) < SUB_MIN or i["pillar"] is None:
            continue
        S = cl.similarity(model, members)
        for g in cl._average_linkage(S, min(threshold * 1.8, 0.3)):
            group = [members[k] for k in g]
            if len(group) < 3 or i["pillar"] in group:
                continue
            sc = cl._pillar_scores(model, group, cl.similarity(model, group), blog_mode=True)
            k = max(range(len(group)), key=lambda a: sc[a][0])
            if sc[k][1]["guide"] >= 1.0 or sc[k][1]["outlinks"] >= 0.5:
                head = group[k]
                role[head] = "Sub-pillar"
                under[head] = i["pillar"]
                for m in group:
                    if m != head:
                        under[m] = head
    # pillars competing for the same topic: two guides with very alike titles in one cluster
    competing = []
    for i in result["info"]:
        guides = [m for m in i["members"] if cl.GUIDE_WORDS.search(pages[m]["h1"] + " " + pages[m]["clean_title"])]
        for a in range(len(guides)):
            for b in range(a + 1, len(guides)):
                ma, mb = guides[a], guides[b]
                sim = float(model["X"][ma] @ model["X"][mb])
                if sim >= COMPETING:
                    competing.append({"Topic": i["name"], "Page": pages[ma]["url"], "Competes With": pages[mb]["url"],
                                      "Similarity (%)": int(round(100 * sim)),
                                      "What To Do": "Keep one as the pillar for this search; merge the other into it "
                                                    "(with a 301 redirect) or give it a narrower angle and link it to "
                                                    "the pillar."})
    rows = []
    for i in result["info"]:
        order = sorted(i["members"], key=lambda m: ({"Pillar": 0, "Sub-pillar": 1}.get(role.get(m), 2),
                                                    pages[under.get(m, m)]["url"], pages[m]["url"]))
        for m in order:
            p = pages[m]
            u = under.get(m)
            rows.append({"Topic": i["name"], "Role": role.get(m, "Cluster post"),
                         "Post": ("" if role.get(m) == "Pillar" else ("  " if role.get(m) == "Sub-pillar" else "      "))
                         + (p["h1"] or p["clean_title"]), "URL": p["url"],
                         "Under": (pages[u]["h1"] or pages[u]["clean_title"]) if u is not None else "",
                         "Links To Its Pillar": "Yes" if u is not None and pages[u]["key"] in model["out_content"][m]
                         else ("" if u is None else "No"),
                         "Words": p["words"], "Topic Pillar": i["pillar_how"], "_c": i["id"]})
    roles = pd.DataFrame(rows, columns=["Topic", "Role", "Post", "URL", "Under", "Links To Its Pillar", "Words",
                                        "Topic Pillar", "_c"])
    for i in result["info"]:
        i["parent_topic"] = info[parent_topic[i["id"]]]["name"] if i["id"] in parent_topic else ""
    numbers = {"Blog posts": len(pages), "Topics": len(result["info"]),
               "Pillars": sum(1 for v in role.values() if v == "Pillar"),
               "Sub-pillars": sum(1 for v in role.values() if v == "Sub-pillar"),
               "Topics without a pillar": result["numbers"]["Pillars missing"],
               "Links to add": result["numbers"]["Links to add"]}
    return {"result": result, "clusters": base, "roles": roles, "competing": pd.DataFrame(
        competing, columns=["Topic", "Page", "Competes With", "Similarity (%)", "What To Do"]), "numbers": numbers}


# --------------------------------------------------------------------------
# 3. Services and blogs together
# --------------------------------------------------------------------------
def combined_view(struct: dict, tree: list) -> dict:
    """Each service with the blog posts about it, and the posts about none of the services."""
    vec, content = struct["vec"], struct["content"]
    pages = {p["key"]: p for p in struct["site"]["pages"]}
    if vec is None or not tree:
        return {"df": pd.DataFrame(), "orphans": pd.DataFrame(), "numbers": {}}
    index = {id(p): i for i, (n, p) in enumerate(content)}
    node_idx = [index.get(id(pages[r["key"]])) for r in tree]
    nodes = [(r, i) for r, i in zip(tree, node_idx) if i is not None]
    pages_by_idx = {i: r["key"] for r, i in nodes}
    posts = [i for i, (n, p) in enumerate(content) if p["type"] == "Blog post"]
    about = defaultdict(list)
    orphan = []
    for i, a in _about(vec, posts, [i for _, i in nodes]).items():
        if a:
            about[pages_by_idx[a[0]]].append((i, a[1]))
        else:
            orphan.append(i)
    rows = []
    for r, i in nodes:
        sp = pages[r["key"]]
        mine = sorted(about.get(r["key"], []), key=lambda t: -t[1])
        to_service = sum(1 for m, _ in mine if r["key"] in content[m][1].get("links_content", {}))
        from_service = sum(1 for m, _ in mine if content[m][1]["key"] in sp.get("links_content", {}))
        if not mine:
            status = "No blog posts support it"
        elif to_service < len(mine):
            status = f"{len(mine) - to_service} of {len(mine)} posts do not link to it"
        else:
            status = "Supported and linked"
        rows.append({"Level": f"L{r['level']}", "Service": ("    " * (r["level"] - 1)) + r["name"], "URL": r["url"],
                     "Blog Posts About It": len(mine), "Posts Linking To It": to_service,
                     "It Links To Posts": from_service, "Status": status,
                     "Posts": " | ".join(content[m][1]["_label"] for m, _ in mine)[:1500],
                     "Post URLs": " | ".join(content[m][1]["url"] for m, _ in mine)[:4000],
                     "_level": r["level"]})
    df = pd.DataFrame(rows, columns=["Level", "Service", "URL", "Blog Posts About It", "Posts Linking To It",
                                     "It Links To Posts", "Status", "Posts", "Post URLs", "_level"])
    orphans = pd.DataFrame([{"Post": content[i][1]["_label"], "URL": content[i][1]["url"],
                             "What To Do": "About none of your services: link it to the closest service if it fits, "
                                           "or keep it as general content."} for i in orphan],
                           columns=["Post", "URL", "What To Do"])
    numbers = {"Services": len(rows), "Services with no blog posts": int((df["Blog Posts About It"] == 0).sum()),
               "Posts not linking to their service": int((df["Blog Posts About It"] - df["Posts Linking To It"]).sum()),
               "Posts about no service": len(orphans)}
    return {"df": df, "orphans": orphans, "numbers": numbers}


# --------------------------------------------------------------------------
# 4. Downloads
# --------------------------------------------------------------------------
def _public(df: pd.DataFrame) -> pd.DataFrame:
    return df[[c for c in df.columns if not c.startswith("_")]] if len(df.columns) else df


def structure_excel(sv: dict, bv: dict, cv: dict, left_out: pd.DataFrame, info: dict) -> bytes:
    numbers = {**{f"Services: {k}": v for k, v in sv["numbers"].items()},
               **{f"Blogs: {k}": v for k, v in bv.get("numbers", {}).items()},
               **{f"Services and blogs: {k}": v for k, v in cv.get("numbers", {}).items()}}
    sheets = [("Services structure", sv["df"]), ("Service links to add", sv["links"]), ("Industry pages", sv["industries"])]
    if bv.get("result") is not None:
        r = bv["result"]
        sheets += [("Blog topics", r["clusters"]), ("Blog pillars and posts", bv["roles"]),
                   ("Blog links to add", r["missing"]), ("Competing blog pillars", bv["competing"]),
                   ("Blog posts with no topic", r["unclustered"])]
    if len(cv.get("df", [])):
        sheets += [("Services and blogs", cv["df"]), ("Posts about no service", cv["orphans"])]
    sheets.append(("Pages left out", left_out))
    return checks.simple_excel("Content clusters", info, numbers, [(n, _public(t)) for n, t in sheets])


def structure_report(sv: dict, bv: dict, cv: dict, info: dict, brand: dict = None) -> bytes:
    """A Word report (opens in Google Docs): the services tree, the blog pillars and the links to add."""
    from docx import Document
    from docx.shared import Pt
    doc = Document()
    doc.styles["Normal"].font.name = "Arial"
    doc.styles["Normal"].font.size = Pt(10.5)
    report.apply_brand(doc, brand)
    site = info.get("Site", "")
    doc.add_heading("Content structure report" + (f": {site}" if site else ""), level=0)
    doc.add_paragraph().add_run(report.brand_line(brand) + f"Prepared on {date.today().strftime('%d %B %Y')}.").italic = True

    doc.add_heading("1. Services structure", level=1)
    n = sv["numbers"]
    doc.add_paragraph(f"{n['Service pages']} service pages in {n['Service lines (L1)']} service lines, down to "
                      f"{n['Deepest level']}. {n['Not linked from parent']} pages are not linked from the page above "
                      f"them and {n['Not linking to parent']} do not link back to it.")
    for r in sv["tree"]:
        p = doc.add_paragraph(style="List Bullet" if r["level"] == 1 else "List Bullet 2" if r["level"] == 2 else "List Bullet 3")
        p.add_run(f"L{r['level']} ").bold = True
        report._link(p, r["url"], r["name"])
    if len(sv["links"]):
        doc.add_heading("Links to add between the levels", level=2)
        for _, ln in sv["links"].head(60).iterrows():
            q = doc.add_paragraph(style="List Bullet")
            q.add_run("On ")
            report._link(q, ln["Add Link On"], _name_of(sv, ln["Add Link On"]))
            q.add_run(", link to ")
            report._link(q, ln["Link To"], _name_of(sv, ln["Link To"]))
            q.add_run(" with the words ")
            q.add_run(f"“{ln['Anchor Text To Use']}”").bold = True
            q.add_run(f" in: {ln['Sentence To Link From']}" if ln["Sentence To Link From"]
                      else ". No sentence mentions it yet; add one where it fits.")

    doc.add_heading("2. Blog pillars and clusters", level=1)
    if bv.get("result") is None:
        doc.add_paragraph("Too few blog posts were found to group them.")
    else:
        nb = bv["numbers"]
        doc.add_paragraph(f"{nb['Blog posts']} posts in {nb['Topics']} topics: {nb['Pillars']} pillars, "
                          f"{nb['Sub-pillars']} sub-pillars, {nb['Topics without a pillar']} topics without a pillar.")
        roles = bv["roles"]
        for topic, rows in roles.groupby("_c", sort=False):
            name = rows.iloc[0]["Topic"]
            doc.add_heading(name, level=2)
            for _, r in rows.iterrows():
                style = "List Bullet" if r["Role"] == "Pillar" else ("List Bullet 2" if r["Role"] == "Sub-pillar" else "List Bullet 3")
                q = doc.add_paragraph(style=style)
                q.add_run(f"{r['Role']}: ").bold = r["Role"] != "Cluster post"
                report._link(q, r["URL"], r["Post"].strip())
        if len(bv["competing"]):
            doc.add_heading("Pillars competing for the same topic", level=2)
            for _, r in bv["competing"].iterrows():
                q = doc.add_paragraph(style="List Bullet")
                report._link(q, r["Page"], report.url_label(r["Page"]))
                q.add_run(" and ")
                report._link(q, r["Competes With"], report.url_label(r["Competes With"]))
                q.add_run(f": {r['What To Do']}")

    doc.add_heading("3. Services and blog posts", level=1)
    if not len(cv.get("df", [])):
        doc.add_paragraph("No services or no blog posts to compare.")
    else:
        nc = cv["numbers"]
        doc.add_paragraph(f"{nc['Services with no blog posts']} of {nc['Services']} services have no blog post about "
                          f"them; {nc['Posts not linking to their service']} posts do not link to the service they are "
                          f"about; {nc['Posts about no service']} posts are about none of the services.")
        none = cv["df"][cv["df"]["Blog Posts About It"] == 0]
        if len(none):
            doc.add_heading("Services with no blog posts (write about these)", level=2)
            for _, r in none.head(60).iterrows():
                q = doc.add_paragraph(style="List Bullet")
                report._link(q, r["URL"], r["Service"].strip())
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _name_of(sv: dict, url: str) -> str:
    for r in sv["tree"]:
        if r["url"] == url:
            return r["name"]
    return report.url_label(url)

