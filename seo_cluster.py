"""
SEO Audit Toolkit - engine for the Content clusters tool (no screen code in this file)

Groups a site's pages by topic, finds the pillar page of each topic cluster and checks the internal links
between the pillar and its cluster pages. No API and no AI service: everything comes from the pages' own
text, URLs and links.

  1. cluster_hook()   while each page is checked: keeps its title, H1, H2s, meta description, main text and links
  2. prepare()        after the check: page types, pages left out (and why), topic words of every page
                      (TF-IDF over title, H1, URL, H2s and main text; text repeated on many pages, such as
                      calls to action, is left out)
  3. find_clusters()  pages grouped by topic (average-linkage clustering of the topic words; a link between two
                      pages, or one page sitting in the other's URL folder, counts a little too)
  4. analyse()        pillar of each cluster, missing links (with the sentence to link from), pillars missing,
                      orphan and unclustered pages, topical authority score, and the tables for the screen
  5. clusters_excel() and clusters_brief()   the downloads (Excel opens in Google Sheets, Word in Google Docs)
"""

import io
import math
import re
import zlib
from collections import Counter, defaultdict
from datetime import date
from urllib.parse import urlsplit

import numpy as np
import pandas as pd

import seo_checks as checks
import seo_content as content
import seo_core as core
import seo_report as report

# --------------------------------------------------------------------------
# Settings you can safely change
# --------------------------------------------------------------------------
# How alike pages must be (average topic similarity, 0 to 1) to share a cluster
STRICTNESS = {"Loose": 0.05, "Balanced": 0.07, "Strict": 0.10}
DEFAULT_STRICTNESS = "Balanced"
PILLAR_MIN_SCORE = 40        # below this the best page of a cluster is not counted as its pillar
TARGET_WORDS = 800           # median words of main content that gets full marks for content depth
FULL_CLUSTER_PAGES = 10      # pages in a cluster that get full marks for coverage
REPEAT_SHARE = 20            # text blocks found on this % of pages (at least 3) are template text, left out
MAX_BODY_WORDS = 1500        # main-content words read per page for its topic
LINK_BONUS = 0.02            # added to the similarity of two pages when one links to the other in its content
FOLDER_BONUS = 0.03          # added when one page sits in the other's URL folder (/guide/ and /guide/part-1)
# How much each part of a page counts for its topic (the main text counts 1 per word)
WEIGHTS = {"title": 3.0, "h1": 3.0, "url": 2.0, "h2": 1.5, "meta": 1.0}
MIN_WORDS = 15               # pages with fewer words (title, H1 and text together) are left out
EXACT_LIMIT = 2500           # up to this many pages are compared pair by pair; above it pages are pre-grouped

# Page types, from the URL and schema. Utility and archive pages are left out of the clusters.
UTILITY_SEGMENTS = {
    "contact", "contact-us", "contactus", "about", "about-us", "aboutus", "our-story", "team", "our-team", "careers",
    "jobs", "privacy", "privacy-policy", "terms", "terms-and-conditions", "terms-of-service", "terms-of-use",
    "cookie-policy", "cookies", "disclaimer", "refund-policy", "return-policy", "returns", "refunds",
    "shipping-policy", "shipping", "cancellation-policy", "cart", "basket", "checkout", "my-account", "account",
    "login", "log-in", "signin", "sign-in", "register", "signup", "sign-up", "wishlist", "search", "thank-you",
    "thankyou", "thanks", "sitemap", "html-sitemap", "track-order", "order-tracking", "compare", "legal",
    "imprint", "accessibility", "feed", "amp", "wp-login.php", "testimonials", "reviews-page",
}
UTILITY_START = re.compile(r"^(privacy|terms|cookie|refund|return|shipping|cancellation|disclaimer|thank)(-|$)")
LISTING_ROOTS = {"blog", "blogs", "news", "articles", "insights", "resources", "posts", "stories", "updates",
                 "knowledge-base", "learn"}
ARCHIVE_SEGMENTS = {"tag", "tags", "author", "authors", "category", "categories", "topic", "topics", "archive",
                    "archives"}
PRODUCT_SEGMENTS = {"product", "products", "item", "items", "p"}
CATEGORY_SEGMENTS = {"collections", "collection", "product-category", "product-categories", "shop", "store",
                     "catalog", "catalogue", "department", "c"}
# URL folders that say nothing about the topic
GENERIC_FOLDERS = LISTING_ROOTS | ARCHIVE_SEGMENTS | PRODUCT_SEGMENTS | CATEGORY_SEGMENTS | {
    "services", "service", "solutions", "pages", "page", "en", "in", "us", "uk", "hi", "index", "html", "htm",
    "php", "aspx", "www", "guides", "guide", "resources",
}
# How suitable each page type is as a pillar (0 to 1)
TYPE_PILLAR = {"Page": 1.0, "Category": 1.0, "Blog post": 0.45, "Archive": 0.6, "Product": 0.0}

STOP = set("""
a about above across after again against all almost along already also although always am among an and another any
anyone anything are around as at away back be became because become been before being below best better between
both but by can cannot could did do does doing done down during each either else enough etc even ever every few
find first for from further get gets getting give go goes going good got great had has have having he her here hers
herself him himself his how however i if in into is it its itself just keep know known last least less let like
likely made make makes making many may me might more most much must my myself near need needs never new next no
nor not now of off often on once one only onto or other others our ours ourselves out over own per perhaps please
quite rather really right said same see seen shall she should show since so some something sometimes soon still
such sure take than that the their theirs them themselves then there these they thing things this those though
through thus to together too toward towards two under until up upon us use used uses using very via want was way
ways we well were what whatever when where whether which while who whom whose why will with within without would
yet you your yours yourself yourselves
click read learn view home page pages website site sites contact call email today here now free top new latest
welcome thank thanks please us our we you your get started let lets discover explore browse shop buy order
also every day days time times year years month months week weeks within always never one two three four five six
seven eight nine ten first second third part step steps easy simple quick quickly simply full complete ultimate
guide guides tips tip ways way best top list lists help helps helping need needs needed want wants like likes
including include includes included lot lots kind kinds type types different important just many much more most
""".split())
_TOKEN = re.compile(r"(?:[^\W_]|[̀-ͯऀ-෿])+(?:['’.](?:[^\W_]|[ऀ-෿])+)*")
_TITLE_SPLIT = re.compile(r"\s+[|–—•·~»]\s+|\s+-\s+|\s*\|\s*")
_NOT_PLURAL = {"news", "ads", "analytics", "series", "species", "physics", "ethics", "economics", "always", "less",
               "business", "process", "access", "address", "class", "glass", "dress", "status", "campus", "bonus",
               "focus", "virus", "census", "canvas", "atlas", "alias", "gas", "this", "its", "is", "has", "was", "does",
               "seo", "sms", "aws", "dns", "cms", "kpis", "faqs", "plus", "us"}


def stem(w: str) -> str:
    """A light singular form: 'reviews' and 'review' are the same topic word."""
    if w in _NOT_PLURAL:
        return w
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is", "'s", "’s")):
        return w[:-1]
    return w


def page_key(url: str) -> str:
    """One form per page, used to match links to pages: host without www., path without the end slash, query."""
    try:
        p = urlsplit((url or "").strip())
    except ValueError:
        return (url or "").strip()
    path = (p.path or "/").rstrip("/") or "/"
    return core.host_key(url) + path + (f"?{p.query}" if p.query else "")


