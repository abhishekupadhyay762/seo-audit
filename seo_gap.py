"""
SEO Audit Toolkit - engine for the Content gap tool (no screen code in this file)

Compares your site with up to five competitors. The gap is looked for in SERVICES and BLOG POSTS (and industry and
location pages); every other kind of page (case studies, resources, PR, events, catalogs...) is only counted and
listed. No API: everything comes from the sites' sitemaps and pages. Reading the sites and sorting their pages is
in seo_sites.py, shared with the Content clusters tool.

  1. analyse()            pages per type, then:
       services gap       competitor service pages grouped across competitors, each checked against your services,
                          and placed under the line of your services it belongs to (Data Services > Data Annotation)
                          or in 'New service lines' when it fits none of yours; every competitor URL is listed
       blog gap           every blog post (yours and the competitors') matched to the service it is about: topics are
                          your services. Each competitor post is checked against your posts (you have one like it, or
                          not); posts about none of your services are grouped as other topics
       industries, locations   the same match as services
       other content      count and list only
  2. gap_excel(), gap_report()   the downloads (Excel opens in Google Sheets, Word in Google Docs)
"""

import io
import re
from collections import Counter, defaultdict
from datetime import date

import numpy as np
import pandas as pd

import seo_checks as checks
import seo_cluster as cl
import seo_core as core
import seo_report as report
import seo_sites as ss

# --------------------------------------------------------------------------
# Settings you can safely change
# --------------------------------------------------------------------------
MAX_COMPETITORS = 5
RECOMMENDED_COMPETITORS = 3
BLOG_READ = 300          # blog posts read per site by default (picked evenly); enough for the blog topic gap
COVERED = 0.45             # a competitor page matches one of yours this well (0 to 1): covered
POSSIBLE = 0.25            # between POSSIBLE and COVERED: a possible match to check by hand
OFFER_GROUP = 0.45         # competitor pages this alike are the same service / industry
LINE_MIN = 0.1             # a page whose text is this close to the pages of one of your service lines (L1 or L2)
                           # belongs to that line; below it, a missing service is a new line and a post is about
                           # something else
LINE_MIN_TITLES = 0.15     # the same when a page was not read (titles and URL words only)
POST_MATCH = 0.3           # a competitor post this close to one of yours: you already have a post like it
TITLE_SHARE = 0.55         # how much titles count against the page text when comparing pages
TOPIC_STRICTNESS = {"Broad": 0.045, "Balanced": 0.06, "Narrow": 0.09}  # grouping posts about none of your services
QUICK_STRICTNESS = {"Broad": 0.03, "Balanced": 0.045, "Narrow": 0.07}  # the same, from URL words only
DEFAULT_STRICTNESS = "Balanced"
GENERIC_SHARE = 0.3        # title words on more than this share of all pages say nothing (like 'data' on data sites)
HIGH, MEDIUM = 55, 30      # priority score (0-100) needed for High and Medium
TYPE_WEIGHT = {"Service": 1.0, "Industry": 1.0, "Category": 1.0, "Location": 0.85, "Blog post": 1.0}
OFFER_TYPES = ["Industry", "Location", "Category"]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _priority(score: float) -> str:
    return "High" if score >= HIGH else ("Medium" if score >= MEDIUM else ("Low" if score > 0 else ""))


def _label(p: dict, brands: set) -> str:
    t = cl.clean_title(p["title"], brands) if p["title"] else ""
    if t:
        return core.clean(t)
    slug = p["segs"][-1] if p["segs"] else "/"
    return slug.replace("-", " ").replace("_", " ").strip().capitalize() or p["url"]


def _group(S: np.ndarray, threshold: float) -> list:
    if S.shape[0] == 0:
        return []
    if S.shape[0] == 1:
        return [[0]]
    return cl._average_linkage(S, threshold)


NAME_STOP = {"vs", "versus", "explained", "why", "how", "what", "top", "best", "new", "complete", "ultimate",
             "guide", "tips", "benefits", "role", "importance", "ways", "steps"}


SMALL_WORDS = {"the", "a", "an", "of", "for", "in", "to", "and", "or", "with", "on", "at", "by", "from", "your", "our",
               "is", "are", "can", "does", "do", "it", "its", "this", "that", "you", "we", "2024", "2025", "2026", "2027"}
VERBS = {"is", "are", "can", "does", "do", "helps", "help", "works", "work", "means", "saves", "save", "protects",
         "speeds", "improves", "improve", "makes", "make", "changes", "matters", "boosts", "cuts", "reduces", "drives",
         "should", "will", "vs", "versus"}


def _short(title: str) -> str:
    """A short topic name from one post title: 'How large format scanning protects old drawings' -> 'Large format
    scanning'; 'Why accounts payable outsourcing saves money' -> 'Accounts payable outsourcing'."""
    t = cl.topic_phrase(title) or core.clean(title)
    t = re.sub(r"^(how|why|what|when|where|which|who)\s+((is|are|does|do|can|to|should)\s+)?", "", t, flags=re.I)
    t = re.sub(r"^(the\s+)?(future|basics|benefits|importance|role|cost|types|history|rise)\s+of\s+", "", t, flags=re.I)
    t = re.sub(r"\s+(in|for)\s+(19|20)\d\d$", "", t, flags=re.I)
    words = t.split()
    for k in range(1, len(words)):
        if words[k].lower() in VERBS:
            words = words[:k]
            break
    out = " ".join(words) or core.clean(title)
    return out[:1].upper() + out[1:]


