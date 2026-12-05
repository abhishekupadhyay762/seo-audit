"""
SEO Audit Toolkit - reading a whole site and sorting its pages (no screen code in this file)
Shared by Content gap (seo_gap.py) and Content clusters (seo_cluster.py).

  1. site_hook()      keeps what is needed from each page read: headings, main text, links in the content,
                      breadcrumb and the navigation menu (menus are stored once per site, not per page)
  2. parse_menu()     a navigation menu as (page, menu section, parent in the menu, depth): 'Data Services' >
                      'Data Collection' > 'Data Appending' > 'Email Appending'
  3. collect()        a site's URLs from its sitemap (a crawl when there is none, or a list), and the pages read:
                      services, industry and location pages first, then blog posts, each within its own limit
  4. classify()       the type of every URL: Service, Industry, Location, Category, Blog post (compared), Case study,
                      Resource, PR / News, Event, Catalog, Product, Company / People, Careers, Draft / duplicate,
                      Other page (counted only), or left out (homepage, utility, listing, not loading). From the
                      menu section, breadcrumb, URL folder, sitemap file name, schema (ignored when the site puts it on
                      every page), published date, URL words and links from service pages, and learned per folder
  5. service_tree()   services as L1 > L2 > L3 > L4, from the breadcrumb, the menu, URL folders, links and URL words
  6. topic words      head (title, H1, URL, H2) and text word vectors for matching pages and blogs to services
"""

import hashlib
import json
import math
import re
import zlib
from collections import Counter, defaultdict
from urllib.parse import urljoin, urlsplit

import numpy as np
from bs4 import BeautifulSoup

import seo_cluster as cl
import seo_core as core
import seo_crawl as crawl

# --------------------------------------------------------------------------
# Settings you can safely change
# --------------------------------------------------------------------------
SERVICE_LIMIT = 1000        # service, industry, location and other pages read per site (most)
BLOG_LIMIT = 1000           # blog posts read per site (most)
SITEWIDE_SCHEMA = 0.5       # a schema type on more than this share of a site's pages says nothing about a page

COMPARED = ["Service", "Industry", "Location", "Category", "Blog post"]
COUNT_ONLY = ["Case study", "Resource", "PR / News", "Event", "Catalog", "Product", "Company / People", "Careers",
              "Draft / duplicate", "Other page"]
LEFT_OUT = ["Homepage", "Utility", "Listing page", "Not compared"]
ALL_TYPES = COMPARED + COUNT_ONLY + LEFT_OUT

# URL folders. Count-only types win straight away; the others add evidence.
FOLDERS = {
    "Blog post": {"blog", "blogs", "articles", "article", "posts", "post", "stories", "journal", "magazine", "tips",
                  "academy", "learn", "guides", "guide", "knowledge-base", "knowledgebase", "blog-posts", "bpo-blog"},
    "Service": {"services", "service", "solutions", "solution", "what-we-do", "offerings", "our-offerings",
                "capabilities", "expertise", "our-services", "practice-areas", "treatments", "specialities",
                "specialties"},
    "Industry": {"industries", "industry", "sectors", "sector", "who-we-serve", "verticals", "markets"},
    "Location": {"locations", "location", "cities", "city", "areas", "areas-we-serve", "service-areas", "service-area",
                 "near-me", "branches", "offices"},
    "Case study": {"case-studies", "case-study", "casestudies", "portfolio", "our-work", "work", "projects",
                   "success-stories", "client-success", "customer-stories", "customers", "results", "showcase"},
    "Resource": {"whitepaper", "whitepapers", "white-papers", "white-paper", "report", "reports", "ebook", "ebooks",
                 "e-books", "e-book", "webinar", "webinars", "infographic", "infographics", "workshop", "workshops",
                 "podcast", "podcasts", "research", "videos", "video", "glossary", "ufaqs", "datasheet", "datasheets",
                 "brochure", "brochures", "toolkit", "templates", "template", "downloads", "download",
                 "case-study-download", "checklists", "ai-glossary"},
    "PR / News": {"press-release", "press-releases", "press", "news", "news-and-media", "newsroom", "media",
                  "in-the-news", "announcements", "media-coverage", "press-room", "pressroom"},
    "Event": {"events", "event", "webinars-events", "conferences", "conference"},
    "Catalog": {"data-catalog", "catalog", "catalogue", "datasets", "dataset", "marketplace", "directory"},
    "Company / People": {"team", "our-team", "leadership", "people", "investors", "investor-relations", "investor",
                         "esg", "csr", "corporate-responsibility", "our-culture", "culture", "partners", "partner",
                         "awards", "company", "who-we-are", "how-we-work", "life-at", "environment-social-and-governance",
                         "annual-general-meeting", "author", "authors", "our-story", "mission", "board",
                         "about", "about-us", "management-team"},
    "Careers": {"careers", "career", "jobs", "job", "hiring", "join-us", "openings", "vacancies"},
    "Product": {"product", "products", "item", "items", "p"},
    "Category": {"collections", "collection", "product-category", "product-categories", "shop", "store", "c",
                 "department"},
}
FOLDER_OF = {f: t for t, fs in FOLDERS.items() for f in fs}
STRONG_FOLDER = {"Case study", "Resource", "PR / News", "Event", "Catalog", "Company / People", "Careers",
                 "Product", "Category"}
HUBS = {"insights", "insight", "resources", "resource", "resource-center", "resources-hub", "library", "hub",
        "knowledge", "knowledge-center", "content-hub", "learning-center", "perspectives"}