def _segments(url: str) -> list:
    try:
        path = urlsplit(url).path or "/"
    except ValueError:
        return []
    return [s for s in path.lower().split("/") if s]


def page_type(url: str, schema_types: str = "") -> str:
    """Home, Utility, Archive, Category, Product, Blog post or Page (service, landing page, guide...)."""
    segs = _segments(url)
    schema = (schema_types or "").lower()
    if not segs:
        return "Home"
    last = segs[-1]
    if any(s in UTILITY_SEGMENTS for s in segs) or UTILITY_START.match(last):
        return "Utility"
    if "page" in segs[:-1] and last.isdigit():
        return "Archive"
    if len(segs) == 1 and (last in LISTING_ROOTS or last in ARCHIVE_SEGMENTS):
        return "Archive"
    if len(segs) == 1 and last in CATEGORY_SEGMENTS:
        return "Category"
    if any(s in PRODUCT_SEGMENTS for s in segs[:-1]):
        return "Product"
    if any(s in CATEGORY_SEGMENTS for s in segs[:-1]):
        return "Category"
    if any(s in ARCHIVE_SEGMENTS for s in segs[:-1]):
        return "Archive"
    if segs[0] in LISTING_ROOTS or re.match(r"(19|20)\d\d$", segs[0]):
        return "Blog post"
    # a category page often lists products with Product schema inside an ItemList, so the list comes first
    if re.search(r"\b(collectionpage|itemlist|offercatalog)\b", schema):
        return "Category"
    if re.search(r"\bproduct(group)?\b", schema):
        return "Product"
    if re.search(r"\b(blogposting|newsarticle|article|techarticle|report)\b", schema):
        return "Blog post"
    return "Page"


# --------------------------------------------------------------------------
# 1. While each page is checked
# --------------------------------------------------------------------------
def cluster_hook(crawling: bool = False) -> dict:
    """Page-check options that keep what the clustering needs (compressed) and drop the rest.

    crawling  True when the pages come from a crawl: the crawler still needs each page's links to go on"""
    def after(row: dict):
        x = row["_x"]
        try:
            if x.get("parsed") and row["Final Status Code"] == 200:
                base = row["Final URL"] or row["URL"]
                site = core.host_key(base)
                links_all = set()
                for url, anchor, _ in x.get("links", []):
                    if core.host_key(url) == site:
                        links_all.add(page_key(url))
                in_content = {}
                if x.get("html"):
                    for url, anchor in content.content_links(x["html"], base):
                        if core.host_key(url) == site:
                            in_content.setdefault(page_key(url), anchor)
                marked = (x.get("main_text_marked") or x.get("main_text") or "")[:120_000]
                x["cl"] = {"h2s": list(x.get("h2s") or [])[:40], "links_all": links_all, "links_content": in_content,
                           "text": zlib.compress(marked.encode("utf-8", "replace"), 6)}
        finally:
            for k in ("html", "headers", "main_text_marked", "main_text", "intro_text", "h2s", "images"):
                x.pop(k, None)
            if not crawling:
                x.pop("links", None)
    return {"links": True, "text": True, "keep_html": True, "marked": True, "after": after}


def _text(x: dict) -> str:
    raw = (x.get("cl") or {}).get("text")
    return zlib.decompress(raw).decode("utf-8", "replace") if raw else ""


# --------------------------------------------------------------------------
# 2. Topic words of every page
# --------------------------------------------------------------------------
def _brands(titles: list) -> set:
    """Title parts repeated on many pages (the brand name): left out of the topic words and phrases."""
    counts = Counter()
    for t in titles:
        parts = [p.strip().lower() for p in _TITLE_SPLIT.split(t or "") if p.strip()]
        if len(parts) > 1:
            counts.update({parts[0], parts[-1]})
    need = max(3, math.ceil(len(titles) * 0.05))
    return {p for p, n in counts.items() if n >= need and len(p.split()) <= 4}


def clean_title(title: str, brands: set) -> str:
    parts = [p.strip() for p in _TITLE_SPLIT.split(title or "") if p.strip()]
    kept = [p for p in parts if p.lower() not in brands]
    return " - ".join(kept or parts[:1])


def anchor_phrase(text: str) -> str:
    """A short phrase to use as anchor text: the heading up to a colon or dash, without 'how to'."""
    t = core.clean(re.split(r"\s*[:|–—]\s+|\s+-\s+|\?\s*", text or "")[0])
    t = re.sub(r"^(how to|what is|what are|why|a|an|the)\s+", "", t, flags=re.I)
    t = re.sub(r"^\d+\s+", "", t)
    return t.rstrip(".,!? ")


_TOPIC_TRIM = [
    re.compile(r"^(the\s+)?((complete|ultimate|definitive|beginner'?s?|quick|simple|step by step|essential)\s+)*"
               r"(guide|introduction|handbook)\s+(to|for|on)\s+", re.I),
    re.compile(r"\s+(services?|solutions|agency|company|experts?|consultants?|guide|explained|tips|checklist|"
               r"best practices|basics|online|in india|near me|for small businesses|for businesses)$", re.I),
    re.compile(r"^(best|top|our|affordable|professional|expert)\s+", re.I),
]


def topic_phrase(text: str) -> str:
    """A cluster name from a pillar heading: 'Local SEO Services' -> 'Local SEO'."""
    t = anchor_phrase(text)
    for _ in range(2):
        for pat in _TOPIC_TRIM:
            t = pat.sub("", t).strip()
    return t[:1].upper() + t[1:] if t else ""


def _add_terms(text: str, weight: float, counts: Counter, surfaces: dict = None, max_words: int = 0,
               bigrams: bool = True):
    """Adds the topic words and two-word phrases of a text to counts (stop words break phrases)."""
    prev, n, last_end = None, 0, 0
    for m in _TOKEN.finditer(text or ""):
        gap = text[last_end:m.start()]
        last_end = m.end()
        if prev and gap.strip():
            prev = None  # punctuation between two words: not a phrase
        raw = m.group(0)
        w = raw.lower().strip(".'’")
        if w.endswith(("'s", "’s")):
            w = w[:-2]
        if len(w) < 2 or w in STOP or w.replace(".", "").isdigit():
            prev = None
            continue
        n += 1
        if max_words and n > max_words:
            break
        s = stem(w)
        counts[s] += weight
        if surfaces is not None:
            surfaces[s][raw] += 1
        if prev and bigrams:
            pair = prev[0] + " " + s
            counts[pair] += weight
            if surfaces is not None:
                surfaces[pair][prev[1] + " " + raw] += 1
        prev = (s, raw)


def _url_words(url: str) -> str:
    segs = [s for s in _segments(url) if s not in GENERIC_FOLDERS]
    return " / ".join(re.sub(r"\.(html?|php|aspx?)$", "", s).replace("-", " ").replace("_", " ") for s in segs[-2:])