def _extend(word: str, labels: list) -> str:
    """A one-word name made into the two-word phrase the titles use: 'office' -> 'back office'."""
    w = word.lower()
    counts = Counter()
    for label in labels:
        toks = re.findall(r"[a-z0-9]+", (label or "").lower())
        found = set()
        for a, b in zip(toks, toks[1:]):
            if w in (a, b) and a != b and not ({a, b} & (SMALL_WORDS | NAME_STOP)):
                found.add(f"{a} {b}")
        counts.update(found)
    if not counts:
        return ""
    best, n = max(counts.items(), key=lambda kv: (kv[1], kv[0].startswith(w), kv[0]))
    return best if n >= 2 or n >= len(labels) / 2 else ""


def _name(members_heads: list, idf: dict, fallback: str = "", labels: list = None) -> str:
    """A topic name: the phrase found in the most titles / H1s / URLs of the group (two-word phrases preferred)."""
    heads = Counter()
    for h in members_heads:
        heads.update(t for t in h if not set(t.split()) & NAME_STOP)

    def score(t):
        return heads[t] * idf.get(t, 1.0)
    need = 2 if len(members_heads) > 1 else 1
    singles = sorted((t for t in heads if " " not in t and heads[t] >= need), key=lambda t: (-score(t), t))
    pairs = sorted((t for t in heads if " " in t and heads[t] >= need), key=lambda t: (-score(t), t))
    name = ""
    if singles:
        name = singles[0]
        for pair in pairs:
            if name in pair.split() and heads[pair] >= 0.5 * heads[name]:
                name = pair
                break
    elif pairs:
        name = pairs[0]
    if not name:
        return fallback or "Topic"
    common = max(idf.values()) * 0.6 if idf else 0
    if " " not in name and len(members_heads) > 1 and idf.get(name, 99) < common:
        # a common word alone ('Data') says little: the two most telling phrases of the group instead
        best = sorted((t for t in heads if " " in t and name in t.split()), key=lambda t: (-score(t), t))[:2]
        if best:
            return " & ".join(ss.nice(ss.surface(t)) for t in best)
    if " " not in name and labels:
        longer = _extend(ss.surface(name), labels)
        if longer:
            return ss.nice(longer)
    return ss.nice(ss.surface(name))


def _join(urls: list, limit: int = 60) -> str:
    out = " | ".join(urls[:limit])
    return out + (f" | and {len(urls) - limit} more" if len(urls) > limit else "")


class _Vectors:
    """Topic words of every compared page, and how alike two pages are (titles + text when both were read)."""

    def __init__(self, content, brands, quick):
        self.content = content
        docs, self.heads = [], []
        for n, p in content:
            d, h = ss.head_doc(p, brands[n], quick)
            docs.append(d)
            self.heads.append(h)
        self.H, _, self.idf = ss.matrix(docs, max_share=GENERIC_SHARE) if docs else (np.zeros((0, 0), np.float32), [], {})
        bodies = []
        templates = {}
        for n in {n for n, _ in content}:
            templates[n] = ss.site_template([p for m, p in content if m == n and p.get("text")])
        for n, p in content:
            bodies.append(ss.body_doc(p, templates[n]) if not quick else Counter())
        self.has_body = np.array([1.0 if b else 0.0 for b in bodies], dtype=np.float32)
        self.B = ss.matrix(bodies, min_df=2)[0] if any(bodies) else np.zeros((len(content), 0), np.float32)

    def sim(self, a: list, b: list) -> np.ndarray:
        """Similarity of pages a (rows) and b (columns): titles and text, or titles alone when a text is missing."""
        S = self.H[a] @ self.H[b].T
        if self.B.shape[1]:
            both = np.outer(self.has_body[a], self.has_body[b])
            S = np.where(both > 0, TITLE_SHARE * S + (1 - TITLE_SHARE) * (self.B[a] @ self.B[b].T), S)
        return S

    def head(self, a: list, b: list) -> np.ndarray:
        return self.H[a] @ self.H[b].T


def _unit(M: np.ndarray) -> np.ndarray:
    v = M.mean(axis=0) if len(M) else M
    n = float(np.linalg.norm(v)) if len(M) else 0.0
    return v / n if n else v


class _Lines:
    """Your service lines (every L1 and L2 with the pages under it): which line a page or group of pages is about.
    Decided by the page text (titles alone can mislead: 'RLHF for AI Models' and 'AI Agents for Insurance' share
    'AI'), and by titles only when a page was not read."""

    def __init__(self, nodes, node_idx, vec):
        self.vec = vec
        kids = defaultdict(list)
        for r in nodes:
            kids[r["parent"]].append(r["key"])
        pos = {r["key"]: i for r, i in zip(nodes, node_idx)}

        def under(k):
            out = [pos[k]] if k in pos else []
            for c in kids.get(k, []):
                out += under(c)
            return out
        self.lines = []
        for r in nodes:
            if r["level"] <= 2:
                members = under(r["key"])
                body = [m for m in members if vec.has_body[m]]
                self.lines.append({"name": r["name"], "path": " > ".join(r["path"]), "level": r["level"],
                                   "H": _unit(vec.H[members]) if members else None,
                                   "B": _unit(vec.B[body]) if body and vec.B.shape[1] else None})

    def place(self, members: list):
        """(line path, score) for a page or a group of pages; ('', 0) when there are no lines."""
        if not self.lines:
            return "", 0.0
        body = [m for m in members if self.vec.has_body[m]]
        hb = _unit(self.vec.B[body]) if body and self.vec.B.shape[1] else None
        hh = _unit(self.vec.H[members])
        best = ("", 0.0, False)
        for ln in self.lines:
            if hb is not None and ln["B"] is not None:
                s, by_text = float(hb @ ln["B"]), True
            else:
                s, by_text = float(hh @ ln["H"]), False
            # a deeper line (L2) wins a near tie: it says more precisely where the page belongs
            s_rank = s * (1.03 if ln["level"] == 2 else 1.0)
            if s_rank > best[1] * (1.03 if best[0].count(">") == 1 else 1.0):
                best = (ln["path"], s, by_text)
        path, s, by_text = best
        return (path, s) if s >= (LINE_MIN if by_text else LINE_MIN_TITLES) else ("", s)