SITEMAP_HINTS = [  # (pattern in the sitemap file name, type); the first match wins
    (re.compile(r"post_tag|tag|author|format"), "Listing page"),
    (re.compile(r"product_cat|product-cat|productcat|collection"), "Category"),
    (re.compile(r"(^|[-_/])category"), "Listing page"),
    (re.compile(r"press|news"), "PR / News"),
    (re.compile(r"event"), "Event"),
    (re.compile(r"case|portfolio|project|success"), "Case study"),
    (re.compile(r"whitepaper|webinar|ebook|report|resource|podcast|video|glossary|infographic"), "Resource"),
    (re.compile(r"career|job"), "Careers"),
    (re.compile(r"team|people|leader"), "Company / People"),
    (re.compile(r"product"), "Product"),
    (re.compile(r"post|blog|article|insight"), "Blog post"),
    (re.compile(r"service|solution|offering"), "Service"),
    (re.compile(r"industr|sector|vertical"), "Industry"),
    (re.compile(r"location|cit(y|ies)|area"), "Location"),
]
MENU_SECTIONS = [  # (pattern in a menu section's name, type); names of four words or fewer only
    (re.compile(r"industr|who we serve|sectors?\b|verticals?\b|markets we"), "Industry"),
    (re.compile(r"locations?\b|cities|areas we serve|offices\b"), "Location"),
    (re.compile(r"^(our )?(blogs?|insights?|resources?|perspectives?|learn|knowledge|content|news|media|"
                r"research|library)\b"), "Resource"),
    (re.compile(r"^(our )?(case stud|success|portfolio|work\b|clients?\b|customers?\b)"), "Case study"),
    (re.compile(r"^(about|company|why |who we are|careers|team|investors?|partners?|leadership)"), "Company / People"),
    (re.compile(r"service|solution|what we do|offering|capabilit|expertise|products?\b|platforms?\b|"
                r"technolog|practice areas|treatments|specialit"), "Service"),
]
INDUSTRY_WORDS = {
    "dentist", "dental", "doctor", "physician", "clinic", "hospital", "healthcare", "medical", "lawyer", "law",
    "attorney", "legal", "real-estate", "realtor", "property", "restaurant", "hotel", "hospitality", "travel",
    "saas", "startup", "manufacturing", "manufacturer", "automotive", "car-dealer", "dealership", "finance",
    "bank", "banking", "insurance", "education", "school", "university", "coaching", "fitness", "gym", "salon", "spa",
    "beauty", "fashion", "jewellery", "jewelry", "plumber", "electrician", "contractor", "roofing", "construction",
    "hvac", "pharma", "pharmaceutical", "nonprofit", "non-profit", "ngo", "b2b", "interior", "architect", "wedding",
    "photographer", "accountant", "chiropractor", "veterinary", "vet", "therapist", "cosmetic", "dermatologist",
    "retail", "ecommerce", "logistics", "government", "utilities", "energy", "telecom", "media", "publishing",
}
CITY_WORDS = set("""
delhi new-delhi noida gurgaon gurugram faridabad ghaziabad mumbai navi-mumbai thane pune bangalore bengaluru
hyderabad chennai kolkata ahmedabad surat vadodara jaipur lucknow kanpur chandigarh mohali panchkula ludhiana
amritsar jalandhar indore bhopal nagpur nashik aurangabad goa kochi cochin trivandrum thiruvananthapuram
coimbatore madurai mysore mysuru mangalore visakhapatnam vizag vijayawada bhubaneswar patna ranchi guwahati
dehradun shimla agra varanasi allahabad prayagraj meerut raipur jodhpur udaipur kota rajkot jammu srinagar
dubai abu-dhabi sharjah doha riyadh jeddah muscat kuwait singapore london manchester birmingham leeds glasgow
edinburgh dublin new-york los-angeles chicago houston dallas austin miami atlanta seattle boston denver phoenix
san-francisco san-diego toronto vancouver calgary montreal ottawa sydney melbourne brisbane perth adelaide
auckland
""".split())
NOT_PLACES = {"house", "healthcare", "finance", "retail", "insurance", "outsourcing", "crm", "bpo", "manufacturing",
              "utilities", "logistics", "banking", "education", "ecommerce", "business", "practice", "action", "india",
              "usa", "uk", "us", "canada", "australia", "europe", "asia", "africa", "america", "time", "depth", "detail"}
UTILITY_SLUG = re.compile(r"terms-of-(service|use)|terms-and-conditions|privacy|cookie|legal-polic|(^|-)polic(y|ies)$|"
                          r"disclaimer|gdpr|sitemap$|thank-?you|unsubscribe|login|signup|sign-up")
# words that end the name of an offering: 'Claims Management Software', 'Policy Administration System'
OFFER_WORDS = re.compile(r"(^|-)(services?|agency|company|management|marketing|optimi[sz]ation|consulting|consultants?|"
                         r"development|design|audit|seo|ppc|advertising|solutions?|software|system|systems|platform|"
                         r"portal|automation|crm|erp|outsourcing|processing|integration|integrations|support|"
                         r"migration|modernization|implementation|engineering|annotation|labeling|conversion|"
                         r"collection|extraction|entry|mining|analytics|testing|maintenance)$")
DRAFT = re.compile(r"(-copy(-\d+)?|-old|-oldlandingpage|-old-landing-page|-test|-draft|-backup|-staging|-dev|-new|"
                   r"oldlandingpage)$")
_SKIP_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".zip", ".mp4", ".mp3", ".doc", ".docx",
             ".xls", ".xlsx", ".ppt", ".pptx", ".xml", ".txt", ".css", ".js")


# --------------------------------------------------------------------------
# 1. What is kept from each page read
# --------------------------------------------------------------------------
def _li_label(li):
    """(text, link) of a menu item: its own label, not the labels of the items under it."""
    for el in li.find_all(["a", "span", "button", "p", "strong", "b", "h2", "h3", "h4", "h5", "h6", "div"]):
        if el.find_parent("li") is not li:
            continue
        if el.name == "div" and el.find(["ul", "ol", "li"]):
            continue
        text = core.clean(el.get_text(" "))
        if not text or len(text) > 80:
            continue
        link = el if el.name == "a" else el.find("a")
        if link is not None and link.find_parent("li") is not li:
            link = None
        return text, link
    return "", None


def _internal(href: str, base: str, host: str):
    href = (href or "").strip()
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
        return ""
    try:
        url = urljoin(base, href)
    except ValueError:
        return ""
    if core.host_key(url) != host:
        return ""
    return cl.page_key(url)


def parse_menu(soup, base: str, cache: dict = None) -> list:
    """Every link in the page's navigation menus: (page key, link text, menu section, parent key, depth).
    cache: menus already read on this site, by the links they hold (most pages share one menu, and reading
    a menu is the slowest part of reading a page)."""
    host = core.host_key(base)
    boxes = [h for h in soup.find_all("header")]
    boxes += [n for n in soup.find_all("nav") if not n.find_parent(["header", "footer"])]
    if not boxes:
        boxes = [e for e in soup.find_all(attrs={"class": re.compile(r"(^|[-_ ])(menu|navbar|navigation|mega)", re.I)})
                 if not e.find_parent("footer")][:5]
    fp = None
    if cache is not None:
        anchors = [(a.get("href", ""), a.get_text(" ", strip=True)) for b in boxes for a in b.find_all("a", href=True)]
        relative = any(h and not h.startswith(("/", "http", "#", "mailto:", "tel:", "javascript:")) for h, _ in anchors)
        fp = hashlib.md5(repr((host, base.rsplit("/", 1)[0] if relative else "", anchors)).encode()).hexdigest()
        if fp in cache:
            return cache[fp]
    out = _parse_menu(boxes, base, host)
    if fp is not None:
        cache[fp] = out
    return out


def _parse_menu(boxes: list, base: str, host: str) -> list:
    out, seen = [], set()
    for box in boxes:
        label = " ".join(str(box.get(k, "")) for k in ("aria-label", "class", "id")).lower()
        if "breadcrumb" in label:
            continue
        for a in box.find_all("a", href=True):
            key = _internal(a["href"], base, host)
            if not key or key in seen or key.endswith(host + "/"):
                continue
            lis = []
            for li in a.find_parents("li"):
                if box not in li.parents:
                    break
                lis.append(li)
            own = lis[0] if lis and _li_label(lis[0])[1] is a else None
            outer = lis[1:] if own is not None else lis
            labels = [_li_label(li)[0] for li in reversed(outer)]
            parent, depth = "", len(outer)
            for li in outer:  # nearest item above with its own link
                link = _li_label(li)[1]
                pk = _internal(link["href"], base, host) if link is not None and link.get("href") else ""
                if pk and pk != key and not pk.endswith(host + "/"):
                    parent = pk
                    break
            heading = a.find_parent(["h2", "h3", "h4", "h5", "h6", "strong", "b"]) is not None
            if not parent and not heading:  # a mega-menu column: the first link of the column is its heading
                col = a.find_parent(["div", "section"])
                hops = 0
                while col is not None and col is not box and hops < 4:
                    links = col.find_all("a", href=True)
                    heads = [x for x in links if x.find_parent(["h2", "h3", "h4", "h5", "h6", "strong", "b"]) is not None]
                    if len(heads) > 1:
                        break  # the whole dropdown, not one column
                    if len(links) >= 2 and links[0] is not a and (
                            links[0].find_parent(["h2", "h3", "h4", "h5", "h6", "strong", "b"]) is not None or
                            re.search(r"title|head|heading|parent|main", " ".join(links[0].get("class", [])), re.I)):
                        pk = _internal(links[0]["href"], base, host)
                        if pk and pk != key:
                            parent, depth = pk, depth + 1
                        break
                    col, hops = col.find_parent(["div", "section"]), hops + 1
            section = labels[0] if labels else ""
            seen.add(key)
            out.append((key, core.clean(a.get_text(" "))[:80], section[:60], parent, depth))
    return out