def prepare(rows: list, include_archives: bool = False) -> dict:
    """Everything the clustering needs, from the checked rows. Slow part; run once per check."""
    pages, left_out = [], []
    by_key, redirect_to = {}, {}
    sources = {}  # page key -> (links in content, all links) for every page read, left out or not
    direct = {page_key(r["URL"]) for r in rows if not (r["Redirect Hops"] and page_key(r["URL"]) != page_key(r["Final URL"] or r["URL"]))}
    for r in rows:
        url = r["URL"]
        final = r["Final URL"] or url
        k_in, k_final = page_key(url), page_key(final)
        status = r["Final Status Code"]
        x = r["_x"]
        if r["Redirect Hops"] and k_in != k_final:
            redirect_to[k_in] = k_final
        cl = x.get("cl")
        if cl and k_final not in sources:
            sources[k_final] = (set(cl["links_content"]), cl["links_all"])
        ptype = page_type(final, r.get("Schema Types", ""))
        if r["Redirect Hops"] and k_in != k_final:
            left_out.append({"URL": url, "Reason": f"Redirects to {final}" + (f" (which answers {status})" if status != 200 else ""),
                             "Page Type": page_type(url), "Status": r["Status Code"]})
            if k_final in direct or k_final in by_key:
                continue  # the page it lands on is checked on its own
            url = final  # the page it lands on was not in the list: use it
        reason = ""
        if status is None:
            reason = f"Did not load ({r['Fetch Error'] or 'no answer'})"
        elif status != 200:
            reason = f"Answers {status}"
        elif x.get("non_html") or not cl:
            reason = "Not an HTML page" if x.get("non_html") else "Could not be read"
        elif r["Indexable"] != "Yes":
            reason = "Not indexable: " + (r["Indexability Reason"] or "noindex or canonical to another page")
        elif ptype == "Home":
            reason = "Homepage (it covers the whole site, so it is not part of one topic)"
        elif ptype == "Utility":
            reason = "Utility page (contact, about, policy, account, cart...)"
        elif ptype == "Archive" and not include_archives:
            reason = "Archive or listing page (blog listing, category, tag, author or pagination)"
        if not reason and k_final in by_key:
            reason = f"Same page as {pages[by_key[k_final]]['url']}"
        if reason:
            left_out.append({"URL": url, "Reason": reason, "Page Type": ptype,
                             "Status": status if status is not None else r["Fetch Error"]})
            continue
        by_key[k_final] = len(pages)
        pages.append({"url": final, "key": k_final, "title": r["Title"] or "", "h1": r["H1"] or "",
                      "meta": r["Meta Description"] or "", "type": ptype, "words": r["Word Count"] or 0,
                      "depth": r.get("Crawl Depth"), "x": x})

    titles = [p["title"] for p in pages]
    brands = _brands(titles)
    for p in pages:
        p["clean_title"] = clean_title(p["title"], brands)
    # repeated text blocks (calls to action, shared intros, product card text) are template text
    block_df = Counter()
    texts = []
    for p in pages:
        t = _text(p["x"])
        texts.append(t)
        block_df.update({re.sub(r"\W+", " ", b.lower()).strip() for b in t.split(core.BLOCK_MARK) if len(b.split()) >= 3})
    need = max(3, math.ceil(len(pages) * REPEAT_SHARE / 100))
    template = {b for b, n in block_df.items() if n >= need}

    surfaces = defaultdict(Counter)
    docs = []
    for p, t in zip(pages, texts):
        counts = Counter()
        heads = Counter()
        _add_terms(p["clean_title"], WEIGHTS["title"], counts, surfaces)
        if core.clean(p["h1"]).lower() != core.clean(p["clean_title"]).lower():
            _add_terms(p["h1"], WEIGHTS["h1"], counts, surfaces)
        else:  # the same words in the title and the H1 count once and a half, not twice
            _add_terms(p["h1"], WEIGHTS["h1"] / 2, counts, surfaces)
        _add_terms(_url_words(p["url"]), WEIGHTS["url"], counts, surfaces)
        for h in p["x"]["cl"]["h2s"]:
            _add_terms(h, WEIGHTS["h2"], counts, surfaces)
        _add_terms(p["meta"], WEIGHTS["meta"], counts)
        _add_terms(p["clean_title"] + " . " + p["h1"], 1.0, heads)
        body = f" {core.BLOCK_MARK} ".join(b for b in t.split(core.BLOCK_MARK)
                                           if re.sub(r"\W+", " ", b.lower()).strip() not in template)
        bc = Counter()
        _add_terms(body, 1.0, bc, max_words=MAX_BODY_WORDS)
        for term, n in bc.items():
            if " " not in term or n >= 2:  # a two-word phrase must repeat in the text to count
                counts[term] += n
        p["text_words"] = sum(1 for _ in _TOKEN.finditer(body))
        p["heads"] = set(heads)
        docs.append(counts)
        p["body"] = zlib.compress(body.encode("utf-8", "replace"), 6)
    for p, d in zip(pages, docs):
        if sum(1 for t in d if " " not in t) < 3 and p["text_words"] + len((p["h1"] + p["title"]).split()) < MIN_WORDS:
            p["too_short"] = True

    n = len(pages)
    df = Counter()
    for d in docs:
        df.update(d.keys())
    max_df = n * (0.5 if n >= 12 else 0.75)
    vocab = [t for t, c in df.items() if 2 <= c <= max_df] if n >= 3 else list(df)
    cap = 6000 if n <= EXACT_LIMIT else 2500
    if len(vocab) > cap:
        vocab = sorted(vocab, key=lambda t: (-df[t], t))[:cap]
    vid = {t: i for i, t in enumerate(vocab)}
    idf = np.array([math.log((1 + n) / (1 + df[t])) + 1 for t in vocab], dtype=np.float32)
    X = np.zeros((n, len(vocab)), dtype=np.float32)
    norms = np.zeros(n, dtype=np.float64)
    idf_one = math.log((1 + n) / 2) + 1  # a word found on this page only
    for i, d in enumerate(docs):
        total = 0.0
        for t, c in d.items():
            w = 1 + math.log(max(c, 1.0))
            j = vid.get(t)
            if j is not None:
                X[i, j] = w * idf[j]
                total += float(X[i, j]) ** 2
            elif df[t] == 1:
                total += (w * idf_one) ** 2  # words only this page uses still make it less like the others
        norms[i] = math.sqrt(total)
    norms[norms == 0] = 1
    X /= norms[:, None].astype(np.float32)

    # links: content and all, with redirects followed
    def resolve(k):
        seen = 0
        while k in redirect_to and seen < 5:
            k, seen = redirect_to[k], seen + 1
        return k
    content_in, all_in, content_from_hubs = defaultdict(set), defaultdict(set), defaultdict(set)
    hub_keys = set()
    for row in left_out:
        if row["Page Type"] in ("Home", "Archive"):
            hub_keys.add(page_key(row["URL"]))
    for src, (c_links, a_links) in sources.items():
        for k in c_links:
            k = resolve(k)
            if k != src:
                content_in[k].add(src)
                if src in hub_keys:
                    content_from_hubs[k].add(src)
        for k in a_links:
            k = resolve(k)
            if k != src:
                all_in[k].add(src)
    out_content = []
    for p in pages:
        s = sources.get(p["key"], (set(), set()))
        out_content.append({resolve(k) for k in s[0]} - {p["key"]})
        p["anchors"] = {resolve(k): a for k, a in p["x"]["cl"]["links_content"].items()}
        p["links_all_out"] = {resolve(k) for k in p["x"]["cl"]["links_all"]}
    # pairs that get a small bonus: a link in the content, or one page inside the other's URL folder
    bonus = defaultdict(dict)  # page -> {other page: bonus}, the same both ways
    for i, p in enumerate(pages):
        for k in out_content[i]:
            j = by_key.get(k)
            if j is not None and j != i:
                bonus[i][j] = bonus[j][i] = LINK_BONUS
    folder_pairs = []
    for i, p in enumerate(pages):
        try:
            host = core.host_key(p["url"])
            path = (urlsplit(p["url"]).path or "/").rstrip("/")
        except ValueError:
            continue
        parts = path.split("/")
        for cut in range(len(parts) - 1, 1, -1):
            j = by_key.get(host + "/".join(parts[:cut]))
            if j is not None and j != i:
                folder_pairs.append((j, i))  # j is the parent folder page of i
    for j, i in folder_pairs:
        bonus[i][j] = bonus[j][i] = bonus[i].get(j, 0) + FOLDER_BONUS
    for p in pages:
        p.pop("x", None)
    return {"pages": pages, "left_out": left_out, "X": X, "vocab": vocab, "idf": idf, "surfaces": surfaces,
            "df": {t: df[t] for t in vocab},
            "by_key": by_key, "out_content": out_content, "content_in": content_in, "all_in": all_in,
            "content_from_hubs": content_from_hubs, "bonus": dict(bonus),
            "brands": brands, "docs_heads": [p["heads"] for p in pages]}