# --------------------------------------------------------------------------
# The comparison
# --------------------------------------------------------------------------
def analyse(sites: list, labels: list, overrides: dict = None, strictness: str = DEFAULT_STRICTNESS,
            quick: bool = False) -> dict:
    """The full comparison. sites[0] is your site; the others are competitors (sites with an error are skipped)."""
    ss.apply_types(sites, overrides or {})
    ok = [n for n, s in enumerate(sites) if not s["error"] and s["pages"]]
    comps = [n for n in ok if n != 0]
    ss.SURFACES.clear()
    brands = {n: cl._brands([p["title"] for p in sites[n]["pages"] if p["title"]]) for n in ok}
    for n in ok:
        for p in sites[n]["pages"]:
            p["_label"] = _label(p, brands[n])
            p["_topic"] = ""

    # ---- pages per type
    count_rows = []
    for t in ss.COMPARED + ss.COUNT_ONLY:
        row = {"Page Type": t, "Compared": "Yes" if t in ss.COMPARED else "Count only"}
        for n in range(len(sites)):
            row[labels[n]] = sum(1 for p in sites[n]["pages"] if p["type"] == t) if n in ok else None
        vals = [row[labels[n]] for n in comps]
        row["Competitor Average"] = round(sum(vals) / len(vals), 1) if vals else None
        row["You vs Average"] = round(row[labels[0]] - row["Competitor Average"], 1) \
            if vals and row[labels[0]] is not None else None
        count_rows.append(row)
    counts_df = pd.DataFrame(count_rows)

    # ---- topic words of every compared page
    content = [(n, p) for n in ok for p in sites[n]["pages"] if p["type"] in ss.COMPARED]
    vec = _Vectors(content, brands, quick)
    index = {id(p): i for i, (n, p) in enumerate(content)}

    # ---- your services as a tree: the lines that gaps are placed under
    tree = ss.service_tree(sites[0], brands.get(0, set())) if 0 in ok else []
    by_key0 = {p["key"]: p for p in sites[0]["pages"]} if 0 in ok else {}
    nodes = [r for r in tree if r["key"] in by_key0 and id(by_key0[r["key"]]) in index]
    node_idx = [index[id(by_key0[r["key"]])] for r in nodes]

    def line_of(r: dict, as_parent: bool) -> str:
        """'Data Services > Data Annotation': where a new page about r's topic would sit."""
        path = r["path"][:-1] if (as_parent and r["children"] == 0 and len(r["path"]) > 1) else r["path"]
        return " > ".join(path[:3])

    lines = _Lines(nodes, node_idx, vec)
    services = _service_gap(content, vec, nodes, node_idx, lines, line_of, comps, labels, sites, brands)
    blog, posts = _blog_gap(content, vec, lines, comps, labels, strictness, quick)
    offers = {t: _offer_gap(t, content, vec, comps, labels) for t in OFFER_TYPES}

    # ---- your service lines (for reference)
    tree_df = pd.DataFrame([{"Level": f"L{r['level']}", "Service": ("    " * (r["level"] - 1)) + r["name"],
                             "Line": " > ".join(r["path"]), "URL": r["url"], "Placed By": r["how"],
                             "Sub-services": r["children"]} for r in tree],
                           columns=["Level", "Service", "Line", "URL", "Placed By", "Sub-services"])

    # ---- every other page: counted and listed only
    other_rows = [{"Site": labels[n], "Page Type": p["type"], "URL": p["url"], "Title": p["title"] or p["_label"],
                   "Why": p["type_why"]} for n in ok for p in sites[n]["pages"] if p["type"] in ss.COUNT_ONLY]
    other_df = pd.DataFrame(other_rows, columns=["Site", "Page Type", "URL", "Title", "Why"])

    pages_df = pd.DataFrame([{"Site": labels[n], "URL": p["url"], "Type": p["type"], "Why": p["type_why"],
                              "Title": p["title"] or p.get("_label", ""), "URL Group": p["group"],
                              "Topic Or Line": p.get("_topic", ""), "Read": "Yes" if p["read"] else "No",
                              "Words": p["words"], "Published": p["published"]}
                             for n, s in enumerate(sites) for p in s["pages"]],
                            columns=["Site", "URL", "Type", "Why", "Title", "URL Group", "Topic Or Line", "Read",
                                     "Words", "Published"])
    sites_df = pd.DataFrame([{"Site": labels[n], "Role": "You" if n == 0 else f"Competitor {n}",
                              "Address": s["origin"] or s["entered"], "Source": s["source"] or "-",
                              "URLs Found": s["found"], "Pages Read": s["read"],
                              "Services": sum(1 for p in s["pages"] if p.get("type") == "Service"),
                              "Blog Posts": sum(1 for p in s["pages"] if p.get("type") == "Blog post"),
                              "Notes": " ".join(_warnings(s) + s.get("found_notes", [])),
                              "_warnings": " ".join(_warnings(s))}
                             for n, s in enumerate(sites)])

    # ---- one list of every gap
    gap_rows = []
    for _, r in services.iterrows():
        if r["Your Status"] in ("Missing", "Possible match"):
            gap_rows.append({"Page Type": "Service", "Topic": r["Service"], "Fits Under": r["Fits Under"],
                             "Your Status": r["Your Status"], "Priority": r["Priority"],
                             "Competitors With It": r["Competitors With It"],
                             "Example Competitor Page": (r["_pages"] or [""])[0], "Priority Score": r["Priority Score"]})
    for _, r in blog.iterrows():
        if r["Your Status"] in ("Missing", "Fewer posts"):
            gap_rows.append({"Page Type": "Blog topic", "Topic": r["Topic"], "Fits Under": r["Service Line"],
                             "Your Status": r["Your Status"], "Priority": r["Priority"],
                             "Competitors With It": r["Competitors With It"],
                             "Example Competitor Page": (r["_unmatched"] or [("", "", "")])[0][1],
                             "Priority Score": r["Priority Score"]})
    for t in OFFER_TYPES:
        for _, r in offers[t].iterrows():
            if r["Your Status"] in ("Missing", "Possible match"):
                gap_rows.append({"Page Type": t, "Topic": r["Topic"], "Fits Under": "", "Your Status": r["Your Status"],
                                 "Priority": r["Priority"], "Competitors With It": r["Competitors With It"],
                                 "Example Competitor Page": (r["_pages"] or [""])[0], "Priority Score": r["Priority Score"]})
    gaps_df = pd.DataFrame(gap_rows, columns=["Page Type", "Topic", "Fits Under", "Your Status", "Priority",
                                              "Competitors With It", "Example Competitor Page", "Priority Score"])
    if len(gaps_df):
        gaps_df = gaps_df.sort_values(["Priority Score", "Page Type", "Topic"], ascending=[False, True, True]) \
            .reset_index(drop=True)

    def count(df, col, value):
        return int((df[col] == value).sum()) if len(df) else 0
    new_lines = services[services["Fits Under"].str.startswith("New service line")]["Fits Under"].nunique() \
        if len(services) else 0
    numbers = {"Competitors compared": len(comps),
               "Services missing": count(services, "Your Status", "Missing"),
               "New service lines": int(new_lines),
               "Blog topics missing": count(blog, "Your Status", "Missing"),
               "Competitor posts with no match": count(posts, "Your Status", "No match on your blog"),
               "Industry pages missing": count(offers["Industry"], "Your Status", "Missing"),
               "Location pages missing": count(offers["Location"], "Your Status", "Missing"),
               "High priority gaps": count(gaps_df, "Priority", "High")}
    return {"numbers": numbers, "counts": counts_df, "services": services, "blog": blog, "posts": posts,
            "offers": offers, "gaps": gaps_df, "tree": tree_df, "other": other_df, "pages": pages_df,
            "sites": sites_df, "labels": labels, "comps": comps, "ok": ok, "strictness": strictness, "quick": quick,
            "titles": {p["url"]: p.get("_label", "") for n in ok for p in sites[n]["pages"]}}