def parse_breadcrumb(soup, base: str) -> list:
    """The breadcrumb trail as [(name, page key or '')], from schema or from the page itself."""
    host = core.host_key(base)
    for s in soup.find_all("script", type=re.compile("ld\\+json", re.I)):
        try:
            data = json.loads(s.string or s.get_text() or "")
        except (ValueError, TypeError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                t = node.get("@type")
                if t == "BreadcrumbList" or (isinstance(t, list) and "BreadcrumbList" in t):
                    items = node.get("itemListElement") or []
                    items = sorted([i for i in items if isinstance(i, dict)], key=lambda i: i.get("position") or 0)
                    trail = []
                    for i in items:
                        item = i.get("item")
                        name = i.get("name") or (item.get("name") if isinstance(item, dict) else "")
                        url = item if isinstance(item, str) else (item.get("@id") or item.get("url") or "") \
                            if isinstance(item, dict) else ""
                        trail.append((core.clean(str(name))[:80], _internal(url, base, host) if url else ""))
                    if trail:
                        return trail
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    el = soup.find(attrs={"aria-label": re.compile("breadcrumb", re.I)}) or \
        soup.find(attrs={"class": re.compile("breadcrumb", re.I)}) or soup.find(id=re.compile("breadcrumb", re.I))
    if el is None:
        return []
    trail = [(core.clean(a.get_text(" "))[:80], _internal(a["href"], base, host)) for a in el.find_all("a", href=True)]
    last = core.clean(el.get_text(" | ")).split(" | ")[-1] if el.get_text(strip=True) else ""
    if last and (not trail or trail[-1][0] != last):
        trail.append((last[:80], ""))
    return [t for t in trail if t[0]]


def site_hook(crawling: bool = False, menus: dict = None) -> dict:
    """Page-check options that keep, for every page read: H2s, main text (compressed), links (all and in the
    content), breadcrumb and a reference to its navigation menu (menus are stored once in `menus`).
    The stored part is x['cl'], the same shape the Content clusters engine reads."""
    menus = menus if menus is not None else {}
    read_menus = {}  # menus already read, by the links they hold

    def soup_hook(soup, base, x, stage):
        """Reads the page once, while seo_core has it parsed: menu and breadcrumb before the site chrome is
        removed, the links in the content after."""
        try:
            site = core.host_key(base)
            if stage == "before":
                menu = parse_menu(soup, base, read_menus)
                mkey = hashlib.md5(repr(menu).encode()).hexdigest()[:12] if menu else ""
                if mkey and mkey not in menus:
                    menus[mkey] = menu
                x["_menu"], x["_crumbs"] = mkey, parse_breadcrumb(soup, base)
            else:
                scope, _ = core.main_scope(soup)
                in_content = {}
                if scope is not None:
                    for a in scope.find_all("a", href=True):
                        k = _internal(a["href"], base, site)
                        if k:
                            in_content.setdefault(k, core.clean(a.get_text(" "))[:120])
                x["_in_content"] = in_content
        except Exception:
            pass

    def after(row: dict):
        x = row["_x"]
        try:
            if x.get("parsed") and row["Final Status Code"] == 200 and "_in_content" in x:
                base = row["Final URL"] or row["URL"]
                site = core.host_key(base)
                links_all = {cl.page_key(u) for u, _, _ in x.get("links", []) if core.host_key(u) == site}
                marked = (x.get("main_text_marked") or x.get("main_text") or "")[:120_000]
                x["cl"] = {"h2s": list(x.get("h2s") or [])[:40], "links_all": links_all,
                           "links_content": x["_in_content"],
                           "text": zlib.compress(marked.encode("utf-8", "replace"), 6), "crumbs": x.get("_crumbs", []),
                           "menu": x.get("_menu", "")}
        finally:
            for k in ("html", "headers", "main_text_marked", "main_text", "intro_text", "h2s", "images", "_menu",
                      "_crumbs", "_in_content"):
                x.pop(k, None)
            if not crawling:
                x.pop("links", None)
    return {"links": True, "text": True, "marked": True, "soup_hook": soup_hook, "after": after}


# --------------------------------------------------------------------------
# 2. Reading a site
# --------------------------------------------------------------------------
def segments(url: str) -> list:
    try:
        return [s for s in (urlsplit(url).path or "/").lower().split("/") if s]
    except ValueError:
        return []


def new_page(url: str, sitemap_file: str = "", lastmod: str = "") -> dict:
    return {"url": url, "key": cl.page_key(url), "segs": segments(url), "sitemap_file": sitemap_file,
            "lastmod": lastmod, "read": False, "title": "", "h1": "", "h2s": [], "meta": "", "schema": "",
            "published": "", "words": None, "status": None, "indexable": "", "text": b"", "js": "", "error": "",
            "final": url, "redirect": False, "crumbs": [], "menu": "", "links_content": {}, "links_all": set(),
            "row": None}


def fill(page: dict, row: dict):
    """Copies what was read from a page into its record (the row is kept for the Content clusters engine)."""
    x = row["_x"]
    c = x.get("cl") or {}
    page.update({"read": True, "status": row["Final Status Code"], "indexable": row["Indexable"],
                 "title": row["Title"] or "", "h1": row["H1"] or "", "meta": row["Meta Description"] or "",
                 "schema": row["Schema Types"] or "", "published": row["Published"] or "",
                 "words": row["Word Count"], "h2s": c.get("h2s", []), "text": c.get("text", b""),
                 "js": row.get("JS Rendered", ""), "error": row["Fetch Error"] or "",
                 "final": row["Final URL"] or page["url"], "redirect": bool(row["Redirect Hops"]),
                 "crumbs": c.get("crumbs", []), "menu": c.get("menu", ""),
                 "links_content": c.get("links_content", {}), "links_all": c.get("links_all", set()), "row": row})
    if row.get("Crawl Depth") is not None:
        page["depth"] = row.get("Crawl Depth")


def new_site(entered: str) -> dict:
    return {"entered": entered.strip(), "host": "", "origin": "", "pages": [], "notes": [], "found_notes": [],
            "error": "", "source": "", "found": 0, "read": 0, "sample": False, "menus": {}, "home_menu": ""}


def _home_menu(session, site: dict, timeout):
    """The homepage's menu (read even when no page is read, in Quick mode)."""
    try:
        res = core.fetch_raw(session, site["origin"] + "/", timeout, max_bytes=core.MAX_HTML_BYTES)
    except Exception:
        return
    if res.get("status") == 200 and res.get("body"):
        menu = parse_menu(BeautifulSoup(res["body"], "lxml"), res.get("final_url") or site["origin"] + "/")
        if menu:
            key = hashlib.md5(repr(menu).encode()).hexdigest()[:12]
            site["menus"][key] = menu
            site["home_menu"] = key


def collect(session, entered: str, settings: dict, deep: bool = True, service_limit: int = SERVICE_LIMIT,
            blog_limit: int = BLOG_LIMIT, on_progress=None, robots=None, source: str = "auto",
            url_list: list = None, include: list = None, exclude: list = None) -> dict:
    """A site's pages. source: 'auto' (sitemap, a crawl when there is none), 'crawl', or 'list' (url_list).
    Never raises: problems go in 'error' and 'notes'."""
    site = new_site(entered)
    timeout = settings["timeout"]
    robots = robots or core.RobotsCache(settings.get("robots_agent", core.ROBOTS_AGENT))
    inc = [p.lower() for p in include or [] if p]
    exc = [p.lower() for p in exclude or [] if p]

    def wanted(u):
        low = u.lower()
        return (not inc or any(p in low for p in inc)) and not any(p in low for p in exc)

    if source == "list":
        urls = [u for u in (url_list or []) if wanted(u)]
        if not urls:
            site["error"] = "There are no URLs to check."
            return site
        site["origin"] = core.origin_of(urls[0])
        site["host"] = core.host_key(urls[0])
        site["source"] = "URL list"
        for u in urls:
            site["pages"].append(new_page(u))
        site["found"] = len(site["pages"])
        _read(session, site, site["pages"], settings, robots, on_progress)
        _home_menu(session, site, timeout)
        return finish(site)

    try:
        disc = core.discover_sitemaps(session, entered, timeout)
    except Exception as e:  # never let one site stop the whole run
        site["error"] = f"Could not be read ({e.__class__.__name__})."
        return site
    if disc["error"]:
        site["error"] = disc["error"]
        return site
    site["origin"], site["host"] = disc["origin"], core.host_key(disc["origin"])
    site["found_notes"] += disc.get("notes", [])

    if source == "crawl" or disc["fallback"]:
        site["source"] = "Crawl" if source == "crawl" else "Crawl (no XML sitemap found)"
        limit = service_limit + blog_limit
        result = crawl.crawl_site(session, site["origin"] + "/", settings, robots, limit, 50, True, True,
                                  (lambda n, d, t: on_progress(n, limit)) if on_progress else None,
                                  site_hook(True, site["menus"]), inc, exc)
        for r in result["rows"]:
            r["_x"].pop("links", None)
            p = new_page(r["URL"])
            fill(p, r)
            site["pages"].append(p)
        site["found"] = site["read"] = len(site["pages"])
        if result["stopped"]:
            site["notes"].append(result["stopped"])
        if source != "crawl":
            site["notes"].append("No XML sitemap was found, so the site was crawled from its homepage: pages that are "
                                 "not linked could not be found.")
        home = next((p for p in site["pages"] if not p["segs"]), None)
        site["home_menu"] = home["menu"] if home else ""
        return finish(site)

    files, entries = core.read_sitemaps(session, disc, timeout)
    inv = core.build_inventory(disc, files, entries)
    urls = inv["urls"]
    site["source"] = "Sitemap"
    seen = set()
    for url, sm, lm in zip(urls["URL"], urls["Sitemap File"], urls["Lastmod"]):
        if core.host_key(url) != site["host"] or url.lower().split("?")[0].endswith(_SKIP_EXT) or not wanted(url):
            continue
        key = cl.page_key(url)
        if key in seen:
            continue
        seen.add(key)
        site["pages"].append(new_page(url, sm or "", lm or ""))
    site["found"] = len(site["pages"])
    if not site["pages"]:
        site["error"] = "The sitemap lists no pages of this site" + (" that match the filter." if inc or exc else ".")
        return site
    _home_menu(session, site, timeout)
    if deep:
        classify(site)  # a first guess from the URLs, the sitemap and the homepage menu, to choose what to read
        chosen = choose(site["pages"], service_limit, blog_limit)
        site["sample"] = len(chosen) < sum(1 for p in site["pages"] if p["auto"] in COMPARED + ["Other page"])
        _read(session, site, chosen, settings, robots, on_progress)
    return finish(site)


def _read(session, site, pages, settings, robots, on_progress):
    results = {}
    core.run_audit([p["url"] for p in pages], settings["workers"], settings["timeout"], settings["delay"],
                   settings["user_agent"], results, on_progress or (lambda n, t: None), robots,
                   site_hook(False, site["menus"]), session)
    for i, p in enumerate(pages):
        if i in results:
            fill(p, results[i])
    site["read"] = len(results)


def choose(pages: list, service_limit: int, blog_limit: int) -> list:
    """The pages Deep mode reads: services, industry, location, category and other pages (within service_limit),
    then blog posts spread evenly (within blog_limit). Count-only pages are not read."""
    first = [p for p in pages if not p["segs"]][:1]  # the homepage: its menu and its schema
    first += [p for p in pages if p["auto"] in ("Service", "Industry", "Location", "Category", "Other page")]
    first = first[:service_limit]
    posts = [p for p in pages if p["auto"] == "Blog post"]
    if len(posts) > blog_limit:
        step = len(posts) / blog_limit
        posts = [posts[int(i * step)] for i in range(blog_limit)]
    return first + posts


def finish(site: dict) -> dict:
    read = max(site["read"], 1)
    blocked = sum(1 for p in site["pages"] if p["read"] and p["status"] in (401, 403, 429))
    if blocked and blocked >= max(3, 0.1 * read):
        site["notes"].append(f"{blocked} pages answered 401, 403 or 429: the site limits automated visits. Run again "
                             "with fewer Requests at the same time and a Pause per request of 1 second or more.")
    js = sum(1 for p in site["pages"] if p["read"] and p.get("js") == "Likely")
    if js and js >= max(3, 0.3 * read):
        site["notes"].append(f"{js} pages seem to load their text with JavaScript, which this tool cannot read; their "
                             "topics come from the title and URL only.")
    classify(site)
    return site


# --------------------------------------------------------------------------
# 3. Page types
# --------------------------------------------------------------------------
def sitemap_hint(sitemap_file: str) -> str:
    try:
        name = urlsplit(sitemap_file).path.rsplit("/", 1)[-1].lower()
    except ValueError:
        return ""
    if not name or name in ("sitemap.xml", "sitemap_index.xml", "sitemap-index.xml", "sitemap.xml.gz", "sitemaps.xml"):
        return ""
    for pat, t in SITEMAP_HINTS:
        if pat.search(name):
            return t
    return ""


def section_type(name: str) -> str:
    low = core.clean(name or "").lower()
    if not low or len(low.split()) > 4:
        return ""
    for pat, t in MENU_SECTIONS:
        if pat.search(low):
            return t
    return ""


def find_city(p: dict) -> str:
    """The city a location page is about, from its URL or title ('' when none)."""
    words = re.split(r"[-_/ ]+", "/".join(p["segs"]).lower() + " " + (p["title"] + " " + p["h1"]).lower())
    joined = "-".join(words)
    for c in sorted(CITY_WORDS, key=len, reverse=True):
        if re.search(rf"(^|-){re.escape(c)}(-|$)", joined):
            return c
    slug = p["segs"][-1] if p["segs"] else ""
    m = re.search(r"-in-([a-z]{3,})$", slug)
    if m and len(slug.split("-")) <= 6 and m.group(1) not in cl.STOP and m.group(1) not in NOT_PLACES \
            and re.search(r"(^|-)(seo|marketing|agency|company|companies|services?|consultants?|experts?|firm)(-|$)", slug):
        return m.group(1)
    return ""


def _slug(p: dict) -> str:
    return p["segs"][-1] if p["segs"] else ""


def _is_industry(p: dict) -> bool:
    """An industry page: 'seo-for-dentists', 'dental-seo', 'real-estate-marketing', 'healthcare'. A service for
    an industry ('healthcare-data-collection', 'ecommerce-app-development') is a service, not an industry page."""
    slug = _slug(p)
    parts = [cl.stem(w) for w in re.split(r"[-_]+", slug) if w]
    words = set(parts) | {"-".join(x) for x in zip(parts, parts[1:])}
    if not words & INDUSTRY_WORDS or len(parts) > 5:
        return False
    if re.search(r"(^|-)for-", slug):
        return True
    if re.search(r"(^|-)(seo|marketing|advertising|ppc|leads?|website|web-design)$", slug):
        return True
    return len(parts) <= 3 and not OFFER_WORDS.search(slug)


ARTICLE_TITLE = re.compile(r"^\s*(how|why|what|when|which|who|is|are|can|should|do|does|will|top \d+|\d+ )\b|\?",
                           re.I)
ARTICLE_SLUG = re.compile(r"(^|-)(how|what|why|when|guide|tips|ways|ideas|examples|mistakes|checklist|vs|reasons|"
                          r"best|top|strategy|strategies|explained|basics|benefits|role|importance|future|trends|"
                          r"challenges|\d+)(-|$)")


def _schema_has(p: dict, pattern: str, ignore: set) -> bool:
    s = (p.get("schema") or "").lower()
    return bool(re.search(pattern, s)) and not any(re.search(pattern, i) for i in ignore)


def _guess(p: dict, site: dict, ctx: dict) -> tuple:
    """(type, why) for one page."""
    segs = p["segs"]
    url = p.get("final") or p["url"]
    if not segs:
        return "Homepage", "Homepage"
    if p["read"] and (p["status"] != 200 or (p.get("redirect") and cl.page_key(url) != p["key"])):
        return "Not compared", ("Redirects" if p.get("redirect") and p["status"] == 200
                                else f"Did not load ({p['status'] or p.get('error') or 'no answer'})")
    if p["read"] and p["indexable"] not in ("Yes", ""):
        return "Not compared", "Not indexable"
    slug = _slug(p)
    if DRAFT.search(slug) or (re.search(r"-\d$", slug) and re.sub(r"-\d$", "", slug) in ctx["slugs"]):
        return "Draft / duplicate", "Looks like a copy, draft or old version of another page"
    if len(segs) == 1 and (segs[0] in HUBS or FOLDER_OF.get(segs[0]) in (
            "Blog post", "Service", "Industry", "Location", "Case study", "Resource", "PR / News", "Event", "Category")):
        return "Listing page", f"The {segs[0]} section page"
    last = FOLDER_OF.get(segs[-1])
    if len(segs) > 1 and (last in ("Blog post", "Service", "Industry", "Location", "Case study", "Resource",
                                   "PR / News", "Event", "Category", "Product") or segs[-1] in HUBS):
        return "Listing page", f"The /{segs[-1]}/ section page"
    for s in segs:  # count-only folders win straight away, at any level
        t = FOLDER_OF.get(s)
        if t in STRONG_FOLDER and not (t == "Company / People" and s in ("author", "authors") and len(segs) == 1):
            if s in ("author", "authors"):
                return "Listing page", "Author page"
            return t, f"In the /{s}/ folder"
    schema = (p.get("schema") or "").lower()
    if re.search(r"\bprofilepage\b", schema):
        return "Company / People", "Profile page schema"
    # Person schema is a team member's page only when the page has no date and is not an article: WordPress SEO
    # plugins put the author as a Person on every blog post (and some sites on every page)
    if re.search(r"\bperson\b", schema) and not ctx.get("person_ignore") and not p.get("published") and \
            not re.search(r"\b(blogposting|newsarticle|article|techarticle)\b", schema):
        return "Company / People", "Person schema"
    if re.search(r"\bjobposting\b", schema):
        return "Careers", "Job posting schema"
    base = cl.page_type(url, "")
    if base == "Utility" or (UTILITY_SLUG.search(slug) and not re.search(r"(^|-)(services?|solutions?|software)$", slug)):
        return "Utility", "Contact, policy, account or cart page"
    if base == "Archive":
        return "Listing page", "Listing, tag, category or pagination page"
    hint = sitemap_hint(p["sitemap_file"])
    if hint == "Listing page":
        return "Listing page", "Listed in a tag, author or category sitemap"
    if hint in STRONG_FOLDER:
        return hint, f"Listed in {urlsplit(p['sitemap_file']).path.rsplit('/', 1)[-1]}"

    scores, why = defaultdict(float), {}

    def add(t, w, reason):
        scores[t] += w
        if t not in why or w >= 3:
            why[t] = reason
    # content hubs: /insights/whitepaper/x is a resource; /insights/x with article dates is a blog post
    if segs[0] in HUBS and len(segs) > 1:
        sub = FOLDER_OF.get(segs[1]) if len(segs) > 2 else None
        if sub in STRONG_FOLDER:
            return sub, f"In /{segs[0]}/{segs[1]}/"
        if sub == "Blog post" and segs[1] in ("blog", "blogs", "articles", "article", "posts"):
            add("Blog post", 3, f"In /{segs[0]}/{segs[1]}/")
        elif sub == "Blog post":
            add("Resource", 3, f"In /{segs[0]}/{segs[1]}/")
        else:
            add("Resource", 2, f"In the /{segs[0]}/ section")
    m = ctx["menu"].get(p["key"])
    if m:
        st, how = m
        if st in ("Service", "Industry", "Location"):
            add(st, 4, how)
        elif st == "Case study":
            add("Case study", 2, how)
    for name, k in p.get("crumbs", [])[1:-1] if len(p.get("crumbs", [])) > 2 else p.get("crumbs", [])[1:]:
        st = section_type(name)
        if st in ("Service", "Industry", "Location"):
            add(st, 3, f"Breadcrumb: {name}")
            break
        if st == "Resource" and re.search(r"blog|article", name.lower()):
            add("Blog post", 3, f"Breadcrumb: {name}")
            break
        if k and ctx["service_keys"] and k in ctx["service_keys"]:
            add("Service", 2.5, f"Breadcrumb: under {name}")
            break
    if hint:
        add(hint, 3, f"Listed in {urlsplit(p['sitemap_file']).path.rsplit('/', 1)[-1]}")
    for s in segs[:-1]:
        t = FOLDER_OF.get(s)
        if t and t not in STRONG_FOLDER:
            add(t, 3, f"In the /{s}/ folder")
            break
    if len(segs) > 1:
        lt = ctx["learned"].get(segs[0])
        if lt:
            add(lt[0], 3, lt[1])
    if segs and re.match(r"(19|20)\d\d$", segs[0]) and len(segs) > 1:
        add("Blog post", 3, "Date in the URL")
    if _schema_has(p, r"\b(blogposting|newsarticle|article|techarticle)\b", ctx["ignore"]):
        add("Blog post", 2.5, "Article schema")
    if _schema_has(p, r"\bservice\b", ctx["ignore"]):
        add("Service", 2, "Service schema")
    if _schema_has(p, r"\bproduct(group)?\b", ctx["ignore"]):
        add("Product", 1.5, "Product schema")
    if p.get("published") and "Blog post" not in ctx["ignore_dates"]:
        add("Blog post", 1.2, "Has a published date")
    if "case-stud" in slug:
        add("Case study", 3, "Case study in the URL")
    title = (p.get("title") or "").lower()
    if re.search(r"\bcase stud(y|ies)\b|\bsuccess stor(y|ies)\b", title):
        add("Case study", 3, "Case study in the title")
    if re.search(r"\b(white ?paper|e-?book|webinar|infographic)\b", title + " " + slug.replace("-", " ")):
        add("Resource", 3, "White paper, ebook or webinar in the title")
    if re.match(r"(now-)?hiring-|job-opening", slug) or re.search(r"\bnow hiring\b|\bjob opening\b", title):
        add("Careers", 3, "A job opening")
    city = find_city(p)
    if city and re.search(r"(seo|marketing|agency|company|services?|near-me|in-[a-z]+$)", "/".join(segs)):
        add("Location", 1.6, f"City in the URL ({city.replace('-', ' ').title()})")
    if _is_industry(p):
        add("Industry", 1.6, "An industry in the URL")
    words = slug.split("-")
    if re.match(r"hire-.*(developers?|programmers?|engineers?|experts?|team|consultants?)$", slug):
        add("Service", 2, "A hire-developers page")
    if re.search(r"(^|-)(partner|assessment|workshop|consultation)$", slug) and len(words) <= 5:
        add("Service", 1.5, "An offer page")
    if len(words) <= 6 and OFFER_WORDS.search(slug) and not re.search(r"(^|-)(how|what|why|guide|tips|vs|best|top)(-|$)", slug):
        add("Service", 1.5, "Service words in the URL")
    if len(words) >= 5 and re.search(r"(^|-)(how|what|why|when|guide|tips|ways|ideas|examples|mistakes|checklist|"
                                     r"vs|reasons|best|top|strategy|strategies|explained|basics|benefits|role|"
                                     r"importance|future|trends)(-|$)", slug):
        add("Blog post", 1.4, "Reads like an article title")
    if ARTICLE_TITLE.search(p.get("title") or ""):
        add("Blog post", 1.6, "Reads like an article title (a question or 'How...')")
    linked = ctx["linked_from_service"].get(p["key"])
    if linked and not scores.get("Blog post"):
        add("Service", 2.5, f"Linked from the service page {linked}")
    if not scores:
        return "Other page", "No sign of a service, industry, location or post"
    t = max(scores, key=lambda k: (scores[k], k == "Service"))
    if scores[t] < 1.4:
        return "Other page", "Weak signals only"
    return t, why[t]


def classify(site: dict):
    """Type of every page (p['auto'], p['why']) and its URL group (p['group'], for corrections on screen)."""
    pages = site["pages"]
    read = [p for p in pages if p["read"] and p["status"] == 200]
    home = next((p for p in read if not p["segs"]), None)
    ignore = set()
    for pat in (r"\bservice\b", r"\b(blogposting|newsarticle|article|techarticle)\b", r"\bproduct(group)?\b"):
        n = sum(1 for p in read if re.search(pat, (p.get("schema") or "").lower()))
        on_home = home is not None and re.search(pat, (home.get("schema") or "").lower())
        if len(read) >= 10 and ((on_home and n > SITEWIDE_SCHEMA * len(read)) or n > 0.9 * len(read)):
            ignore.add(pat)  # the site puts it on every page, so it says nothing about one page
    dated = sum(1 for p in read if p.get("published"))
    person = [p for p in read if re.search(r"\bperson\b", (p.get("schema") or "").lower())]
    # Person on most pages, mostly without a date: part of the template (an organisation's founder, say)
    person_ignore = len(read) >= 10 and len(person) > SITEWIDE_SCHEMA * len(read) and \
        sum(1 for p in person if p.get("published")) < 0.5 * len(person)
    ctx = {"person_ignore": person_ignore, "slugs": {_slug(p) for p in pages} | {s for p in pages for s in p["segs"][:-1]}, "ignore": ignore, "learned": {}, "service_keys": set(),
           "ignore_dates": {"Blog post"} if len(read) >= 10 and dated > 0.8 * len(read) else set(),
           "menu": _menu_types(site, {}), "linked_from_service": {}}
    site["ignored_schema"] = sorted(ignore)
    for p in pages:
        p["auto"], p["why"] = _guess(p, site, ctx)
    # learn each folder: where most pages look like blog posts / services, the rest of the folder follows
    by_folder = defaultdict(list)
    for p in pages:
        if len(p["segs"]) > 1 and p["auto"] not in LEFT_OUT:
            by_folder[p["segs"][0]].append(p)
    learned = {}
    for folder, members in by_folder.items():
        if len(members) < 3 or (folder in FOLDER_OF and FOLDER_OF[folder] != "Blog post" and folder not in HUBS):
            continue
        long_urls = sorted(len(_slug(p).split("-")) for p in members)
        articles = sum(1 for p in members if ARTICLE_SLUG.search(_slug(p)) or ARTICLE_TITLE.search(p.get("title") or ""))
        long_folder = long_urls[len(long_urls) // 2] >= 5 and \
            sum(1 for p in members if p["auto"] == "Service") < 0.6 * len(members)
        if long_folder and (len(members) >= 20 or (len(members) >= 5 and articles >= 0.3 * len(members))):
            # many pages with long, article-like URLs: a blog category folder (/bpo/how-to-...)
            learned[folder] = ("Blog post", f"Learned: /{folder}/ has {len(members)} pages with article-like URLs")
            continue
        kinds = Counter(p["auto"] for p in members if p["auto"] in ("Blog post", "Service", "Industry", "Product"))
        if kinds:
            t, n = kinds.most_common(1)[0]
            if n >= 0.6 * len(members) and n >= 3:
                learned[folder] = (t, f"Learned: {n} of {len(members)} pages in /{folder}/ look like {t.lower()}s")
    ctx["learned"] = learned
    # menus whose items are mostly services (a business unit's own menu) count as service menus
    known = {p["key"]: p["auto"] for p in pages}
    ctx["menu"] = _menu_types(site, known)
    ctx["service_keys"] = {k for k, t in known.items() if t == "Service"}
    # pages linked from the content of service pages, with no other sign, are sub-services
    for p in pages:
        if p["auto"] == "Service":
            name = cl.anchor_phrase(p["h1"] or p["title"]) or p["url"]
            for k in p.get("links_content", {}):
                ctx["linked_from_service"].setdefault(k, name)
    for p in pages:
        p["auto"], p["why"] = _guess(p, site, ctx)
    site["learned"] = learned
    for p in pages:
        p["group"] = group_key(p)


def _menu_types(site: dict, known: dict) -> dict:
    """page key -> (type, why) from the menus: the section a link sits in ('Services', 'Industries'...), or, for a
    menu without section names (a business unit's own menu), what most of its links are."""
    out = {}
    for mkey, entries in site.get("menus", {}).items():
        sections = defaultdict(list)
        for key, text, section, parent, depth in entries:
            sections[section].append(key)
        for section, keys in sections.items():
            st = section_type(section)
            if not st and known:
                kinds = Counter(known.get(k) for k in keys if known.get(k) in ("Service", "Blog post", "Industry"))
                if kinds and kinds.most_common(1)[0][0] == "Service" and kinds["Service"] >= max(3, 0.5 * len(keys)):
                    st = "Service"
            if not st:
                continue
            how = f"In the {section} menu" if section else "In a menu of services"
            for k in keys:
                out.setdefault(k, (st, how))
    return out


def menu_parents(site: dict) -> dict:
    """page key -> its parent in the site's menus (the most common one when menus disagree)."""
    votes = defaultdict(Counter)
    for entries in site.get("menus", {}).values():
        for key, text, section, parent, depth in entries:
            if parent:
                votes[key][parent] += 1
    return {k: v.most_common(1)[0][0] for k, v in votes.items()}


def group_key(p: dict) -> str:
    """The URL group a page belongs to, for changing types on screen: its folder, or top-level pages by type."""
    if len(p["segs"]) > 1:
        return f"/{p['segs'][0]}/"
    return f"Top-level pages ({p['auto']})"


def apply_types(sites: list, overrides: dict):
    """Final type of every page: your choice for its URL group (overrides {(site no, group): type}), else the type
    found for the page itself."""
    for n, s in enumerate(sites):
        for p in s["pages"]:
            t = overrides.get((n, p["group"])) if overrides else None
            p["type"] = t if t and t in ALL_TYPES else p["auto"]
            p["type_why"] = "Changed by you" if t and t != p["auto"] else p["why"]


# --------------------------------------------------------------------------
# 4. Services as a tree: L1 > L2 > L3 > L4
# --------------------------------------------------------------------------
CORE_STOP = {"services", "service", "company", "companies", "agency", "solutions", "solution", "consulting",
             "consultants", "outsourcing", "and", "for", "the", "of", "in", "to", "a", "an", "with", "your"}


def core_words(p: dict) -> set:
    return {cl.stem(w) for w in re.split(r"[-_ ]+", _slug(p).lower()) if w and w not in CORE_STOP and not w.isdigit()}


def _above(a: str, b: str, nodes: dict, mp: dict) -> bool:
    """True when page a is above page b: b's menu parent, breadcrumb or URL folder leads to a."""
    pb = nodes.get(b)
    if pb is None:
        return False
    if mp.get(b) == a or any(ck == a for _, ck in pb.get("crumbs", [])):
        return True
    pa = nodes.get(a)
    return bool(pa) and pb["url"].rstrip("/").startswith(pa["url"].rstrip("/") + "/")


def page_name(p: dict, brands: set = frozenset()) -> str:
    title = cl.clean_title(p["title"], brands) if p["title"] else ""
    name = cl.anchor_phrase(p["h1"]) if p["h1"] and len(p["h1"].split()) <= 8 else cl.anchor_phrase(title)
    if not name:
        name = _slug(p).replace("-", " ").replace("_", " ")
    return nice(name)


ACRONYMS = {"seo", "ppc", "faq", "faqs", "sem", "smm", "b2b", "b2c", "crm", "ui", "ux", "ai", "sms", "api", "cro",
            "gmb", "gbp", "orm", "roi", "kpi", "kpis", "saas", "hvac", "usa", "uk", "uae", "erp", "cms", "aeo", "geo",
            "xml", "html", "url", "urls", "css", "pr", "rpa", "llm", "llms", "ml", "bi", "qa", "it", "aws", "pdf",
            "ocr", "rlhf", "nlp", "iot", "emr", "ehr", "mga", "mgas", "ibm", "sql", "php", "3d", "2d", "gpt", "sap",
            "bpo", "kpo", "lpo", "rcm", "bim", "mep", "aec", "ar", "ap", "lidar", "sft"}


def nice(name: str) -> str:
    """A name as people write it: first letter capital, SEO / AI / CRM in capitals."""
    words = [w.upper() if w.lower() in ACRONYMS else w for w in (name or "").split()]
    out = " ".join(words)
    return out[:1].upper() + out[1:]


def service_tree(site: dict, brands: set = frozenset(), parents_fixed: dict = None) -> list:
    """Every service page with its parent and level, in tree order.

    Parent, in this order of trust: the breadcrumb, the menu, the URL folder (/insurance/services/ai-agents sits
    under /insurance/services), a service page that links to it and whose URL words it contains, the URL words
    alone. A business-unit folder with several services (/insurance/, /healthcare/) is a top-level line.
    parents_fixed: {page key: parent key or ''} chosen on screen.
    Returns [{key, name, url, level, parent, how, path, children}]"""
    pages = {p["key"]: p for p in site["pages"]}
    nodes = {p["key"]: p for p in site["pages"] if p.get("type", p.get("auto")) == "Service"}
    # business units: a folder with three or more services and a page of its own
    folders = Counter(p["segs"][0] for p in nodes.values() if len(p["segs"]) > 1)
    for folder, n in folders.items():
        if n >= 3:
            root = next((k for k, p in pages.items() if p["segs"] == [folder]), None)
            if root and root not in nodes and pages[root].get("type", pages[root].get("auto")) not in (
                    "Not compared", "Utility", "Draft / duplicate"):
                nodes[root] = pages[root]
    mp = menu_parents(site)
    sections = {core.clean(e[2]).lower() for entries in site.get("menus", {}).values() for e in entries if e[2]}
    out_links = {k: set(p.get("links_content", {})) & set(nodes) for k, p in nodes.items()}
    hub = {k: len(v) for k, v in out_links.items()}
    words = {k: core_words(p) for k, p in nodes.items()}
    parent, how = {}, {}

    def creates_cycle(child, par):
        seen = set()
        while par and par not in seen:
            if par == child:
                return True
            seen.add(par)
            par = parent.get(par)
        return False

    fixed = parents_fixed or {}
    order = sorted(nodes, key=lambda k: (len(nodes[k]["segs"]), len(words[k]), k))
    for k in order:
        p = nodes[k]
        cands = []
        if k in fixed:
            cands.append((fixed[k], "Chosen by you"))
        trail = [c for c in p.get("crumbs", []) if c[1] != k]
        for name, ck in reversed(trail):
            if ck in nodes and ck != k:
                # 'Data products' > Frontier Alignment: a menu section's name linked to a page is not that page
                own = {cl.stem(w) for w in re.findall(r"\w+", (nodes[ck]["h1"] + " " + nodes[ck]["title"] + " " +
                                                               _slug(nodes[ck]).replace("-", " ")).lower())}
                said = {cl.stem(w) for w in re.findall(r"\w+", name.lower())} - CORE_STOP
                if name.lower() in sections and not (said <= own):
                    continue
                cands.append((ck, "Breadcrumb"))
                break
        if mp.get(k) in nodes:
            cands.append((mp[k], "Menu"))
        segs = p["segs"]
        host = core.host_key(p["url"])
        for cut in range(len(segs) - 1, 0, -1):
            ak = host + "/" + "/".join(segs[:cut])
            if ak in nodes:
                cands.append((ak, "URL folder"))
                break
        linkers = [c for c in nodes if c != k and k in out_links[c]]
        best = None
        for c in linkers:
            sub = words[c] <= words[k] and len(words[c]) < len(words[k])
            general = len(words[c]) <= len(words[k]) and hub[c] >= 3
            if sub or general:
                score = (2 if sub else 0) + min(hub[c], 20) / 20
                if best is None or score > best[0]:
                    best = (score, c)
        if best:
            cands.append((best[1], "Linked from parent"))
        subs = [c for c in nodes if c != k and len(words[c]) >= 2 and words[c] < words[k]]
        if subs:
            cands.append((max(subs, key=lambda c: (len(words[c]), hub[c])), "URL words"))
        valid = []
        for c, h in cands:
            if c == "" and h == "Chosen by you":
                valid = [("", h)]
                break  # chosen by you: top level
            if c in nodes and not creates_cycle(k, c):
                valid.append((c, h))
        if valid and valid[0][0]:
            pick = valid[0]
            if pick[1] != "Chosen by you":
                # a flat breadcrumb (Services > Data Services > page) and a deeper menu (Data Appending > page):
                # the more specific parent wins when it sits under the other one
                for c, h in valid[1:]:
                    if c != pick[0] and _above(pick[0], c, nodes, mp):
                        pick = (c, h)
            parent[k], how[k] = pick
    children = defaultdict(list)
    for k in nodes:
        children[parent.get(k, "")].append(k)
    for v in children.values():
        v.sort(key=lambda k: (-len(children.get(k, [])), page_name(nodes[k], brands).lower()))
    rows = []

    def walk(k, level, path):
        name = page_name(nodes[k], brands)
        rows.append({"key": k, "name": name, "url": nodes[k]["url"], "level": level, "parent": parent.get(k, ""),
                     "how": how.get(k, "Top level"), "path": path + [name], "children": len(children.get(k, []))})
        for c in children.get(k, []):
            walk(c, level + 1, path + [name])
    for k in children.get("", []):
        walk(k, 1, [])
    return rows


# --------------------------------------------------------------------------
# 5. Topic words, for matching pages across sites and blog posts to services
# --------------------------------------------------------------------------
HEAD_STOP = {"services", "service", "agency", "agencies", "company", "companies", "solutions", "solution",
             "expert", "experts", "consultant", "consultants", "consulting", "professional", "affordable",
             "leading", "trusted", "certified", "firm", "firms", "near", "me", "online", "page", "pages",
             "outsourcing", "outsource", "provider", "providers"}
SYNONYMS = {"dental": "dentist", "website": "web", "websites": "web", "attorney": "lawyer", "attorneys": "lawyer",
            "law": "lawyer", "legal": "lawyer", "commerce": "ecommerce", "realtor": "real", "realtors": "real",
            "optimisation": "optimization", "jewelry": "jewellery", "doctors": "doctor", "socials": "social",
            "labelling": "labeling", "cleaning": "cleansing", "modernisation": "modernization"}
SURFACES = defaultdict(Counter)  # topic word -> how it is written on the pages (for names)


def norm_words(text: str) -> str:
    return "".join(SYNONYMS.get(w.lower(), w) for w in re.split(r"(\W+)", text or ""))


def head_doc(p: dict, brands: set, quick: bool = False) -> tuple:
    """Topic words of a page's title, H1, URL words and H2s (Counter), and the words of its title / H1 / URL."""
    counts, heads = Counter(), Counter()
    title = cl.clean_title(p["title"], brands)
    # the last part of the URL only: /ai-data/data-annotation and /ai-data/data-collection are different services
    slug_words = " ".join(s.replace("-", " ").replace("_", " ") for s in p["segs"][-1:]
                          if s not in cl.GENERIC_FOLDERS and s not in FOLDER_OF and s not in HUBS)
    slug_words = re.sub(r"\.(html?|php|aspx?)$", "", slug_words)
    city = find_city(p)
    parts = [(title, 2.0), (p["h1"], 1.0 if core.clean(p["h1"]).lower() == core.clean(title).lower() else 2.0),
             (slug_words, 3.0 if quick or not p["read"] else 2.0)]
    parts += [(h, 0.5) for h in p.get("h2s", [])[:12]]
    for text, w in parts:
        if not text:
            continue
        text = norm_words(text)
        if city:
            text = re.sub(rf"\b{re.escape(city.replace('-', ' '))}\b", " . ", text, flags=re.I)
        cl._add_terms(text, w, counts, SURFACES)
    for text in (title, p["h1"], slug_words):
        if text:
            cl._add_terms(norm_words(text), 1.0, heads)
    for d in (counts, heads):
        for t in [t for t in d if any(x in HEAD_STOP or x in CITY_WORDS for x in t.split())]:
            del d[t]
    return counts, set(heads)


def body_doc(p: dict, template: set) -> Counter:
    counts = Counter()
    if not p.get("text"):
        return counts
    t = zlib.decompress(p["text"]).decode("utf-8", "replace")
    body = " . ".join(b for b in t.split(core.BLOCK_MARK) if re.sub(r"\W+", " ", b.lower()).strip() not in template)
    bc = Counter()
    cl._add_terms(norm_words(body), 1.0, bc, max_words=cl.MAX_BODY_WORDS)
    for term, k in bc.items():
        if " " not in term or k >= 2:
            counts[term] += k
    return counts


def site_template(pages: list) -> set:
    """Text blocks repeated on many pages of one site (calls to action, sign-up boxes)."""
    df = Counter()
    for p in pages:
        if p.get("text"):
            t = zlib.decompress(p["text"]).decode("utf-8", "replace")
            df.update({re.sub(r"\W+", " ", b.lower()).strip() for b in t.split(core.BLOCK_MARK) if len(b.split()) >= 3})
    need = max(3, math.ceil(len(pages) * 0.2))
    return {b for b, k in df.items() if k >= need}


def matrix(docs: list, cap: int = 6000, min_df: int = 1, max_share: float = 1.0):
    """TF-IDF rows (unit length) for a list of Counters. Words on one page only still count in its length.
    max_share: words found on more than this share of the pages are left out (they say nothing)."""
    n = len(docs)
    df = Counter()
    for d in docs:
        df.update(d.keys())
    common = {t for t, c in df.items() if n >= 20 and c > max_share * n}
    if common:
        docs = [Counter({t: c for t, c in d.items() if t not in common}) for d in docs]
        df = Counter({t: c for t, c in df.items() if t not in common})
    vocab = [t for t, c in df.items() if c >= min_df]
    if len(vocab) > cap:
        vocab = sorted(vocab, key=lambda t: (-df[t], t))[:cap]
    vid = {t: i for i, t in enumerate(vocab)}
    idf = {t: math.log((1 + n) / (1 + c)) + 1 for t, c in df.items()}
    X = np.zeros((n, len(vocab)), dtype=np.float32)
    for i, d in enumerate(docs):
        total = 0.0
        for t, c in d.items():
            w = (1 + math.log(max(c, 1.0))) * idf[t]
            total += w * w
            j = vid.get(t)
            if j is not None:
                X[i, j] = w
        X[i] /= (math.sqrt(total) or 1.0)
    return X, vocab, idf


def surface(term: str) -> str:
    forms = SURFACES.get(term)
    return forms.most_common(1)[0][0] if forms else term
