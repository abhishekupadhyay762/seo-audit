"""
SEO Audit Toolkit - backlink action plan (used by the Backlink gap tool)

Turns the backlink gap into a short, practical to-do list, split by how the link is built:

  Build it yourself        business listings, directories, profiles, app and document sites: no outreach needed
  Guest posts              sites that publish articles from other companies: pitch an article
  Roundups and lists       "top 10 / best" pages that list competitors and not you: ask to be added
  Outreach and partners    partner, client, resource and image links: a relationship or a reason to link
  Digital PR               news, media, edu, gov and wiki: expert comments, data and stories
  Win back                 sites that linked to you before and still link to a competitor

Every target gets a score, how hard it is, how relevant the linking page is to your services, the steps to take,
a pitch idea, where to start and (optional) the contact page and e-mail addresses found on the site.
Spam, link farms, scraped pages and other links that are not worth having are left out.
"""

import io
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote_plus, urljoin, urlsplit

import pandas as pd

import seo_backlinks as bl
import seo_core as core

PLANS = ["Build it yourself", "Guest posts", "Roundups and lists", "Outreach and partners", "Digital PR", "Win back"]
PLAN_INFO = {
    "Build it yourself": ("build", "green", "No outreach: create or claim the profile yourself."),
    "Guest posts": ("edit_note", "blue", "Pitch an article to sites that publish other companies' articles."),
    "Roundups and lists": ("format_list_numbered", "purple", "Ask to be added to 'top' and 'best' lists that name competitors."),
    "Outreach and partners": ("handshake", "teal", "Partner, client, resource and image links: give the site a reason to link."),
    "Digital PR": ("campaign", "orange", "High-authority news, edu and wiki links: expert comments, data and stories."),
    "Win back": ("restore", "red", "Sites that linked to you before: ask them to restore the link."),
}

# link type -> (plan, effort, time needed, steps)
TYPE_PLAN = {
    "Business listing / profile": ("Build it yourself", "Easy", "15-30 min",
        "1) Search the site for your company and claim the profile if it exists. 2) If not, use Add company / Sign up. "
        "3) Use the same company name, address, phone and description as your website. 4) Add your website link, logo, "
        "services, case studies and ask 2-3 clients for reviews."),
    "Directory": ("Build it yourself", "Easy", "10-20 min",
        "1) Check the directory is edited and fits your industry (skip 'add any URL' sites). 2) Find Submit / Add listing. "
        "3) Pick the right category and write a unique description. 4) Link to your homepage or main service page."),
    "Social profile": ("Build it yourself", "Easy", "10-15 min",
        "1) Create or complete your company profile. 2) Add the website link in the bio or about section. "
        "3) Post once so the profile is not empty."),
    "Profile link": ("Build it yourself", "Easy", "10-15 min",
        "1) Join only if you will take part. 2) Fill the profile with your role and company. 3) Add your website link."),
    "App store / software listing": ("Build it yourself", "Easy", "30 min",
        "1) List your software, app or service. 2) Add screenshots, a clear description and the website link. "
        "3) Ask clients for reviews."),
    "Document sharing": ("Build it yourself", "Easy", "30 min",
        "1) Upload a useful PDF, deck or report (a guide, checklist or case study). 2) Link to the matching page of "
        "your site inside the document and in the description."),
    "Code repository": ("Build it yourself", "Medium", "1-2 h",
        "1) Publish a useful snippet, tool or 'awesome' list contribution. 2) Link your site from the README or profile."),
    "Forum / Q&A": ("Build it yourself", "Medium", "20 min per answer",
        "1) Find questions about your services. 2) Write a genuinely helpful answer. 3) Link to your page only where it "
        "adds detail the answer cannot."),
    "Press release": ("Build it yourself", "Medium", "1-2 h (may cost)",
        "1) Use it for real news only (launch, award, partnership, funding). 2) Write a short release with one link to "
        "the relevant page. 3) Check the price and whether links are dofollow before paying."),
    "Guest post / article": ("Guest posts", "Medium", "3-6 h per article",
        "1) Read 2-3 recent articles on the site. 2) Open Find guest post page or the site's contact page. 3) Pitch 3 "
        "topic ideas that fit their readers and your expertise. 4) Write an original, practical article and ask for one "
        "contextual link to your most relevant page."),
    "Listicle / roundup": ("Roundups and lists", "Medium", "20-30 min",
        "1) Read the list (example link) and note what each entry shows. 2) Find the author or editor. 3) E-mail why "
        "you belong: services, clients, reviews, awards. 4) Send a ready-to-paste entry: 50-word description, logo, link."),
    "Homepage / partner link": ("Outreach and partners", "Hard", "Relationship",
        "1) Check why the competitor is linked (partner, client, vendor, sponsor, member). 2) If you have the same kind "
        "of relationship, ask for a listing on the partners / clients page. 3) Otherwise note it for future partnerships."),
    "Image link": ("Outreach and partners", "Medium", "1-2 h",
        "1) Offer a useful image, chart or infographic the site can use. 2) Ask for an image credit linking to your page."),
    "Other": ("Outreach and partners", "Medium", "30 min",
        "1) Open the example link to see why the competitor is linked. 2) If you can offer the same or better (a "
        "resource, tool, data, case study), contact the site owner with that reason."),
    "News / media": ("Digital PR", "Hard", "Ongoing",
        "1) Offer expert comments to journalists (Qwoted, Featured, Help a B2B Writer, Source of Sources). 2) Pitch "
        "original data or a story from your work. 3) Follow the writer who covered the competitor."),
    "Edu / Gov": ("Digital PR", "Hard", "Ongoing",
        "1) Look for resource, research, scholarship, internship or partnership pages. 2) Offer something that genuinely "
        "helps students or the public (a guide, data, a talk)."),
    "Wiki": ("Digital PR", "Hard", "Ongoing",
        "1) Only where your page is a genuine, citable source for a fact. 2) Never add self-promotional links: they get "
        "removed."),
}
PROFILE_TYPES = {"Business listing / profile", "Directory", "Social profile", "Profile link", "App store / software listing"}
LOW_VALUE = {"Blog comment", "Social bookmarking", "Article site / Web 2.0"}   # left out unless High quality
EFFORT_POINTS = {"Easy": 15, "Medium": 8, "Hard": 3}
QUALITY_POINTS = {"High": 40, "Medium": 28, "Low": 12}