def _warnings(s: dict) -> list:
    """What the reader of a report should know about a site: errors, blocking, JavaScript pages, sampling."""
    return (([s["error"]] if s["error"] else []) + s["notes"]
            + (["Not every page was read (page limits): the topics of the others come from their URLs."]
               if s.get("sample") else []))


def _comp_columns(row: dict, members: list, content, comps, labels):
    for n in comps:
        urls = [content[m][1]["url"] for m in members if content[m][0] == n]
        row[f"{labels[n]} Pages"] = _join(urls)


def _service_gap(content, vec, nodes, node_idx, lines, line_of, comps, labels, sites, brands) -> pd.DataFrame:
    """Competitor service pages grouped across competitors; each group checked against your services and placed
    under the line of your services it belongs to."""
    comp_idx = [i for i, (n, p) in enumerate(content) if n != 0 and p["type"] == "Service"]
    your_idx = [i for i, (n, p) in enumerate(content) if n == 0 and p["type"] == "Service"]
    cols = ["Fits Under", "Service", "Your Status", "Priority", "Competitors With It", "Your Closest Page",
            "Match (%)"] + [f"{labels[n]} Pages" for n in comps] + ["Competitor's Own Line", "Priority Score", "_pages"]
    comp_lines = {}  # competitor page index -> the name of its top-level service line on its own site
    for n in comps:
        tree = ss.service_tree(sites[n], brands.get(n, set()))
        by_key = {p["key"]: p for p in sites[n]["pages"]}
        index = {id(p): i for i, (m, p) in enumerate(content)}
        for r in tree:
            p = by_key.get(r["key"])
            if p is not None and id(p) in index:
                comp_lines[index[id(p)]] = r["path"][0] if len(r["path"]) > 1 else r["name"]
    rows, matched_yours = [], set()
    if comp_idx:
        S = vec.head(comp_idx, comp_idx)
        groups = [[comp_idx[k] for k in g] for g in _group(S, OFFER_GROUP)]
    else:
        groups = []
    for members in groups:
        sub = vec.head(members, members)
        centre = members[int(np.argmax(sub.sum(axis=1)))]
        p = content[centre][1]
        name = cl.topic_phrase(p["h1"] or p["_label"]) or cl.topic_phrase(p["_label"]) or p["_label"]
        if len(name.split()) > 6 or len(members) > 2:
            name = _name([vec.heads[m] for m in members], vec.idf, name, [content[m][1]["_label"] for m in members])
        name = ss.nice(name)
        covering = sorted({content[m][0] for m in members})
        best, best_sim = None, 0.0
        if your_idx:
            score = vec.head(your_idx, members).max(axis=1)
            k = int(np.argmax(score))
            best, best_sim = your_idx[k], float(score[k])
        status = "Covered" if best_sim >= COVERED else ("Possible match" if best_sim >= POSSIBLE else "Missing")
        if best is not None and status != "Missing":
            matched_yours.add(best)
        # where it fits among your services
        fits = ""
        if status != "Missing" and best is not None:
            r = next((r for r, i in zip(nodes, node_idx) if i == best), None)
            fits = line_of(r, False) if r else ""
        if not fits:
            fits = lines.place(members)[0]
        if not fits:
            own = Counter(comp_lines.get(m, "") for m in members if comp_lines.get(m)).most_common(1)
            fits = "New service line" + (f": {own[0][0]}" if own else "")
        coverage = len(covering) / max(len(comps), 1)
        pscore = round(100 * coverage * {"Missing": 1, "Possible match": 0.5}.get(status, 0))
        row = {"Fits Under": fits, "Service": name, "Your Status": status, "Priority": _priority(pscore),
               "Competitors With It": f"{len(covering)} of {len(comps)}",
               "Your Closest Page": content[best][1]["url"] if best is not None and best_sim >= POSSIBLE else "",
               "Match (%)": int(round(100 * best_sim)) if best is not None else 0,
               "Competitor's Own Line": ", ".join(sorted({comp_lines[m] for m in members if comp_lines.get(m)}))[:200],
               "Priority Score": pscore, "_pages": [content[m][1]["url"] for m in members]}
        _comp_columns(row, members, content, comps, labels)
        for m in members:
            content[m][1]["_topic"] = name
        rows.append(row)
    for i in your_idx:  # your services no competitor has
        if i in matched_yours:
            continue
        if comp_idx and float(vec.head([i], comp_idx).max()) >= POSSIBLE:
            continue
        p = content[i][1]
        r = next((r for r, j in zip(nodes, node_idx) if j == i), None)
        row = {"Fits Under": line_of(r, True) if r else "", "Service": ss.page_name(p), "Your Status": "Only you",
               "Priority": "", "Competitors With It": f"0 of {len(comps)}", "Your Closest Page": p["url"],
               "Match (%)": 100, "Competitor's Own Line": "", "Priority Score": 0, "_pages": []}
        _comp_columns(row, [], content, comps, labels)
        rows.append(row)
    df = pd.DataFrame(rows, columns=cols)
    if len(df):
        order = {"Missing": 0, "Possible match": 1, "Covered": 2, "Only you": 3}
        df["_new"] = df["Fits Under"].str.startswith("New service line").astype(int)
        df["_o"] = df["Your Status"].map(order)
        df = df.sort_values(["_new", "Fits Under", "_o", "Priority Score", "Service"],
                            ascending=[True, True, True, False, True]).drop(columns=["_o", "_new"]).reset_index(drop=True)
    return df