# --------------------------------------------------------------------------
# 3. Grouping pages by topic
# --------------------------------------------------------------------------
def _bonus(S: np.ndarray, model: dict, index: dict):
    """Adds the link and folder bonus to a similarity matrix. index maps page number -> row of S."""
    adj = model["bonus"]
    for m, row in index.items():
        for j, b in adj.get(m, {}).items():
            col = index.get(j)
            if col is not None and S[row, col] > 0.02:  # only pages that already share some topic words
                S[row, col] += b
    np.minimum(S, 1.0, out=S)


def similarity(model: dict, members: list) -> np.ndarray:
    X = model["X"][members]
    S = X @ X.T
    _bonus(S, model, {m: n for n, m in enumerate(members)})
    return S


def _average_linkage(S: np.ndarray, threshold: float, sizes=None) -> list:
    """Merges the two most alike groups until no two groups are at least `threshold` alike on average."""
    n = S.shape[0]
    if n == 0:
        return []
    D = np.array(S, dtype=np.float32, copy=True)
    np.fill_diagonal(D, -np.inf)
    sizes = np.ones(n, dtype=np.float64) if sizes is None else np.asarray(sizes, dtype=np.float64).copy()
    active = np.ones(n, dtype=bool)
    groups = [[i] for i in range(n)]
    arg = D.argmax(axis=1)
    best = D[np.arange(n), arg]
    while True:
        i = int(np.argmax(best))
        if not np.isfinite(best[i]) or best[i] < threshold:
            break
        j = int(arg[i])
        si, sj = sizes[i], sizes[j]
        with np.errstate(invalid="ignore"):
            new = ((si * D[i] + sj * D[j]) / (si + sj)).astype(np.float32)
        new[~active] = -np.inf
        new[i] = new[j] = -np.inf
        D[i, :] = new
        D[:, i] = new
        D[j, :] = -np.inf
        D[:, j] = -np.inf
        sizes[i] = si + sj
        active[j] = False
        groups[i] += groups[j]
        groups[j] = []
        best[j] = -np.inf
        stale = active & ((arg == i) | (arg == j))
        stale[i] = True
        upd = active & ~stale & (new > best)
        best[upd] = new[upd]
        arg[upd] = i
        rows = np.where(stale)[0]
        if len(rows):
            sub = D[rows]
            a = sub.argmax(axis=1)
            arg[rows] = a
            best[rows] = sub[np.arange(len(rows)), a]
    return [g for g in groups if g]


def _micro_groups(X: np.ndarray, k: int, rounds: int = 8) -> list:
    """Spherical k-means: many small groups of very alike pages (used before clustering a large site)."""
    rng = np.random.default_rng(7)
    n = X.shape[0]
    C = X[rng.choice(n, size=k, replace=False)].copy()
    assign = np.zeros(n, dtype=np.int64)
    for _ in range(rounds):
        norms = np.linalg.norm(C, axis=1)
        norms[norms == 0] = 1
        assign = np.empty(n, dtype=np.int64)
        for start in range(0, n, 2000):
            assign[start:start + 2000] = (X[start:start + 2000] @ (C / norms[:, None]).T).argmax(axis=1)
        C = np.zeros_like(C)
        np.add.at(C, assign, X)
    out = defaultdict(list)
    for i, a in enumerate(assign.tolist()):
        out[a].append(i)
    return list(out.values())


def find_clusters(model: dict, strictness: str = DEFAULT_STRICTNESS) -> list:
    """Clusters as [{"id": "C1", "members": [page numbers]}], biggest first. Pages alone are left unclustered."""
    pages, X = model["pages"], model["X"]
    usable = [i for i, p in enumerate(pages) if not p.get("too_short") and np.any(X[i])]
    threshold = STRICTNESS.get(strictness, STRICTNESS[DEFAULT_STRICTNESS])
    if len(usable) < 2:
        return []
    if len(usable) <= EXACT_LIMIT:
        S = similarity(model, usable)
        groups = [[usable[g] for g in grp] for grp in _average_linkage(S, threshold)]
    else:
        Xu = X[usable]
        micro = _micro_groups(Xu, min(EXACT_LIMIT, math.ceil(len(usable) / 5)))
        means = np.stack([Xu[m].mean(axis=0) for m in micro])
        S = means @ means.T  # the average similarity between the pages of two groups
        merged = _average_linkage(S, threshold, [len(m) for m in micro])
        groups = [[usable[i] for g in grp for i in micro[g]] for grp in merged]
    groups = [sorted(g) for g in groups if len(g) >= 2]
    groups.sort(key=lambda g: (-len(g), g[0]))
    return [{"id": f"C{n + 1}", "members": g} for n, g in enumerate(groups)]


def apply_changes(clusters: list, changes: list) -> list:
    """The clusters after the changes made on screen: ("pillar", cluster id, page number or -1 for none),
    ("merge", cluster id, other cluster id), ("move", page number, cluster id or "" for unclustered)."""
    out = [{"id": c["id"], "members": list(c["members"]), "pillar": c.get("pillar")} for c in clusters]
    by_id = {c["id"]: c for c in out}
    for change in changes or []:
        kind = change[0]
        if kind == "pillar" and change[1] in by_id:
            by_id[change[1]]["pillar"] = change[2]
        elif kind == "merge" and change[1] in by_id and change[2] in by_id and change[1] != change[2]:
            a, b = by_id[change[1]], by_id.pop(change[2])
            a["members"] = sorted(set(a["members"]) | set(b["members"]))
            out.remove(b)
        elif kind == "move":
            page, target = change[1], change[2]
            for c in out:
                if page in c["members"]:
                    c["members"].remove(page)
                    if c.get("pillar") == page:
                        c["pillar"] = None
            if target in by_id:
                by_id[target]["members"] = sorted(set(by_id[target]["members"]) | {page})
    return [c for c in out if len(c["members"]) >= 2]


# --------------------------------------------------------------------------
# 4. Pillars, links, scores and tables
# --------------------------------------------------------------------------
def _surface(model: dict, term: str) -> str:
    forms = model["surfaces"].get(term)
    if not forms:
        return term
    best = forms.most_common(1)[0][0]
    return best