# Generic words that say nothing about a business (left out of the automatic topics)
STOP = set("""
a an and are as at be by com co for from how in is it its of on or our the to us we what why with you your www html htm
php aspx asp index page pages home blog blogs post posts article articles news category categories tag tags author
about contact services service solutions solution company companies best top guide guides new amp en us in uk au ca
product products resources resource case study studies learn more https http wp content uploads de fr es
""".split())
GUEST_SIGNS = re.compile(r"guest[- ]?post|write[- ]for[- ]us|contribut|sponsored|submit[- ](an[- ])?article|"
                         r"/author/|/contributors?/|by guest|partner content", re.I)


def _tokens(text: str) -> list:
    return [w for w in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in STOP and not w.isdigit()]


def auto_topics(result: dict, n: int = 25) -> list:
    """Words that describe the business, from the pages of your site that get links (or the competitors')."""
    links = result["links"]
    if links.empty:
        return []
    counts = Counter()
    # the linked pages of your site count double; competitors' linked pages fill in what yours do not show
    for site_rows, weight in ((links[links["Site"] == result["yours"]], 2), (links[links["Site"] != result["yours"]], 1)):
        for url in site_rows["Target URL"].dropna().astype(str).unique():
            try:
                for w in set(_tokens(urlsplit(url).path)):
                    counts[w] += weight
            except ValueError:
                continue
    site_words = set()
    for s in result["sites"]:
        site_words |= set(_tokens(s))
    return [w for w, _ in counts.most_common(n * 2) if w not in site_words][:n]


def parse_topics(text: str) -> list:
    out = []
    for part in re.split(r"[,\n]+", text or ""):
        p = part.strip().lower()
        if p:
            out.append(p)
    return out


def relevance(text: str, topics: list) -> tuple:
    """(High / Medium / Low, the topics found). Phrases count when all their words appear."""
    if not topics:
        return "Unknown", ""
    low = (text or "").lower()
    words = set(_tokens(low))
    hits = []
    for t in topics:
        parts = _tokens(t) or [t]
        if all(p in words or p in low for p in parts):
            hits.append(t)
    label = "High" if len(hits) >= 2 else ("Medium" if hits else "Low")
    return label, ", ".join(hits[:4])