def _blog_gap(content, vec, lines, comps, labels, strictness, quick):
    """Blog posts of every site matched to your services (the topics), each competitor post checked against your
    posts, and posts about none of your services grouped as other topics."""
    posts = [i for i, (n, p) in enumerate(content) if p["type"] == "Blog post"]
    cols = ["Topic", "Service Line", "Your Status", "Priority", "Competitors With It", labels[0]] + \
           [labels[n] for n in comps] + ["Competitor Posts You Have No Match For"] + \
           [f"{labels[n]} Posts You Have No Match For" for n in comps] + ["Your Posts"] + \
           [f"{labels[n]} All Posts" for n in [0] + list(comps)] + ["Priority Score", "_unmatched"]
    post_cols = ["Topic", "Service Line", "Site", "Competitor Post", "URL", "Your Status", "Your Closest Post",
                 "Match (%)"]
    if not posts:
        return pd.DataFrame(columns=cols), pd.DataFrame(columns=post_cols)
    # 1. which of your services each post is about (a deep service rolls up to its line at L2)
    topic_of = {}
    for i in posts:
        path, _ = lines.place([i])
        if path:
            topic_of[i] = (path.split(" > ")[-1], path)
    # 2. the other posts: grouped among themselves
    rest = [i for i in posts if i not in topic_of]
    if rest:
        t = (QUICK_STRICTNESS if quick else TOPIC_STRICTNESS).get(strictness, 0.06)
        for g in _group(vec.sim(rest, rest), t):
            members = [rest[k] for k in g]
            if len(members) == 1:
                name = ss.nice(_short(content[members[0]][1]["_label"]))
            else:
                name = _name([vec.heads[m] for m in members], vec.idf, _short(content[members[0]][1]["_label"]),
                             [content[m][1]["_label"] for m in members])
            for m in members:
                topic_of[m] = (name, "Not one of your services")
    # 3. each competitor post: do you have a post like it?
    yours = [i for i in posts if content[i][0] == 0]
    post_rows = []
    match = {}
    theirs = [i for i in posts if content[i][0] != 0]
    if theirs:
        M = vec.sim(theirs, yours) if yours else np.zeros((len(theirs), 0))
        for k, i in enumerate(theirs):
            if M.shape[1]:
                j = int(np.argmax(M[k]))
                match[i] = (yours[j], float(M[k, j]))
            else:
                match[i] = (None, 0.0)
    for i in theirs:
        n, p = content[i]
        j, s = match[i]
        topic, line = topic_of[i]
        post_rows.append({"Topic": topic, "Service Line": line, "Site": labels[n], "Competitor Post": p["_label"],
                          "URL": p["url"], "Your Status": "You have a similar post" if s >= POST_MATCH
                          else "No match on your blog", "Your Closest Post": content[j][1]["url"] if j is not None else "",
                          "Match (%)": int(round(100 * s))})
    posts_df = pd.DataFrame(post_rows, columns=post_cols)
    # 4. one row per topic
    groups = defaultdict(list)
    for i in posts:
        groups[topic_of[i]].append(i)
    rows = []
    for (topic, line), members in groups.items():
        counts = Counter(content[m][0] for m in members)
        you = counts.get(0, 0)
        comp_counts = [counts.get(n, 0) for n in comps]
        covering = sum(1 for c in comp_counts if c)
        unmatched = [(content[m][1]["_label"], content[m][1]["url"], labels[content[m][0]]) for m in members
                     if content[m][0] != 0 and match.get(m, (None, 0))[1] < POST_MATCH]
        top = max(comp_counts) if comp_counts else 0
        if you == 0 and covering:
            status = "Missing"
        elif you and not covering:
            status = "Only you"
        elif you and top >= 2 and you < 0.5 * top:
            status = "Fewer posts"
        elif unmatched:
            status = "Some posts missing"
        elif you > top:
            status = "Ahead"
        else:
            status = "Even"
        coverage = covering / max(len(comps), 1)
        volume = min(1.0, len(unmatched) / max(2 * len(comps), 1))
        weight = {"Missing": 1, "Fewer posts": 0.7, "Some posts missing": 0.5}.get(status, 0)
        if line == "Not one of your services":
            weight *= 0.6  # a topic outside your services matters less than a gap in your own services
        pscore = round((60 * coverage + 40 * volume) * weight)
        row = {"Topic": topic, "Service Line": line, "Your Status": status, "Priority": _priority(pscore),
               "Competitors With It": f"{covering} of {len(comps)}", labels[0]: you,
               "Competitor Posts You Have No Match For": len(unmatched),
               "Your Posts": " | ".join(content[m][1]["_label"] for m in members if content[m][0] == 0)[:800],
               "Priority Score": pscore, "_unmatched": unmatched}
        for n, c in zip(comps, comp_counts):
            row[labels[n]] = c
            row[f"{labels[n]} Posts You Have No Match For"] = _join([u for t_, u, lab in unmatched if lab == labels[n]])
        for n in [0] + list(comps):
            row[f"{labels[n]} All Posts"] = _join([content[m][1]["url"] for m in members if content[m][0] == n])
        for m in members:
            content[m][1]["_topic"] = topic
        rows.append(row)
    df = pd.DataFrame(rows, columns=cols)
    order = {"Missing": 0, "Fewer posts": 1, "Some posts missing": 2, "Even": 3, "Ahead": 4, "Only you": 5}
    df["_o"] = df["Your Status"].map(order)
    df["_other"] = (df["Service Line"] == "Not one of your services").astype(int)
    df = df.sort_values(["_other", "_o", "Priority Score", "Topic"], ascending=[True, True, False, True]) \
        .drop(columns=["_o", "_other"]).reset_index(drop=True)
    if len(posts_df):
        posts_df["_o"] = (posts_df["Your Status"] != "No match on your blog").astype(int)
        posts_df = posts_df.sort_values(["_o", "Service Line", "Topic", "Site"]).drop(columns="_o").reset_index(drop=True)
    return df, posts_df