def _cluster_name(model: dict, members: list, pillar, blog_mode: bool = False) -> str:
    pages = model["pages"]
    if blog_mode:  # blog posts: the phrase most titles share ('Google Ads'), not one post's title
        common = _cluster_name(model, members, None)
        if " " in common or pillar is None:
            return common
    if pillar is not None:
        p = pages[pillar]
        name = topic_phrase(p["h1"] or p["clean_title"]) or topic_phrase(p["clean_title"])
        if name and len(name.split()) <= 6:
            return name
    # the phrase found in the most titles / H1s of the cluster (two- and three-word phrases preferred)
    heads = Counter()
    for m in members:
        heads.update(model["docs_heads"][m])
    vid = {t: i for i, t in enumerate(model["vocab"])}
    idf = model["idf"]

    def score(term):
        j = vid.get(term)
        return heads[term] * (float(idf[j]) if j is not None else 1.0)
    singles = sorted((t for t in heads if " " not in t and heads[t] >= 2), key=lambda t: (-score(t), t))
    pairs = sorted((t for t in heads if " " in t and heads[t] >= 2), key=lambda t: (-score(t), t))
    name = ""
    if singles:
        top = singles[0]
        name = top
        for pair in pairs:
            if top in pair.split() and heads[pair] >= 0.5 * heads[top]:
                name = pair
                break
    elif pairs:
        name = pairs[0]
    if not name:
        mean = model["X"][members].mean(axis=0)
        j = int(mean.argmax())
        name = model["vocab"][j] if mean[j] > 0 else ""
    name = _surface(model, name) if name else "Topic"
    return name[:1].upper() + name[1:]


def _top_terms(model: dict, members: list, n: int = 6) -> str:
    mean = model["X"][members].mean(axis=0)
    order = np.argsort(-mean)[: n * 3]
    out = []
    for j in order:
        if mean[j] <= 0:
            break
        term = _surface(model, model["vocab"][j]).lower()
        if any(term in o or o in term for o in out):
            continue
        out.append(term)
        if len(out) >= n:
            break
    return ", ".join(out)


GUIDE_WORDS = re.compile(r"\b(guide|complete|ultimate|everything|what is|what are|101|overview|explained|introduction|"
                         r"beginner'?s?|handbook|a to z|all about)\b", re.I)
BROAD_GUIDE = re.compile(r"\b(complete|ultimate|definitive|everything|101|beginner'?s?|handbook|a to z|all about)\b",
                         re.I)


def _broad_guide(model: dict, members: list, a: int) -> float:
    """1.0 when a blog post is a guide to the whole topic: 'the complete guide to...', or a guide with a short
    heading whose words are in most of the other posts' headings. 'Crawl budget guide' in a group of posts on
    sitemaps, robots.txt and Core Web Vitals is a narrow guide, not the pillar."""
    p = model["pages"][members[a]]
    head = p["h1"] + " " + p["clean_title"]
    if BROAD_GUIDE.search(head):
        return 1.0
    if not GUIDE_WORDS.search(head):
        return 0.0
    if len(topic_phrase(p["h1"] or p["clean_title"]).split()) > 3:
        return 0.0
    mine = {t for t in model["docs_heads"][members[a]] if " " not in t}
    others = [m for b, m in enumerate(members) if b != a]
    if not mine or not others:
        return 0.0
    share = sum(1 for m in others if mine & set(model["docs_heads"][m])) / len(others)
    return 1.0 if share >= 0.6 else 0.0


def _pillar_scores(model: dict, members: list, S: np.ndarray, blog_mode: bool = False) -> list:
    """[(score 0-100, parts dict), ...] for every member, as the pillar of this cluster.
    blog_mode: all pages are blog posts; a guide-like heading ('The complete guide to...') counts instead of the
    page type."""
    pages, out_content = model["pages"], model["out_content"]
    keys = [pages[m]["key"] for m in members]
    n = len(members)
    others = max(n - 1, 1)
    cent = (S.sum(axis=1) - np.diag(S)) / others
    top_cent = float(cent.max()) or 1.0
    words = [pages[m]["words"] or 0 for m in members]
    top_words = max(words) or 1
    paths = []
    for m in members:
        try:
            paths.append((urlsplit(pages[m]["url"]).path or "/").rstrip("/"))
        except ValueError:
            paths.append("")
    out = []
    for a, m in enumerate(members):
        p = pages[m]
        inlinks = sum(1 for b, mb in enumerate(members) if b != a and keys[a] in out_content[mb]) / others
        outlinks = sum(1 for b in range(n) if b != a and keys[b] in out_content[m]) / others
        children = sum(1 for b in range(n) if b != a and paths[a] and paths[b].startswith(paths[a] + "/")) / others
        head_words = len(anchor_phrase(p["h1"] or p["clean_title"]).split())
        breadth = 1 - min(1.0, max(0, head_words - 2) / 8)
        guide = (_broad_guide(model, members, a) if blog_mode
                 else 1.0 if GUIDE_WORDS.search(p["h1"] + " " + p["clean_title"]) else 0.0)
        parts = {"centrality": cent[a] / top_cent, "inlinks": inlinks, "outlinks": outlinks, "children": children,
                 "type": guide if blog_mode else TYPE_PILLAR.get(p["type"], 0.5), "breadth": breadth,
                 "length": words[a] / top_words, "head_words": head_words, "guide": guide, "blog": blog_mode}
        score = (22 * parts["centrality"] + 20 * parts["inlinks"] + 18 * parts["outlinks"] + 12 * parts["children"]
                 + 18 * parts["type"] + 5 * parts["breadth"] + 5 * parts["length"])
        out.append((int(round(score)), parts))
    return out


def _qualifies(parts: dict) -> bool:
    """A page only counts as the pillar when it is a hub: the URL folder of at least half the cluster, a page
    that links to at least half of it, or a service, landing or category page with a broad heading (four
    words or fewer) or some links to and from the cluster. Among blog posts: a guide ('complete guide',
    'what is'), or a post linked with a third of the cluster."""
    if parts.get("blog"):
        return parts["guide"] >= 1.0 or parts["outlinks"] >= 0.3 or parts["inlinks"] >= 0.3
    if parts["children"] >= 0.5 or parts["outlinks"] >= 0.5:
        return True
    return parts["type"] >= 1.0 and (parts["head_words"] <= 4 or parts["inlinks"] >= 0.3 or parts["outlinks"] >= 0.3
                                     or parts["children"] >= 0.3)


def _mention(source_text: str, phrases: list, skip: set):
    pats = [(ph, content.phrase_pattern(ph)) for ph in phrases if ph and len(ph) >= 3]
    pats = [(ph, pt) for ph, pt in pats if pt is not None]
    found = content.find_mentions(source_text, pats, limit=1, skip=skip) if pats else []
    return found[0] if found else None


def _target_phrases(model: dict, i: int, extra: list = (), avoid: set = frozenset()) -> list:
    """Phrases that describe page i, best first: its heading, its title, then its own phrases from the title
    and H1. avoid: topic words of the page the link goes on (a pillar's own topic words would not tell the
    reader which of its pages the link leads to)."""
    p = model["pages"][i]
    out = [anchor_phrase(p["h1"]), anchor_phrase(p["clean_title"])]
    out += [topic_phrase(p["h1"]), topic_phrase(p["clean_title"])]
    out += list(extra)
    row = model["X"][i]
    order = [j for j in np.argsort(-row)[:20] if row[j] > 0]
    heads = model["docs_heads"][i]
    pairs = [model["vocab"][j] for j in order if " " in model["vocab"][j]]
    rare = max(2, len(model["pages"]) * 0.05)
    singles = [model["vocab"][j] for j in order if " " not in model["vocab"][j] and len(model["vocab"][j]) >= 4
               and (re.search(r"[.\d]", model["vocab"][j]) or model["df"].get(model["vocab"][j], 99) <= rare)]
    for term in pairs + singles[:2]:
        if term in heads and term not in avoid:
            out.append(_surface(model, term))
    seen, clean = set(), []
    for ph in out:
        ph = core.clean(ph)
        if ph and " " not in ph and not re.search(r"[.\d]", ph) and \
                model["df"].get(stem(ph.lower()), len(model["pages"])) > rare:
            continue  # one common word ('data') is not a useful anchor text
        if ph and len(ph.split()) <= 7 and ph.lower() not in seen:
            seen.add(ph.lower())
            clean.append(ph)
    return clean