def _search(domain: str, words: str) -> str:
    return "https://www.google.com/search?q=" + quote_plus(f"site:{domain} {words}")


def _guest_signals(links: pd.DataFrame, comps: list) -> dict:
    """{domain: (label, reason)} from the competitor links each domain gives."""
    c = links[links["Site"].isin(comps)]
    out = {}
    for d, g in c.groupby("Referring Domain"):
        text = " ".join(g["Source URL"].astype(str)) + " " + " ".join(g["Source Title"].astype(str))
        articles = int((g["Link Type"] == "Guest post / article").sum())
        sites = g.loc[g["Link Type"] == "Guest post / article", "Site"].nunique()
        if GUEST_SIGNS.search(text):
            out[d] = ("Yes", "a page on the site mentions guest posts, contributors or sponsored content")
        elif sites >= 2:
            out[d] = ("Likely", f"articles linking to {sites} competitors")
        elif articles:
            out[d] = ("Possible", "an article links to a competitor")
    return out


PLAN_COLS = ["Plan", "Referring Domain", "Score", "Effort", "Time", "Quality", "Relevance", "Topics Matched",
             "Link Type", "Follow", "Competitors Linking", "Linked Competitors", "Accepts Guest Posts", "What To Do",
             "Pitch Idea", "Start Here", "Find Contact", "Example Link", "Example Title", "Anchor", "Why (quality)"]


def action_plan(result: dict, topics: list) -> pd.DataFrame:
    """Every worthwhile gap domain with its plan, score, effort, relevance, steps and pitch."""
    gap = bl.gap_rows(result)
    if gap.empty:
        return pd.DataFrame(columns=PLAN_COLS)
    comps = result["competitors"]
    site_cols = {s: bl._site_col(s, result["yours"]) for s in comps}
    guest = _guest_signals(result["links"], comps)
    n_comp = max(len(comps), 1)
    rows = []
    for r in gap.to_dict("records"):
        q, t = r["Quality"], r["Link Type"]
        if q == "Spam" or t not in TYPE_PLAN and t not in LOW_VALUE:
            continue
        if t in LOW_VALUE:
            if q != "High":
                continue
            plan, effort, time_, steps = ("Build it yourself", "Easy", "15 min",
                                          bl.TYPE_INFO.get(t, (0, "Open the example link to decide."))[1])
        else:
            plan, effort, time_, steps = TYPE_PLAN[t]
        if r["Category"].startswith("Win back"):
            plan = "Win back"
            steps = ("1) Open the example link and check whether the page still exists and why your link went. 2) Thank "
                     "the site and ask them to restore or update the link to your current page. 3) If your page moved, "
                     "add a 301 redirect from the old URL. ") + steps
        domain = r["Referring Domain"]
        page_text = f"{domain} {r['Example Title']} {r['Example Link']} {r['Anchor']}"
        if t in PROFILE_TYPES:  # a company profile is about you, whatever the site's topic
            rel, matched = "Not needed", ""
        else:
            rel, matched = relevance(page_text, topics)
        linked = [s for s, col in site_cols.items() if str(r.get(col, "")).startswith(("Yes", "Lost"))]
        g_label, g_reason = guest.get(domain, ("", ""))
        if plan == "Guest posts" and not g_label:
            g_label, g_reason = "Unknown", "check the site for a write for us page"
        score = (QUALITY_POINTS.get(q, 0) + {"High": 20, "Medium": 10, "Low": 0, "Unknown": 8, "Not needed": 12}[rel]
                 + round(15 * r["Competitors Linking"] / n_comp) + (10 if r["Follow"] == "dofollow" else 0)
                 + EFFORT_POINTS[effort] + (10 if plan == "Win back" else 0)
                 + (5 if g_label in ("Yes", "Likely") else 0))
        title = str(r["Example Title"] or "").strip()
        topic = matched.split(", ")[0] if matched else (topics[0] if topics else "your service")
        pitch = {
            "Guest posts": f"Pitch a practical article on {topic}" + (f" for readers of '{title[:70]}'" if title else "")
                           + ", with one link to your matching service page.",
            "Roundups and lists": (f"Ask to be added to '{title[:80]}'" if title else "Ask to be added to the list")
                                  + "; send a 50-word entry, logo and proof (clients, reviews, awards).",
            "Build it yourself": "Use the same company name, address, phone and description everywhere.",
            "Outreach and partners": "Lead with the relationship or the resource you can offer, not with the link.",
            "Digital PR": f"Offer an expert comment or data on {topic}.",
            "Win back": "Mention the old link, thank them, and give the exact new URL to link to.",
        }[plan]
        start = r["Example Link"] if plan in ("Roundups and lists", "Win back") else f"https://{domain}/"
        contact_words = {"Guest posts": '"write for us" OR "guest post" OR "contribute"',
                         "Build it yourself": '"add company" OR "sign up" OR "add listing" OR "claim"',
                         "Roundups and lists": "contact OR editor OR author",
                         "Outreach and partners": "contact OR partners",
                         "Digital PR": "contact OR editor OR newsroom",
                         "Win back": "contact"}[plan]
        rows.append({
            "Plan": plan, "Referring Domain": domain, "Score": min(int(score), 100), "Effort": effort, "Time": time_,
            "Quality": q, "Relevance": rel, "Topics Matched": matched, "Link Type": t, "Follow": r["Follow"],
            "Competitors Linking": r["Competitors Linking"], "Linked Competitors": ", ".join(linked),
            "Accepts Guest Posts": g_label + (f" ({g_reason})" if g_reason else ""), "What To Do": steps,
            "Pitch Idea": pitch, "Start Here": start, "Find Contact": _search(domain, contact_words),
            "Example Link": r["Example Link"], "Example Title": title, "Anchor": r["Anchor"],
            "Why (quality)": r["Why (quality)"],
        })
    out = pd.DataFrame(rows, columns=PLAN_COLS)
    out["_p"] = out["Plan"].map({p: i for i, p in enumerate(PLANS)})
    return out.sort_values(["_p", "Score"], ascending=[True, False]).drop(columns="_p").reset_index(drop=True)