def _offer_gap(t, content, vec, comps, labels) -> pd.DataFrame:
    """Industry, location or category pages of the competitors grouped by topic, each checked against yours."""
    comp_idx = [i for i, (n, p) in enumerate(content) if n != 0 and p["type"] == t]
    your_idx = [i for i, (n, p) in enumerate(content) if n == 0 and p["type"] == t]
    yours_all = [i for i, (n, p) in enumerate(content) if n == 0 and p["type"] != "Blog post"]
    cols = ["Topic", "Your Status", "Priority", "Competitors With It", "Your Closest Page", "Match (%)"] + \
           [f"{labels[n]} Pages" for n in comps] + ["Priority Score", "_pages"]
    if not comp_idx and not your_idx:
        return pd.DataFrame(columns=cols)
    groups = []
    if t == "Location":
        by_city = defaultdict(list)
        for i in comp_idx:
            by_city[ss.find_city(content[i][1]) or content[i][1]["_label"].lower()].append(i)
        groups = [(city.replace("-", " ").title(), members) for city, members in by_city.items()]
    elif comp_idx:
        S = vec.head(comp_idx, comp_idx)
        for g in _group(S, OFFER_GROUP):
            members = [comp_idx[k] for k in g]
            sub = S[np.ix_(g, g)]
            p = content[members[int(np.argmax(sub.sum(axis=1)))]][1]
            name = cl.topic_phrase(p["h1"] or p["_label"]) or p["_label"]
            if len(name.split()) > 6 or len(members) > 2:
                name = _name([vec.heads[m] for m in members], vec.idf, name, [content[m][1]["_label"] for m in members])
            groups.append((ss.nice(name), members))
    rows, matched = [], set()
    for name, members in groups:
        covering = sorted({content[m][0] for m in members})
        best, best_sim = None, 0.0
        if t == "Location":
            city = ss.find_city(content[members[0]][1])
            for i in yours_all:
                if city and ss.find_city(content[i][1]) == city:
                    best, best_sim = i, 1.0
                    break
        elif yours_all:
            score = vec.head(yours_all, members).max(axis=1)
            score = score * np.array([1.0 if content[i][1]["type"] == t else 0.92 for i in yours_all], np.float32)
            k = int(np.argmax(score))
            best, best_sim = yours_all[k], float(score[k])
        status = "Covered" if best_sim >= COVERED else ("Possible match" if best_sim >= POSSIBLE else "Missing")
        if best is not None and status != "Missing":
            matched.add(best)
        coverage = len(covering) / max(len(comps), 1)
        pscore = round(100 * coverage * TYPE_WEIGHT.get(t, 0.6) * {"Missing": 1, "Possible match": 0.5}.get(status, 0))
        row = {"Topic": name, "Your Status": status, "Priority": _priority(pscore),
               "Competitors With It": f"{len(covering)} of {len(comps)}",
               "Your Closest Page": content[best][1]["url"] if best is not None and best_sim >= POSSIBLE else "",
               "Match (%)": int(round(100 * best_sim)) if best is not None else 0,
               "Priority Score": pscore, "_pages": [content[m][1]["url"] for m in members]}
        _comp_columns(row, members, content, comps, labels)
        for m in members:
            content[m][1]["_topic"] = name
        rows.append(row)
    for i in your_idx:
        if i in matched:
            continue
        p = content[i][1]
        if comp_idx and t != "Location" and float(vec.head([i], comp_idx).max()) >= POSSIBLE:
            continue
        if t == "Location" and any(ss.find_city(content[m][1]) == ss.find_city(p) for m in comp_idx):
            continue
        name = ss.find_city(p).replace("-", " ").title() if t == "Location" else ss.page_name(p)
        row = {"Topic": name, "Your Status": "Only you", "Priority": "", "Competitors With It": f"0 of {len(comps)}",
               "Your Closest Page": p["url"], "Match (%)": 100, "Priority Score": 0, "_pages": []}
        _comp_columns(row, [], content, comps, labels)
        rows.append(row)
    df = pd.DataFrame(rows, columns=cols)
    if len(df):
        order = {"Missing": 0, "Possible match": 1, "Covered": 2, "Only you": 3}
        df["_o"] = df["Your Status"].map(order)
        df = df.sort_values(["_o", "Priority Score", "Topic"], ascending=[True, False, True]).drop(columns="_o") \
            .reset_index(drop=True)
    return df