def _link_suggestion(model: dict, src: int, dst: int, extra: list = ()) -> tuple:
    """(anchor text to use, sentence to link from, note) for a link from page src to page dst."""
    pages = model["pages"]
    phrases = _target_phrases(model, dst, extra, model["docs_heads"][src])
    skip = {h.lower() for h in (pages[src]["h1"],) if h}
    hit = _mention(zlib.decompress(pages[src]["body"]).decode("utf-8", "replace"), phrases, skip)
    if hit:
        return hit[1], hit[2], ""
    return (phrases[0] if phrases else pages[dst]["clean_title"]), "", \
        "No sentence on the page mentions this topic yet: add one, with this anchor text, where it fits naturally."


def analyse(model: dict, clusters: list, strictness: str = DEFAULT_STRICTNESS, blog_mode: bool = False,
            names: dict = None) -> dict:
    """The full result for the screen and the downloads. blog_mode: the pages are blog posts only. names: cluster
    id -> name to use instead of the one found from the pages."""
    pages = model["pages"]
    X = model["X"]
    threshold = STRICTNESS.get(strictness, STRICTNESS[DEFAULT_STRICTNESS])
    out_content, content_in, all_in = model["out_content"], model["content_in"], model["all_in"]
    hubs = model["content_from_hubs"]
    has_depth = any(p.get("depth") is not None for p in pages)
    in_cluster = {}
    cluster_rows, page_rows, missing_rows, no_pillar_rows, info_list = [], [], [], [], []

    for c in clusters:
        members = c["members"]
        S = similarity(model, members)
        scores = _pillar_scores(model, members, S, blog_mode)
        fixed = c.get("pillar")
        if fixed is not None and fixed != -1 and fixed in members:
            pa = members.index(fixed)
            pillar, how = fixed, "Chosen by you"
        elif fixed == -1:
            pa, pillar, how = None, None, "Set to none by you"
        else:
            order = sorted(range(len(members)), key=lambda a: (-scores[a][0], pages[members[a]]["url"].count("/"),
                                                               len(pages[members[a]]["url"])))
            pa = order[0]
            pillar, how = members[pa], "Found"
            if scores[pa][0] < PILLAR_MIN_SCORE or not _qualifies(scores[pa][1]):
                pillar, how = None, "Missing"
        name = (names or {}).get(c["id"]) or _cluster_name(model, members, pillar, blog_mode)
        centroid = X[members].mean(axis=0)
        cn = float(np.linalg.norm(centroid)) or 1.0
        fits = (X[members] @ centroid) / cn
        p_key = pages[pillar]["key"] if pillar is not None else None
        n_links_ok, n_pairs, missing_here = 0, 0, 0
        linked_from_member = 0
        for a, m in enumerate(members):
            in_cluster[m] = c["id"]
            pg = pages[m]
            from_members = sum(1 for mb in members if mb != m and pg["key"] in out_content[mb])
            if from_members:
                linked_from_member += 1
            role = "Pillar" if m == pillar else "Cluster page"
            to_p = from_p = ""
            if pillar is not None and m != pillar:
                n_pairs += 2
                to_ok = p_key in out_content[m]
                from_ok = pg["key"] in out_content[pillar]
                n_links_ok += int(to_ok) + int(from_ok)
                to_p = "Yes" if to_ok else ("Menu or footer only" if p_key in pg["links_all_out"] else "No")
                from_p = "Yes" if from_ok else ("Menu or footer only" if pg["key"] in pages[pillar]["links_all_out"] else "No")
                if not to_ok:
                    anchor, sentence, note = _link_suggestion(model, m, pillar, [name])
                    missing_rows.append({"Cluster": name, "Link Needed": "Cluster page → pillar",
                                         "Add Link On": pg["url"], "Link To": pages[pillar]["url"],
                                         "Anchor Text To Use": anchor, "Sentence To Link From": sentence,
                                         "Note": ("It links to the pillar only from a menu or footer. " if to_p.startswith("Menu") else "") + note,
                                         "Page Title": pg["clean_title"], "_c": c["id"], "_rank": 0})
                    missing_here += 1
                if not from_ok:
                    anchor, sentence, note = _link_suggestion(model, pillar, m)
                    missing_rows.append({"Cluster": name, "Link Needed": "Pillar → cluster page",
                                         "Add Link On": pages[pillar]["url"], "Link To": pg["url"],
                                         "Anchor Text To Use": anchor, "Sentence To Link From": sentence,
                                         "Note": note, "Page Title": pages[pillar]["clean_title"], "_c": c["id"], "_rank": 1})
                    missing_here += 1
            row = {"Cluster": name, "Role": role, "URL": pg["url"], "Title": pg["title"], "H1": pg["h1"],
                   "Page Type": pg["type"], "Words": pg["words"], "Topic Fit (%)": int(round(100 * float(fits[a]))),
                   "Pillar Score": scores[a][0], "Links To Pillar": to_p, "Links From Pillar": from_p,
                   "Content Links In": len(content_in.get(pg["key"], ())),
                   "Links From Same Cluster": from_members, "All Links In": len(all_in.get(pg["key"], ())),
                   "_c": c["id"], "_i": m}
            if has_depth:
                row["Crawl Depth"] = pg.get("depth")
            page_rows.append(row)

        n = len(members)
        median_words = int(np.median([pages[m]["words"] or 0 for m in members]))
        cohesion = float(np.mean(fits))
        link_share = (n_links_ok / n_pairs) if n_pairs else 0.0
        inter_share = linked_from_member / n
        parts = {
            "Pillar page": 15 if pillar is not None else 0,
            "Internal linking": round(20 * link_share + 10 * inter_share, 1),
            "Coverage": round(25 * min(1.0, math.log(n) / math.log(FULL_CLUSTER_PAGES)), 1),
            "Content depth": round(15 * min(1.0, median_words / TARGET_WORDS), 1),
            "Topic focus": round(15 * min(1.0, cohesion / 0.55), 1),
        }
        authority = int(round(sum(parts.values())))
        grade = "Strong" if authority >= 70 else ("Developing" if authority >= 45 else "Weak")
        todo = []
        if pillar is None:
            todo.append(f"Create a pillar page on {name} and link it to all {n} pages")
        if missing_here:
            todo.append(f"Add {missing_here} internal link{'s' if missing_here != 1 else ''} between the pillar and its pages")
        if n < 5:
            todo.append("Write more articles on its subtopics")
        if median_words < 500:
            todo.append("Expand the thin pages")
        if not todo:
            todo.append("Keep it up to date and add new subtopics as they come up")
        cluster_rows.append({
            "Cluster": name, "Pages": n, "Pillar Page": pages[pillar]["url"] if pillar is not None else "",
            "Pillar Title": pages[pillar]["clean_title"] if pillar is not None else "",
            "Pillar": how, "Authority Score": authority, "Grade": grade, "Missing Links": missing_here,
            "Median Words": median_words, "Topic Fit (%)": int(round(100 * cohesion)),
            "Top Terms": _top_terms(model, members), "What To Do": "; ".join(todo) + ".",
            **{f"Score: {k}": v for k, v in parts.items()}, "_c": c["id"]})
        best = None
        if pillar is None:
            pa_best = max(range(n), key=lambda a: scores[a][0])
            best = members[pa_best]
            cand = pages[best]
            no_pillar_rows.append({
                "Cluster": name, "Pages": n, "Suggested Pillar Topic": name,
                "Closest Existing Page": cand["url"] if scores[pa_best][0] >= 30 else "",
                "Its Pillar Score": scores[pa_best][0] if scores[pa_best][0] >= 30 else None,
                "What To Do": (f"Create a broad page on {name} (a service, category or guide page) that introduces the "
                               f"topic and links to all {n} pages below; link each of them back to it."
                               + (f" Or turn {cand['clean_title'] or cand['url']} into the pillar: expand it and link "
                                  f"it to every page in the cluster." if scores[pa_best][0] >= 30 else "")),
                "Cluster Pages": " | ".join(pages[m]["url"] for m in members), "_c": c["id"]})
        info_list.append({"id": c["id"], "name": name, "members": members, "pillar": pillar, "pillar_how": how,
                          "authority": authority, "grade": grade, "parts": parts, "todo": todo,
                          "missing": missing_here, "best_candidate": best, "pages": n})

    # orphan and weakly linked pages, and pages that fit no cluster
    orphan_rows, unclustered_rows = [], []
    means = [(c["id"], X[c["members"]].mean(axis=0)) for c in clusters]
    names = {i["id"]: i["name"] for i in info_list}
    for i, pg in enumerate(pages):
        c_in = content_in.get(pg["key"], set())
        a_in = all_in.get(pg["key"], set())
        cluster_name = names.get(in_cluster.get(i), "Unclustered")
        problem, todo = "", ""
        if not a_in:
            problem = "No internal links point here (orphan among the pages checked)"
            todo = "Link to it from related pages" + (" and its pillar" if i in in_cluster else "") + ", or remove it if it is not needed."
        elif not c_in:
            problem = "Linked only from menus, header or footer"
            todo = "Add links to it inside the text of related pages."
        elif not (c_in - hubs.get(pg["key"], set())):
            problem = "Linked only from the homepage or listing pages, not from related content"
            todo = "Link to it from the text of related pages in the same topic."
        if problem:
            orphan_rows.append({"URL": pg["url"], "Title": pg["clean_title"], "Cluster": cluster_name, "Problem": problem,
                                "Content Links In": len(c_in), "All Links In": len(a_in), "What To Do": todo,
                                "Page Type": pg["type"]})
        if i not in in_cluster:
            closest, sim = "", 0.0
            if pg.get("too_short"):
                tip = "Too little text to read its topic. Add content, or leave it out of the topic plan."
            else:
                for cid, mean in means:
                    s = float(X[i] @ mean)
                    if s > sim:
                        closest, sim = names.get(cid, ""), s
                if closest and sim >= threshold * 0.7:
                    tip = f"Close to {closest}: link it to that cluster's pillar, or loosen the strictness to include it."
                else:
                    tip = "A topic of its own: grow it into a cluster with related articles, or keep it as a single page."
            unclustered_rows.append({"URL": pg["url"], "Title": pg["clean_title"], "Page Type": pg["type"],
                                     "Words": pg["words"], "Closest Cluster": closest,
                                     "Similarity (%)": int(round(100 * sim)) if closest else None, "Suggestion": tip})

    clusters_df = pd.DataFrame(cluster_rows, columns=[
        "Cluster", "Pages", "Pillar Page", "Pillar Title", "Pillar", "Authority Score", "Grade", "Missing Links",
        "Median Words", "Topic Fit (%)", "Top Terms", "What To Do", "Score: Pillar page", "Score: Internal linking",
        "Score: Coverage", "Score: Content depth", "Score: Topic focus", "_c"])
    page_cols = ["Cluster", "Role", "URL", "Title", "H1", "Page Type", "Words", "Topic Fit (%)", "Pillar Score",
                 "Links To Pillar", "Links From Pillar", "Content Links In", "Links From Same Cluster", "All Links In"]
    if has_depth:
        page_cols.append("Crawl Depth")
    pages_df = pd.DataFrame(page_rows, columns=page_cols + ["_c", "_i"])
    if len(pages_df):
        pages_df["_role"] = (pages_df["Role"] != "Pillar").astype(int)
        order = {cid: n for n, cid in enumerate(clusters_df["_c"])}
        pages_df["_order"] = pages_df["_c"].map(order)
        pages_df = pages_df.sort_values(["_order", "_role", "Topic Fit (%)"], ascending=[True, True, False]) \
            .drop(columns=["_role", "_order"]).reset_index(drop=True)
    missing_df = pd.DataFrame(missing_rows, columns=["Cluster", "Link Needed", "Add Link On", "Link To",
                                                     "Anchor Text To Use", "Sentence To Link From", "Note", "Page Title",
                                                     "_c", "_rank"])
    if len(missing_df):
        missing_df["_found"] = (missing_df["Sentence To Link From"] == "").astype(int)
        order = {cid: n for n, cid in enumerate(clusters_df["_c"])}
        missing_df["_order"] = missing_df["_c"].map(order)
        missing_df = missing_df.sort_values(["_order", "_rank", "_found"]).drop(columns=["_found", "_order"]) \
            .reset_index(drop=True)
    no_pillar_df = pd.DataFrame(no_pillar_rows, columns=["Cluster", "Pages", "Suggested Pillar Topic",
                                                         "Closest Existing Page", "Its Pillar Score", "What To Do",
                                                         "Cluster Pages", "_c"])
    orphan_df = pd.DataFrame(orphan_rows, columns=["URL", "Title", "Cluster", "Problem", "Content Links In",
                                                   "All Links In", "What To Do", "Page Type"])
    if len(orphan_df):
        orphan_df["_rank"] = orphan_df["Problem"].map(lambda t: 0 if t.startswith("No internal") else (1 if "menus" in t else 2))
        orphan_df = orphan_df.sort_values(["_rank", "URL"]).drop(columns="_rank").reset_index(drop=True)
    unclustered_df = pd.DataFrame(unclustered_rows, columns=["URL", "Title", "Page Type", "Words", "Closest Cluster",
                                                             "Similarity (%)", "Suggestion"])
    left_df = pd.DataFrame(model["left_out"], columns=["URL", "Reason", "Page Type", "Status"])
    found = sum(1 for i in info_list if i["pillar"] is not None)
    numbers = {"Pages analysed": len(pages), "Clusters": len(info_list), "Pillars found": found,
               "Pillars missing": len(info_list) - found, "Links to add": len(missing_df),
               "Orphan or weakly linked": len(orphan_df), "Unclustered pages": len(unclustered_df)}
    return {"numbers": numbers, "clusters": clusters_df, "pages": pages_df, "missing": missing_df,
            "no_pillar": no_pillar_df, "orphans": orphan_df, "unclustered": unclustered_df, "left_out": left_df,
            "info": info_list, "strictness": strictness,
            "labels": {p["url"]: core.clean(p["clean_title"] or p["h1"]) for p in pages}}