def shortlist(plan: pd.DataFrame, per_plan: int = 25) -> pd.DataFrame:
    """The best targets of each plan (High and Medium quality first)."""
    if plan.empty:
        return plan
    return plan.groupby("Plan", sort=False, group_keys=False).head(per_plan).reset_index(drop=True)


# --------------------------------------------------------------------------
# Contact finder (optional: opens each site's homepage and contact page)
# --------------------------------------------------------------------------
CONTACT_WORDS = re.compile(r"contact|get[- ]in[- ]touch|reach[- ]us", re.I)
GUEST_WORDS = re.compile(r"write[- ]for[- ]us|guest[- ]?post|contribut|submit[- ](an[- ])?article|become[- ]an?[- ]author", re.I)
PARTNER_WORDS = re.compile(r"advertis|partner|sponsor|media[- ]kit|press", re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
BAD_EMAIL = re.compile(r"\.(png|jpe?g|gif|webp|svg)$|example\.|sentry|wixpress|@2x|domain\.com|email\.com", re.I)


def _page_links(html: str, base: str) -> list:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    out = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = " ".join(a.get_text(" ").split())[:80]
        if href.lower().startswith("mailto:"):
            out.append(("mailto", href[7:].split("?")[0], text))
            continue
        try:
            out.append(("link", urljoin(base, href), text))
        except ValueError:
            continue
    return out


def _emails(html: str, links: list) -> list:
    found = [v for kind, v, _ in links if kind == "mailto"] + EMAIL.findall(html or "")
    clean = []
    for e in found:
        e = e.strip().strip(".").lower()
        if EMAIL.fullmatch(e) and not BAD_EMAIL.search(e) and e not in clean:
            clean.append(e)
    return clean[:4]


def find_contacts(session, domain: str, timeout: int = 10) -> dict:
    out = {"Contact Page": "", "Write For Us Page": "", "Advertise / Partner Page": "", "Emails": "", "Checked": "No answer"}
    res = core.fetch_raw(session, f"https://{domain}/", timeout, max_bytes=1_500_000)
    if not res.get("body"):
        res = core.fetch_raw(session, f"http://{domain}/", timeout, max_bytes=1_500_000)
    body = res.get("body") or b""
    if not body:
        return out
    html = body.decode("utf-8", "replace")
    base = res.get("final_url") or f"https://{domain}/"
    links = _page_links(html, base)
    host = core.host_key(base)
    for kind, url, text in links:
        if kind != "link" or core.host_key(url) != host:
            continue
        probe = f"{url} {text}"
        if not out["Write For Us Page"] and GUEST_WORDS.search(probe):
            out["Write For Us Page"] = url
        elif not out["Contact Page"] and CONTACT_WORDS.search(probe):
            out["Contact Page"] = url
        elif not out["Advertise / Partner Page"] and PARTNER_WORDS.search(probe):
            out["Advertise / Partner Page"] = url
    emails = _emails(html, links)
    if out["Contact Page"] and len(emails) < 2:
        c = core.fetch_raw(session, out["Contact Page"], timeout, max_bytes=1_000_000)
        if c.get("body"):
            chtml = c["body"].decode("utf-8", "replace")
            emails += [e for e in _emails(chtml, _page_links(chtml, out["Contact Page"])) if e not in emails]
    out["Emails"] = ", ".join(emails[:4])
    out["Checked"] = "Yes"
    return out


def contacts_for(domains: list, settings: dict, on_progress=None) -> pd.DataFrame:
    agent = core.USER_AGENTS.get("Chrome (desktop)") or settings.get("user_agent")  # sites answer browsers best
    session = core.make_session(settings.get("workers", 10), agent, settings.get("headers"), settings.get("auth"))
    rows = {}
    with ThreadPoolExecutor(max_workers=min(settings.get("workers", 10), 12)) as ex:
        futures = {ex.submit(find_contacts, session, d, min(settings.get("timeout", 10), 12)): d for d in domains}
        for n, fut in enumerate(as_completed(futures), 1):
            d = futures[fut]
            try:
                rows[d] = fut.result()
            except Exception:
                rows[d] = {"Checked": "Error"}
            if on_progress:
                on_progress(n, len(futures))
    out = pd.DataFrame.from_dict(rows, orient="index")
    out.index.name = "Referring Domain"
    return out.reset_index()


# --------------------------------------------------------------------------
# Outreach sheet (Excel, opens in Google Sheets)
# --------------------------------------------------------------------------
SHEET_COLS = ["#", "Referring Domain", "Score", "Effort", "Time", "Quality", "Relevance", "Link Type", "Follow",
              "Competitors Linking", "Linked Competitors", "Accepts Guest Posts", "What To Do", "Pitch Idea",
              "Start Here", "Find Contact", "Contact Page", "Write For Us Page", "Emails", "Example Link",
              "Example Title", "Status", "Date Contacted", "Link Live (URL)", "Notes"]
HOW_TO = [
    ("How to use this sheet", ""),
    ("1", "Start with the Build it yourself tab: no outreach needed, most take 10-30 minutes each."),
    ("2", "Then Roundups and lists and Guest posts: e-mail the site, using the Pitch Idea column as the angle."),
    ("3", "Keep Status up to date: To do, Contacted, Follow-up sent, Live, Rejected. Add the live link URL when it is up."),
    ("4", "Score (0-100) = quality + relevance to your services + how many competitors have the link + dofollow + ease."),
    ("5", "Open the Example Link first: it shows exactly where the competitor is linked and what kind of page it is."),
    ("6", "Find Contact opens a Google search of the site for its write-for-us, sign-up or contact page."),
    ("", "Spam, link farms, scraped pages and low-value links (comments, bookmarks, Web 2.0) are left out on purpose."),
]


def outreach_excel(plan: pd.DataFrame, info: dict, contacts: pd.DataFrame = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    df = plan.copy()
    if contacts is not None and len(contacts):
        df = df.merge(contacts, on="Referring Domain", how="left")
    for c in SHEET_COLS:
        if c not in df.columns:
            df[c] = ""
    df["Status"] = "To do"
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("How to use")
    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 110
    ws.append([core._text_cell(ws, "Backlink action plan", font=Font(bold=True, size=14))])
    for k, v in info.items():
        ws.append([core._text_cell(ws, k, font=Font(bold=True)), str(v)])
    ws.append([])
    counts = df["Plan"].value_counts()
    for p in PLANS:
        if p in counts:
            ws.append([int(counts[p]), f"{p}: {PLAN_INFO[p][2]}"])
    ws.append([])
    for a, b in HOW_TO:
        ws.append([core._text_cell(ws, a, font=Font(bold=True)) if not a.isdigit() else a, b])
    for p in PLANS:
        part = df[df["Plan"] == p].reset_index(drop=True)
        if part.empty:
            continue
        part["#"] = range(1, len(part) + 1)
        core._plain_sheet(wb, p[:31], part[SHEET_COLS])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