# --------------------------------------------------------------------------
# Downloads
# --------------------------------------------------------------------------
def _public(df: pd.DataFrame) -> pd.DataFrame:
    return df[[c for c in df.columns if not c.startswith("_")]]


def gap_excel(result: dict, info: dict, folders: pd.DataFrame) -> bytes:
    sheets = [("All gaps", result["gaps"]), ("Pages per type", result["counts"]), ("Services gap", result["services"]),
              ("Blog gap by topic", result["blog"]), ("Blog gap by post", result["posts"])]
    for t, name in (("Industry", "Industries"), ("Location", "Locations"), ("Category", "Categories")):
        if len(result["offers"][t]):
            sheets.append((name, result["offers"][t]))
    sheets += [("Your service lines", result["tree"]), ("Other content", result["other"]),
               ("Page types", folders), ("All pages", result["pages"]), ("Sites", result["sites"])]
    return checks.simple_excel("Content gap", info, result["numbers"], [(n, _public(t)) for n, t in sheets])


def gap_report(result: dict, info: dict, brand: dict = None) -> bytes:
    """A Word report (opens in Google Docs): services and blog topics to add, with competitor examples as links."""
    from docx import Document
    from docx.shared import Pt
    labels, comps = result["labels"], result["comps"]
    titles = result.get("titles", {})
    doc = Document()
    doc.styles["Normal"].font.name = "Arial"
    doc.styles["Normal"].font.size = Pt(10.5)
    report.apply_brand(doc, brand)
    doc.add_heading(f"Content gap report: {labels[0]}", level=0)
    doc.add_paragraph().add_run(report.brand_line(brand) + f"Prepared on {date.today().strftime('%d %B %Y')}. Compared "
                                f"with {', '.join(labels[n] for n in comps)}.").italic = True

    def link(p, url, fallback=""):
        report._link(p, url, titles.get(url) or fallback or report.url_label(url))

    def links(p, urls, limit=6):
        for k, u in enumerate(urls[:limit]):
            if k:
                p.add_run(", ")
            link(p, u)
        if len(urls) > limit:
            p.add_run(f" and {len(urls) - limit} more (see the Excel file)")

    nums = result["numbers"]
    doc.add_heading("Summary", level=1)
    for line in [f"{nums['Services missing']} competitor services have no matching page on your site, "
                 f"{nums['New service lines']} of them in service lines you do not offer.",
                 f"{nums['Blog topics missing']} blog topics are covered by competitors and not by you; "
                 f"{nums['Competitor posts with no match']} competitor posts have no similar post on your blog.",
                 f"{nums['Industry pages missing']} industry pages and {nums['Location pages missing']} location pages "
                 "are missing.",
                 f"{nums['High priority gaps']} gaps are high priority (most competitors cover them)."]:
        doc.add_paragraph(line, style="List Bullet")
    doc.add_paragraph("Only services and blog posts (and industry and location pages) are compared. Case studies, "
                      "resources, news and other pages are counted below but not compared. Priority: High when most "
                      "competitors have it and you do not, Medium when some do, Low when one does.")
    doc.add_heading("Pages per type", level=1)
    c = result["counts"]
    report._table(doc, list(c.columns), [["" if pd.isna(v) else v for v in r] for r in c.values.tolist()])

    sv = result["services"]
    doc.add_heading("Services to add, by your service line", level=1)
    todo = sv[sv["Your Status"].isin(["Missing", "Possible match"]) & ~sv["Fits Under"].str.startswith("New service line")]
    if todo.empty:
        doc.add_paragraph("Within your service lines, you have a page for every service the competitors have.")
    for line, rows in todo.groupby("Fits Under", sort=False):
        doc.add_heading(line or "Other", level=2)
        for _, r in rows.iterrows():
            q = doc.add_paragraph(style="List Bullet")
            q.add_run(r["Service"]).bold = True
            q.add_run(f" ({r['Priority'] or 'Low'} priority, {r['Competitors With It']} competitors"
                      + ("; you may have it: " if r["Your Status"] == "Possible match" else "") )
            if r["Your Status"] == "Possible match" and r["Your Closest Page"]:
                link(q, r["Your Closest Page"])
            q.add_run("). Competitor pages: ")
            links(q, r["_pages"])
    new = sv[sv["Fits Under"].str.startswith("New service line") & (sv["Your Status"] == "Missing")]
    if len(new):
        doc.add_heading("Services in lines you do not offer", level=1)
        doc.add_paragraph("Competitor services that fit none of your service lines. Add them only if they fit your "
                          "business plans.")
        for line, rows in new.groupby("Fits Under", sort=False):
            q = doc.add_paragraph(style="List Bullet")
            q.add_run(line.replace("New service line: ", "") + ": ").bold = True
            q.add_run(", ".join(rows["Service"].head(15)) + ". Examples: ")
            links(q, [u for ps in rows["_pages"] for u in ps], 4)

    blog = result["blog"]
    if len(blog):
        doc.add_heading("Blog topics to cover", level=1)
        lines = blog[blog["Your Status"].isin(["Missing", "Fewer posts", "Some posts missing"])]
        if lines.empty:
            doc.add_paragraph("Your blog has a similar post for every competitor post on your services.")
        for _, r in lines.head(40).iterrows():
            q = doc.add_paragraph(style="List Bullet")
            counts = ", ".join(f"{labels[n]} {r[labels[n]]}" for n in comps)
            q.add_run(r["Topic"]).bold = True
            q.add_run(f" ({r['Service Line']}; {r['Your Status'].lower()}, {r['Priority'] or 'Low'} priority; you "
                      f"{r[labels[0]]}, {counts}). Competitor posts you have no match for: ")
            for k, (t_, u, lab) in enumerate(r["_unmatched"][:6]):
                if k:
                    q.add_run(", ")
                report._link(q, u, t_)
                q.add_run(f" ({lab})")
            if len(r["_unmatched"]) > 6:
                q.add_run(f" and {len(r['_unmatched']) - 6} more (see the Excel file)")

    for t, head in (("Industry", "Industry pages to add"), ("Location", "Location pages to add"),
                    ("Category", "Categories to add")):
        df = result["offers"][t]
        todo = df[df["Your Status"].isin(["Missing", "Possible match"])] if len(df) else df
        if not len(todo):
            continue
        doc.add_heading(head, level=1)
        for _, r in todo.head(30).iterrows():
            q = doc.add_paragraph(style="List Bullet")
            q.add_run(r["Topic"]).bold = True
            q.add_run(f" ({r['Priority'] or 'Low'} priority, {r['Competitors With It']} competitors). Examples: ")
            links(q, r["_pages"], 4)

    doc.add_heading("Sites compared", level=1)
    for _, r in result["sites"].iterrows():
        q = doc.add_paragraph(style="List Bullet")
        q.add_run(f"{r['Site']} ({r['Role']}): ").bold = True
        q.add_run(f"{r['URLs Found']} URLs found, {r['Pages Read']} pages read, {r['Services']} service pages, "
                  f"{r['Blog Posts']} blog posts. {r['_warnings']}")
    doc.add_heading("How the comparison works", level=1)
    doc.add_paragraph("Every URL is sorted into a page type from the site's menus, breadcrumbs, URL folders, sitemap "
                      "file names, schema (ignored when a site puts the same schema on every page), published dates and "
                      "URL words. Your services are arranged as a tree (L1, L2, L3) from the breadcrumbs, menus, URL "
                      "folders and links. Competitor services are matched to yours by the words in their titles, H1s and "
                      "URLs; blog posts are matched to your services and to your posts by their titles and text. The tool "
                      "reads words, not meaning, so check close calls (Possible match) by hand.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


apply_types = ss.apply_types  # used by the screen and the tests


def folder_table(sites: list, labels: list) -> pd.DataFrame:
    """One row per site and URL group, with the type found, why, and an editable 'Use As' column."""
    rows = []
    for n, s in enumerate(sites):
        groups = defaultdict(list)
        for p in s["pages"]:
            groups[p["group"]].append(p)
        for g, members in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            types = Counter(p["auto"] for p in members)
            t, k = types.most_common(1)[0]
            why = Counter(p["why"] for p in members if p["auto"] == t).most_common(1)[0][0]
            rows.append({"Site": labels[n], "URL Group": g, "Pages": len(members), "Detected As": t,
                         "Mixed": "" if len(types) == 1 else ", ".join(f"{a} {b}" for a, b in types.most_common()),
                         "Why": why, "Use As": t, "Example": members[0]["url"], "_site": n})
    return pd.DataFrame(rows, columns=["Site", "URL Group", "Pages", "Detected As", "Mixed", "Why", "Use As", "Example",
                                       "_site"])