def run(rows: list, strictness: str = DEFAULT_STRICTNESS, include_archives: bool = False, changes: list = None):
    """prepare + find_clusters + analyse in one call (used by the tests)."""
    model = prepare(rows, include_archives)
    clusters = find_clusters(model, strictness)
    return model, clusters, analyse(model, apply_changes(clusters, changes), strictness)


# --------------------------------------------------------------------------
# 5. Downloads
# --------------------------------------------------------------------------
def _public(df: pd.DataFrame) -> pd.DataFrame:
    return df[[c for c in df.columns if not c.startswith("_")]]


def clusters_excel(result: dict, info: dict) -> bytes:
    sheets = [("Clusters", result["clusters"]), ("Pages by cluster", result["pages"]),
              ("Links to add", result["missing"]), ("Pillars missing", result["no_pillar"]),
              ("Orphan and weak links", result["orphans"]), ("Unclustered pages", result["unclustered"]),
              ("Left out", result["left_out"])]
    return checks.simple_excel("Content clusters", info, result["numbers"], [(n, _public(t)) for n, t in sheets])


def _page_link(p, url: str, label: str):
    report._link(p, url, label or report.url_label(url))


def clusters_brief(result: dict, info: dict, brand: dict = None, max_clusters: int = 40) -> bytes:
    """A Word report (opens in Google Docs): every cluster with its pillar, pages, score and the links to add."""
    from docx import Document
    from docx.shared import Pt
    doc = Document()
    doc.styles["Normal"].font.name = "Arial"
    doc.styles["Normal"].font.size = Pt(10.5)
    report.apply_brand(doc, brand)
    site = info.get("Site", "")
    doc.add_heading("Content cluster report" + (f": {site}" if site else ""), level=0)
    doc.add_paragraph().add_run(report.brand_line(brand) + f"Prepared on {date.today().strftime('%d %B %Y')}. "
                                f"{info.get('Pages from', '')}.").italic = True

    nums = result["numbers"]
    pages_df, missing = result["pages"], result["missing"]
    labels = result.get("labels", {})

    def label(url):
        return labels.get(url) or report.url_label(url)

    doc.add_heading("Summary", level=1)
    lines = [f"{nums['Pages analysed']:,} content pages were grouped into {nums['Clusters']:,} topic clusters.",
             f"{nums['Pillars found']:,} cluster{'s have' if nums['Pillars found'] != 1 else ' has'} a pillar page; "
             f"{nums['Pillars missing']:,} need{'s' if nums['Pillars missing'] == 1 else ''} one.",
             f"{nums['Links to add']:,} internal link{'s' if nums['Links to add'] != 1 else ''} between pillars and "
             "their cluster pages " + ("are" if nums['Links to add'] != 1 else "is") + " missing.",
             f"{nums['Orphan or weakly linked']:,} page{'s have' if nums['Orphan or weakly linked'] != 1 else ' has'} no "
             "links, or no links from related content.",
             f"{nums['Unclustered pages']:,} page{'s fit' if nums['Unclustered pages'] != 1 else ' fits'} no cluster."]
    for line in lines:
        doc.add_paragraph(line, style="List Bullet")
    doc.add_paragraph("The authority score (0 to 100) adds up: pillar page (15), internal linking between the pillar "
                      "and its pages (30), coverage, meaning how many pages the topic has (25), content depth (15) and "
                      "topic focus (15). 70 or more is Strong, 45 to 69 Developing, below 45 Weak.")

    clusters = result["clusters"]
    if len(clusters):
        doc.add_heading("Clusters at a glance", level=1)
        report._table(doc, ["Cluster", "Pages", "Pillar", "Authority", "Grade", "Links to add"],
                      [[r["Cluster"], r["Pages"], r["Pillar Title"] or "None (pillar missing)", r["Authority Score"],
                        r["Grade"], r["Missing Links"]] for _, r in clusters.iterrows()])

    for c in result["info"][:max_clusters]:
        row = clusters[clusters["_c"] == c["id"]].iloc[0]
        doc.add_heading(f"{c['name']}: {c['grade']} ({c['authority']}/100)", level=1)
        p = doc.add_paragraph()
        p.add_run("Pillar page: ").bold = True
        if c["pillar"] is not None:
            _page_link(p, row["Pillar Page"], row["Pillar Title"])
        else:
            p.add_run("none yet. ")
            p.add_run(f"Create a pillar page on {c['name']}.")
        p = doc.add_paragraph()
        p.add_run("Top terms: ").bold = True
        p.add_run(row["Top Terms"])
        doc.add_paragraph().add_run("Cluster pages").bold = True
        members = pages_df[(pages_df["_c"] == c["id"]) & (pages_df["Role"] != "Pillar")]
        for _, m in members.iterrows():
            q = doc.add_paragraph(style="List Bullet")
            _page_link(q, m["URL"], core.clean(m["H1"] or m["Title"]))
            q.add_run(f"  ({m['Words']:,} words)")
        links = missing[missing["_c"] == c["id"]]
        if len(links):
            doc.add_paragraph().add_run(f"Links to add ({len(links)})").bold = True
            for _, ln in links.head(30).iterrows():
                q = doc.add_paragraph(style="List Bullet")
                q.add_run("On ")
                _page_link(q, ln["Add Link On"], label(ln["Add Link On"]))
                q.add_run(", link to ")
                _page_link(q, ln["Link To"], label(ln["Link To"]))
                q.add_run(" with the words ")
                q.add_run(f"“{ln['Anchor Text To Use']}”").bold = True
                if ln["Sentence To Link From"]:
                    q.add_run(f" in: {ln['Sentence To Link From']}")
                else:
                    q.add_run(". No sentence mentions it yet; add one where it fits.")
            if len(links) > 30:
                doc.add_paragraph(f"{len(links) - 30} more in the Excel download.")
        doc.add_paragraph().add_run("What to do").bold = True
        for t in c["todo"]:
            doc.add_paragraph(t + ".", style="List Bullet")

    if len(result["no_pillar"]):
        doc.add_heading("Pillar pages to create", level=1)
        for _, r in result["no_pillar"].iterrows():
            q = doc.add_paragraph(style="List Bullet")
            q.add_run(f"{r['Cluster']} ({r['Pages']} pages): ").bold = True
            q.add_run(r["What To Do"])

    if len(result["orphans"]):
        doc.add_heading("Orphan and weakly linked pages", level=1)
        for _, r in result["orphans"].head(60).iterrows():
            q = doc.add_paragraph(style="List Bullet")
            _page_link(q, r["URL"], r["Title"])
            q.add_run(f": {r['Problem']}. {r['What To Do']}")

    if len(result["unclustered"]):
        doc.add_heading("Pages that fit no cluster", level=1)
        for _, r in result["unclustered"].head(60).iterrows():
            q = doc.add_paragraph(style="List Bullet")
            _page_link(q, r["URL"], r["Title"])
            q.add_run(f": {r['Suggestion']}")

    doc.add_heading("How the clusters were found", level=1)
    doc.add_paragraph("Each page's topic was read from its title, H1, URL, H2 headings and main text (menus, footers and "
                      "text repeated on many pages are left out). Pages with similar topic words were grouped; a link "
                      "between two pages, or one page sitting in the other's URL folder, counts a little too. The pillar "
                      "is the broad hub page of each group: a service, landing or category page, the URL folder of the "
                      "others, or a page that links to most of them. Check the groups against your own knowledge of the "
                      "site: the tool reads words, not meaning, so synonyms can end up in separate clusters.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
