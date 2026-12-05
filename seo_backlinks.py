"""
SEO Audit Toolkit - backlink gap (engine for page_backlinks.py)

Reads Semrush backlink exports (CSV or Excel) for your site and 1 to 5 competitors, and:
  - grades every link High, Medium, Low or Spam, with the reasons in plain words
  - works out the type of every link (guest post, business listing, directory, forum, press release ...)
  - compares the sites by linking domain and finds the gap: domains that link to competitors but not to you
  - builds the Excel file, the Word report and a disavow file

Optional: Semrush "Referring domains" exports add the Authority Score of each whole linking domain (and its IP
and country), which makes the quality grades much more accurate. The backlinks export only has the score of the
one linking page, and Semrush gives most pages a score of 0.

Everything that decides a grade or a type is in the settings block below, so it can be tuned without touching
the code. Ahrefs backlink exports are read too (the columns are matched by name).
"""

import io
import ipaddress
import re
from datetime import date
from urllib.parse import urlsplit

import pandas as pd

import seo_core as core
import seo_report as report

# ==========================================================================
# Settings
# ==========================================================================
MAX_COMPETITORS = 5
MAX_FILES = 14                 # backlink files plus referring domain files
MAX_LINKS_PER_DOMAIN = 3       # links kept per linking domain and site (exports without "1 link per domain")
MAX_SHEET_ROWS = 150_000       # rows in the All links sheet (Google Sheets opens files up to 10 million cells)

# Quality grade from the score out of 100
HIGH_FROM, MEDIUM_FROM = 70, 45

# Points for authority (Semrush Authority Score). The domain score is used when it is known, else the page score.
DOMAIN_AS_POINTS = [(50, 50), (40, 44), (30, 36), (20, 26), (10, 14), (0, 0)]
PAGE_AS_POINTS = [(30, 50), (20, 40), (10, 28), (5, 16), (1, 8), (0, 0)]
LOW_DOMAIN_AS = 10             # a domain scoring below this is never better than Low

# Points for the link itself
FOLLOW_POINTS = {"dofollow": 20, "nofollow": 6, "ugc": 5, "sponsored": 3}
PLACEMENT_POINTS = {"Text": 15, "Image": 10, "Form": 0, "Frame": 0}
SITEWIDE_PENALTY = 10
OUTBOUND_POINTS = [(25, 15), (100, 10), (300, 5), (999, 0)]   # external links on the linking page -> points
LINK_FARM_LINKS = 1000         # a page with this many external links is a link farm (unless the domain is strong)
STRONG_DOMAIN_AS = 30          # ... strong enough to be a real list page (a big directory, Wikipedia list)
SHARED_IP_DOMAINS = 5          # this many linking domains on one IP (outside big CDNs) is a possible network

# Cheap new top-level domains that most link farms use (a weak signal on its own: real sites use them too)
CHEAP_TLDS = {
    "shop", "site", "website", "space", "online", "store", "xyz", "top", "icu", "click", "link", "buzz", "rest",
    "fun", "monster", "cyou", "sbs", "cfd", "bond", "tk", "ml", "ga", "cf", "gq", "pw", "loan", "win", "bid",
    "work", "quest", "beauty", "hair", "makeup", "skin", "autos", "boats", "yachts", "homes", "motorcycles",
    "lol", "mom", "pics", "today", "bar", "cam", "date", "download", "racing", "review", "stream", "trade",
    "webcam", "men", "party", "science", "cricket", "faith", "accountant", "kim", "gdn", "ooo", "best", "uno",
}

# Words in a linking domain name that point to an SEO link network
SEO_HOST_WORDS = re.compile(
    r"backlink|linkbuild|link-build|seolink|seo-link|dapa|da-pa|pagerank|rankcheck|rank-check|serprank|"
    r"traffic(?:check|bot|blast|boost|data|gen)|buy(?:traffic|links|backlinks|webs)|freetraffic|websitevisitor|"
    r"sitevisit|seochecker|seo-?tools?\b|seo-?rank|seo-?boost|linkfarm|linkseo|seolinks|domainauthority|"
    r"(?:^|[.-])seo[0-9-]|[0-9]-seo|pbn", re.I)

# Titles of pages that sell links or are part of a link network
LINK_SELLING_TITLE = re.compile(
    r"(high quality|premium|powerful|authority|dofollow|cheap|buy|seo)\s+(dofollow\s+)?(backlinks?|links?|pbn)|"
    r"\b(backlinks?|link building)\s+(services?|experts?|packages?|solutions?|agency|company|for websites)|"
    r"\bpbn\b|\bguest post(ing)? services?\b|\bbuy (backlinks|guest posts?|links)\b|\bseo links?\b|"
    r"\bda\s*/?\s*pa\b|\blink ?farm\b|- page [0-9,]{3,}\b|dark ?side links|\bseo cartel\b|"
    r"\bboost your (google )?rank|\bguest post on\b|\bsponsored post on\b|aged domains|\bseo resource\b|guaranteed seo|link placements?", re.I)

# Gambling, adult and pharma words (typical of hacked or spam pages)
SPAM_WORDS = re.compile(
    r"\b(casino|gambling|sportsbook|slot gacor|slot online|situs slot|judi|togel|poker online|bandar|"
    r"viagra|cialis|levitra|kamagra|porn|xxx|escort|hentai|nude|onlyfans leak|payday loans?|"
    r"replica watches|essay writing service)\b", re.I)

# Auto-generated stats pages (site worth, traffic estimate, whois, "sites like", "top websites page 740")
STATS_HOSTS = re.compile(
    r"worth|statshow|websiteoutlook|siteprice|hypestat|site-?analy[sz]er|domainstats|siteinfo|sitelike|"
    r"similarsites?|sitesimilar|whois|ipaddress|websiteinformer|webstatsdomain|seositecheckup|"
    r"site-?stats|webrate|valuation|sur\.ly|domaintyper|robtex|bigwww|websitelabs|checkwebsite|"
    r"keywordspace|trafficestimate|chrome-stats|akii\.com|rankglobal|domain\.glass|siteindices|"
    r"aitoolbook|website-?review|webpagetest|builtwith|wappalyzer", re.I)
STATS_TITLE = re.compile(
    r"\bis worth\b|website worth|site worth|traffic (estimate|and value)|\bwhois\b|similar sites|sites like\b|"
    r"\balternatives? (to|-)\b.*\b(sites?|websites?)\b|few of top websites|page no\.? ?\d{2,}|"
    r"\bseo (report|analysis|audit) (for|of)\b|visibility score|\bstats, downloads\b|domain (info|overview)|"
    r"website (review|analysis|information)\b", re.I)

# --------------------------------------------------------------------------
# Link types: domains known to be a certain type (matched on the linking domain or its end)
# --------------------------------------------------------------------------
SOCIAL = {
    "facebook.com", "fb.com", "linkedin.com", "twitter.com", "x.com", "instagram.com", "pinterest.com",
    "youtube.com", "youtu.be", "tiktok.com", "threads.net", "behance.net", "dribbble.com", "vk.com", "flickr.com",
    "soundcloud.com", "about.me", "linktr.ee", "gravatar.com", "bsky.app", "mastodon.social", "t.me", "telegram.me",
    "snapchat.com", "vimeo.com", "dailymotion.com", "twitch.tv", "deviantart.com", "500px.com", "ok.ru", "weibo.com",
    "xing.com", "patreon.com", "ko-fi.com", "buymeacoffee.com", "imgur.com", "unsplash.com", "pexels.com",
    "giphy.com", "spotify.com", "anchor.fm", "podbean.com", "lnk.bio", "bio.link", "beacons.ai", "carrd.co",
}
BUSINESS = {
    "crunchbase.com", "glassdoor.com", "glassdoor.co.in", "glassdoor.co.uk", "glassdoor.ie", "glassdoor.ca",
    "indeed.com", "clutch.co", "goodfirms.co", "designrush.com", "g2.com", "capterra.com", "getapp.com",
    "softwareadvice.com", "trustpilot.com", "trustradius.com", "yelp.com", "yellowpages.com", "yell.com",
    "manta.com", "bbb.org", "justdial.com", "sulekha.com", "indiamart.com", "tradeindia.com", "zoominfo.com",
    "rocketreach.co", "getlatka.com", "owler.com", "dnb.com", "cbinsights.com", "tracxn.com", "pitchbook.com",
    "f6s.com", "wellfound.com", "angel.co", "producthunt.com", "foursquare.com", "hotfrog.com", "brownbook.net",
    "cylex.net", "cylex.com", "tupalo.com", "superpages.com", "chamberofcommerce.com", "yocale.com", "kompass.com",
    "europages.com", "alignable.com", "topdevelopers.co", "topappfirms.co", "techbehemoths.com", "sortlist.com",
    "upcity.com", "expertise.com", "themanifest.com", "selectedfirms.co", "softwareworld.co", "sitejabber.com",
    "mouthshut.com", "ambitionbox.com", "naukri.com", "partnerbase.com", "appexchange.salesforce.com",
    "goodfirms.com", "itfirms.co", "topsoftwarecompanies.co", "mobileappdaily.com", "extract.co", "featuredcustomers.com",
    "apollo.io", "signalhire.com", "leadiq.com", "contactout.com", "lusha.com", "comparably.com", "kununu.com",
    "bizapedia.com", "opencorporates.com", "zaubacorp.com", "tofler.in", "companieshouse.gov.uk", "bloomberg.com",
    "craft.co", "golden.com", "slintel.com", "6sense.com", "datanyze.com", "ensun.io", "seedtable.com",
    "builtin.com", "dealroom.co", "startupranking.com", "provenexpert.com", "birdeye.com", "yably.com",
    "showmelocal.com", "merchantcircle.com", "ezlocal.com", "n49.com", "storeboard.com", "find-us-here.com",
    "citysquares.com", "local.com", "mapquest.com", "bingplaces.com", "apple.com", "waze.com", "here.com",
    "2findlocal.com", "iglobal.co", "yalwa.com", "fyple.com", "cybo.com", "infobel.com", "enrollbusiness.com",
    "hub.biz", "tuugo.com", "elocal.com", "spoke.com", "procurement.gov", "thomasnet.com", "made-in-china.com",
    "alibaba.com", "exportersindia.com", "asklaila.com", "grotal.com", "clickindia.com", "quikr.com",
    "aboutus.com", "goodreads.com",
}
PRESS = {
    "prnewswire.com", "businesswire.com", "einpresswire.com", "globenewswire.com", "openpr.com", "prlog.org",
    "newswire.com", "accesswire.com", "issuewire.com", "pr.com", "24-7pressrelease.com", "etradewire.com",
    "prfree.org", "pressreleasepoint.com", "prurgent.com", "prweb.com", "einnews.com", "newsfilecorp.com",
    "pressat.co.uk", "releasewire.com", "przoom.com", "free-press-release.com", "prdistribution.com",
    "realwire.com", "newswiretoday.com", "pr-inside.com", "presswire.com", "1888pressrelease.com",
    "marketersmedia.com", "barchart.com", "digitaljournal.com", "abnewswire.com", "indianprwire.com",
}
NEWS = {
    "forbes.com", "entrepreneur.com", "inc.com", "techcrunch.com", "theverge.com", "wired.com", "reuters.com",
    "cnbc.com", "nytimes.com", "theguardian.com", "bbc.com", "bbc.co.uk", "hindustantimes.com",
    "timesofindia.indiatimes.com", "economictimes.indiatimes.com", "indiatimes.com", "livemint.com", "ndtv.com",
    "thehindu.com", "indianexpress.com", "yourstory.com", "inc42.com", "zdnet.com", "cio.com", "techradar.com",
    "venturebeat.com", "businessinsider.com", "fastcompany.com", "fortune.com", "cnn.com", "usatoday.com",
    "washingtonpost.com", "wsj.com", "ft.com", "huffpost.com", "mashable.com", "engadget.com", "techtarget.com",
    "informationweek.com", "computerweekly.com", "itpro.com", "cio.economictimes.indiatimes.com", "business-standard.com",
    "moneycontrol.com", "deccanherald.com", "news18.com", "firstpost.com", "thenextweb.com", "techrepublic.com",
    "infoworld.com", "networkworld.com", "computerworld.com", "insurancejournal.com", "medium.com/@",
    "forbesindia.com", "forbesjapan.com", "smh.com.au", "abc.net.au", "independent.co.uk", "telegraph.co.uk",
    "dailymail.co.uk", "latimes.com", "nbcnews.com", "abcnews.go.com", "foxbusiness.com", "marketwatch.com",
    "yahoo.com", "msn.com", "news.google.com", "apnews.com", "axios.com", "politico.com", "time.com",
}
WIKI_HOSTS = {"wikipedia.org", "wikimedia.org", "wikidata.org", "wikihow.com", "fandom.com", "wikia.com"}
DOCS = {
    "slideshare.net", "issuu.com", "scribd.com", "pdfcoffee.com", "docplayer.net", "academia.edu", "yumpu.com",
    "calameo.com", "speakerdeck.com", "fliphtml5.com", "anyflip.com", "edocr.com", "sway.office.com",
    "docs.google.com", "drive.google.com", "sites.google.com", "researchgate.net", "dokumen.pub", "pdfslide.net",
    "vdocuments.mx", "dokumen.tips", "studocu.com", "coursehero.com", "zenodo.org", "figshare.com", "ssrn.com",
    "prezi.com", "canva.com", "gamma.app", "notion.site", "gitbook.io", "padlet.com", "pearltrees.com",
}
CODE = {"github.com", "gitlab.com", "bitbucket.org", "sourceforge.net", "codepen.io", "replit.com", "npmjs.com",
        "pypi.org", "huggingface.co", "kaggle.com", "jsfiddle.net", "glitch.com", "observablehq.com"}
APPS = {"play.google.com", "apps.apple.com", "aptoide.com", "apkpure.com", "apkmirror.com", "uptodown.com",
        "softonic.com", "chrome.google.com", "chromewebstore.google.com", "microsoft.com", "alternativeto.net",
        "saashub.com", "softpedia.com", "filehippo.com", "macupdate.com", "appbrain.com"}
BOOKMARKS = {"diigo.com", "scoop.it", "mix.com", "folkd.com", "bizsugar.com", "getpocket.com", "instapaper.com",
             "saidit.net", "slashdot.org", "digg.com", "flipboard.com", "plurk.com", "bibsonomy.org",
             "list.ly", "papaly.com", "raindrop.io", "start.me", "symbaloo.com", "wakelet.com", "historicaltech.com"}
FORUMS = {"reddit.com", "quora.com", "stackexchange.com", "stackoverflow.com", "superuser.com", "serverfault.com",
          "askubuntu.com", "groups.google.com", "discord.com", "producthunt.com/discussions", "indiehackers.com",
          "news.ycombinator.com", "ycombinator.com", "warriorforum.com", "blackhatworld.com", "digitalpoint.com",
          "answers.microsoft.com", "spiceworks.com", "experts-exchange.com", "tripadvisor.com", "v2ex.com",
          "ecency.com", "hive.blog", "peakd.com", "steemit.com", "lemmy.world", "kbin.social", "dev.to"}
SEARCH = {"search.yahoo.com", "bing.com", "duckduckgo.com", "yandex.com", "yandex.ru", "baidu.com", "ask.com",
          "aol.com", "ecosia.org", "startpage.com", "google.com", "search.brave.com", "naver.com"}
# Open article sites where anyone can publish (article directories and open blogging platforms)
ARTICLE_SITES = {
    "writeupcafe.com", "sooperarticles.com", "articlebiz.com", "ezinearticles.com", "articlesfactory.com",
    "apsense.com", "zupyak.com", "vocal.media", "differ.blog", "postr.blog", "atoallinks.com", "techwebspace.com",
    "sociomix.com", "selfgrowth.com", "articlescad.com", "articlewipe.com", "abilogic.com", "theomnibuzz.com",
    "dailystorypro.com", "peerlist.io", "hubpages.com", "newsbreak.com", "articlesmaker.com", "articlerich.com",
    "articletrunk.com", "articlealley.com", "goarticles.com", "isnare.com", "amazines.com", "storeboard.com",
    "bloglovin.com", "evernote.com", "uberant.com", "theamberpost.com", "blogsmith.com", "justpaste.it",
    "pastelink.net", "telegra.ph", "rentry.co", "write.as", "dibiz.com", "linkedin.com/pulse", "blogger.com",
    "minds.com", "bloggerspassion.com", "allventurehub.com", "itechepic.com", "postingtree.com", "bresdel.com",
    "tumblr.com", "blogspot.com", "wordpress.com", "weebly.com", "wixsite.com", "substack.com", "hashnode.dev",
    "hashnode.com", "medium.com", "site123.me", "jimdosite.com", "webflow.io", "netlify.app", "github.io",
    "vercel.app", "bcz.com", "over-blog.com", "livejournal.com", "typepad.com", "strikingly.com",
    "mystrikingly.com", "pages.dev", "herokuapp.com", "firebaseapp.com", "web.app", "glitch.me", "tripod.com",
    "angelfire.com", "ucoz.com", "ucoz.ru", "blog.jp", "ameblo.jp", "seesaa.net", "fc2.com", "naver.com/blog",
    "edublogs.org", "wikidot.com", "beeplog.com", "blogkoo.com", "ampblogs.com", "bloggerchest.com", "blogzet.com",
    "onesmablog.com", "blogsuperapp.com", "blogdiloz.com", "dsiblogger.com", "bloggazza.com", "affiliatblogger.com",
    "atualblog.com", "theobloggers.com", "ezblogz.com", "blogofoto.com", "mybuzzblog.com", "jaiblogs.com",
    "loginblogin.com", "blogpixi.com", "blogminds.com", "blogocial.com", "bloggactif.com", "blogrenanda.com",
    "ziblog.ru", "diowebhost.com", "yomoblog.com", "free-blogz.com", "blogprodesign.com", "thelateblog.com",
    "blogars.com", "blog5.net", "anime-blogs.com", "blogitright.com", "aioblogs.com", "goabroadblog.com",
    "suomiblog.com", "bloguetechno.com", "spintheblog.com", "worldblogged.com", "imblogs.net", "blogchaat.com",
    "pointblog.net", "blogerus.com", "blogripley.com", "bloggin-ads.com", "liberty-blog.com", "csublogs.com",
    "techionblog.com", "laowaiblog.com", "blogdon.net", "blog-a-story.com", "newbigblog.com", "blogspothub.com",
}
# Hosting and blog platforms where every sub-domain is a separate site (user.blogspot.com is one site)
PLATFORMS = {
    "blogspot.com", "wordpress.com", "weebly.com", "wixsite.com", "tumblr.com", "substack.com", "hashnode.dev",
    "github.io", "netlify.app", "vercel.app", "pages.dev", "webflow.io", "site123.me", "jimdosite.com",
    "jimdofree.com", "over-blog.com", "livejournal.com", "typepad.com", "mystrikingly.com", "strikingly.com",
    "herokuapp.com", "firebaseapp.com", "web.app", "glitch.me", "tripod.com", "angelfire.com", "ucoz.com",
    "ucoz.ru", "bcz.com", "blog.jp", "fc2.com", "seesaa.net", "edublogs.org", "wikidot.com", "notion.site",
    "gitbook.io", "medium.com", "squarespace.com", "carrd.co", "beeplog.com", "blogkoo.com", "ampblogs.com",
    "bloggerchest.com", "blogzet.com", "onesmablog.com", "blogsuperapp.com", "blogdiloz.com", "dsiblogger.com",
    "bloggazza.com", "affiliatblogger.com", "atualblog.com", "theobloggers.com", "ezblogz.com", "blogofoto.com",
    "mybuzzblog.com", "jaiblogs.com", "loginblogin.com", "blogpixi.com", "blogminds.com", "blogocial.com",
    "bloggactif.com", "blogrenanda.com", "ziblog.ru", "diowebhost.com", "yomoblog.com", "free-blogz.com",
    "blogprodesign.com", "thelateblog.com", "blogars.com", "blog5.net", "anime-blogs.com", "blogitright.com",
    "aioblogs.com", "goabroadblog.com", "suomiblog.com", "bloguetechno.com", "spintheblog.com", "worldblogged.com",
    "imblogs.net", "blogchaat.com", "pointblog.net", "blogerus.com", "blogripley.com", "bloggin-ads.com",
    "liberty-blog.com", "csublogs.com", "techionblog.com", "laowaiblog.com", "blogdon.net", "blog-a-story.com",
    "newbigblog.com", "blogspothub.com", "zohosites.com", "zohosites.in", "yolasite.com", "webnode.com",
    "simdif.com", "sitey.me", "godaddysites.com", "square.site", "ueniweb.com", "mozello.com", "estranky.cz",
    "hostingersite.com", "somee.com", "000webhostapp.com", "infinityfreeapp.com", "epizy.com", "rf.gd",
    "great-site.net", "free.nf", "wuaze.com", "byethost.com", "unaux.com", "rf.gd", "onrender.com", "fly.dev",
    "repl.co", "surge.sh", "neocities.org", "wixstudio.io", "framer.website", "framer.app", "durable.co",
    # CentralNic and similar names sold as separate sites (anything.uk.com is its own site)
    "uk.com", "us.com", "eu.com", "it.com", "de.com", "gb.net", "uk.net", "jpn.com", "cn.com", "ru.com", "sa.com",
    "za.com", "br.com", "in.net", "co.com", "us.org", "gr.com", "hu.net", "se.net", "mex.com", "ae.org",
}
# Pages anyone can make (profiles, free blogs, open article sites, forums, comments): never better than Medium
USER_MADE = {"Profile link", "Social profile", "Article site / Web 2.0", "Forum / Q&A", "Blog comment",
             "Social bookmarking", "Document sharing", "Code repository"}
SECOND_LEVEL = {"co", "com", "net", "org", "gov", "edu", "ac", "or", "ne", "go", "gob", "gouv", "mil", "nic",
                "res", "sch", "ltd", "plc", "nhs", "police", "info", "biz", "firm", "gen", "ind", "nom", "web"}

# Big CDN and shared hosting ranges: many unrelated sites share these IPs, so they never count as a network
CDN_RANGES = [ipaddress.ip_network(n) for n in (
    "104.16.0.0/12", "172.64.0.0/13", "162.158.0.0/15", "188.114.96.0/20", "198.41.128.0/17", "141.101.64.0/18",
    "190.93.240.0/20", "108.162.192.0/18", "131.0.72.0/22", "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22",
    "103.31.4.0/22", "197.234.240.0/22", "199.27.128.0/21", "13.32.0.0/15", "13.224.0.0/14", "18.64.0.0/14",
    "52.84.0.0/15", "54.230.0.0/16", "99.84.0.0/16", "143.204.0.0/16", "151.101.0.0/16", "199.232.0.0/16",
    "23.235.32.0/20", "185.199.108.0/22", "75.2.0.0/16", "99.83.128.0/17", "76.76.21.0/24", "192.0.78.0/23",
    "198.185.159.0/24", "198.49.23.0/24", "216.239.32.0/19", "34.0.0.0/9", "35.184.0.0/13",
)]

# What to do about a missing link of each type, and how easy it is to get (0-10, used in the priority)
TYPE_INFO = {
    "Business listing / profile": (9, "Create or claim your company profile on this platform and fill it in completely."),
    "Directory": (7, "Submit your site if the directory is edited and relevant to your business; skip the rest."),
    "Social profile": (8, "Set up or complete your brand profile and link it to your site."),
    "Profile link": (6, "Create a profile on this community only if you will take part in it."),
    "Listicle / roundup": (5, "Ask to be included in this list, with proof you belong (reviews, awards, case studies)."),
    "Guest post / article": (4, "Pitch a guest article to this site (find its 'write for us' page or the editor)."),
    "Article site / Web 2.0": (6, "Low priority: open article sites and free blogs carry little weight. Use only "
                                  "to share content, never for many links."),
    "Press release": (6, "Include this site in your next press release distribution."),
    "News / media": (2, "Pitch a story, an expert comment or your own data to this publication (digital PR)."),
    "Forum / Q&A": (5, "Answer relevant questions helpfully; link only where it really helps the reader."),
    "Blog comment": (3, "Skip: comment links are nofollow or UGC and carry little weight."),
    "Document sharing": (7, "Upload a useful PDF, slide deck or report that links back to your site."),
    "Social bookmarking": (8, "Low priority: bookmarking links carry little weight."),
    "Edu / Gov": (2, "Look for a resource, scholarship, research or partnership page that genuinely fits."),
    "Wiki": (2, "Only where your page is a genuine, citable source. Never add self-promotional links."),
    "Code repository": (5, "Contribute to, or ask to be listed in, relevant open-source and 'awesome' lists."),
    "App store / software listing": (7, "List your app or software here if you have one."),
    "Homepage / partner link": (3, "A partner, client or sister-company link: see if you have a similar relationship."),
    "Image link": (4, "Offer images, infographics or logos that the site can use with a credit link."),
    "Brand-name domain": (0, "Check who owns it: your own domain (redirect it to your site), a reseller, a squatter "
                             "or another company with the same name."),
    "Short link": (0, "Skip: a short link someone made, not a link from a real page."),
    "Search or scraper page": (0, "Skip: a scraped or search results page, with no value."),
    "Auto-generated stats page": (0, "Skip: an automatic 'site worth' or stats page, with no value."),
    "Link farm / SEO spam": (0, "Skip: part of a link network. Never try to get these links."),
    "Other": (4, "Open the example link to decide."),
}
TYPES = list(TYPE_INFO)
QUALITIES = ["High", "Medium", "Low", "Spam"]
QUALITY_COLORS = {"High": "#0ca30c", "Medium": "#4f6bed", "Low": "#fab219", "Spam": "#d03b3b"}
QUALITY_RANK = {"High": 3, "Medium": 2, "Low": 1, "Spam": 0}

# Columns of a backlinks export, matched by name (Semrush first, then Ahrefs and others)
COLUMNS = {
    "source": ["source url", "referring page url", "referring page", "url from", "source page", "from url", "linking page"],
    "target": ["target url", "url to", "target", "link url", "to url", "destination url"],
    "title": ["source title", "referring page title", "page title", "title"],
    "anchor": ["anchor", "anchor text", "anchor and target url"],
    "page_as": ["page ascore", "page authority score", "page authority", "ur", "url rating", "page as"],
    "domain_as": ["domain ascore", "domain authority score", "domain rating", "dr", "domain authority", "domain as",
                  "authority score"],
    "external": ["external links", "outbound links", "linked domains", "external links count"],
    "internal": ["internal links"],
    "nofollow": ["nofollow", "no follow"],
    "sponsored": ["sponsored"],
    "ugc": ["ugc"],
    "text": ["text"],
    "frame": ["frame"],
    "form": ["form"],
    "image": ["image"],
    "sitewide": ["sitewide", "site wide"],
    "first_seen": ["first seen", "first_seen", "found date"],
    "last_seen": ["last seen", "last_seen", "last check", "last visited"],
    "new": ["new link", "new"],
    "lost": ["lost link", "lost", "lost status"],
    "link_type": ["type", "link type"],
}
DOMAIN_COLUMNS = {
    "domain": ["domain", "root domain", "referring domain", "referring domains"],
    "domain_as": ["domain ascore", "domain authority score", "authority score", "domain rating", "dr", "ascore"],
    "ip": ["ip", "ip address"],
    "country": ["country"],
    "links": ["backlinks", "links", "links to target"],
    "category": ["category", "categories"],
}
TRUE = {"true", "1", "yes", "y", "x", "nofollow", "ugc", "sponsored", "lost", "removed", "broken"}


# ==========================================================================
# Domains
# ==========================================================================
def host_of(url: str) -> str:
    try:
        h = (urlsplit(str(url).strip()).hostname or "").lower().strip(".")
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h


def root_domain(host: str) -> str:
    """The site a host belongs to: blog.example.co.uk -> example.co.uk, but user.blogspot.com stays as it is."""
    host = (host or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    for n in (3, 2):  # sub-domains of blog and hosting platforms are separate sites
        if len(parts) > n and ".".join(parts[-n:]) in PLATFORMS:
            return ".".join(parts[-(n + 1):])
    if "blogspot" in parts[:-1]:  # blogspot.co.uk, blogspot.in ...
        i = parts.index("blogspot")
        return ".".join(parts[max(i - 1, 0):])
    keep = 3 if (len(parts[-1]) == 2 and parts[-2] in SECOND_LEVEL) else 2
    return ".".join(parts[-keep:])


def _domain_in(host: str, path: str, known: set) -> bool:
    """True when the host (or one of its parent domains, or host + path start) is in the set."""
    parts = host.split(".")
    for i in range(len(parts) - 1):
        d = ".".join(parts[i:])
        if d in known:
            return True
    hp = host + path
    return any("/" in k and hp.startswith(k) for k in known)


def _brand_part(domain: str) -> str:
    return root_domain(domain).split(".")[0].replace("-", "")


GENERIC_WORDS = {"website", "visit", "here", "click", "home", "page", "link", "site", "official", "read", "more",
                 "source", "view", "learn", "https", "http", "www", "group", "solutions", "services", "global",
                 "tech", "digital", "online", "india", "company", "inc", "ltd"}


def brand_keys(site: str, anchors: pd.Series) -> set:
    """The words a site's brand is written with: its domain name (examplebrand) and the brand word most used in
    anchors that is part of the domain name (example)."""
    part = _brand_part(site)
    keys = {part} if len(part) >= 4 else set()
    words = anchors.astype(str).str.lower().str.findall(r"[a-z0-9]{4,}").explode().dropna()
    words = words[words.map(lambda w: part.startswith(w) and w not in GENERIC_WORDS)]
    counts = words.value_counts()
    counts = counts[(counts >= 3) & (counts.index.str.len() >= 5)]
    keys.update(list(counts.index[:2]))
    return keys


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


# ==========================================================================
# Reading the files
# ==========================================================================
def _norm_col(c) -> str:
    return re.sub(r"[\s_]+", " ", str(c)).strip().lower()


def _match(columns: list, wanted: dict) -> dict:
    found = {}
    normed = {_norm_col(c): c for c in columns}
    for key, names in wanted.items():
        for n in names:
            if n in normed:
                found[key] = normed[n]
                break
    return found


def _read_table(name: str, raw: bytes) -> pd.DataFrame:
    """A CSV (comma, semicolon or tab; UTF-8 or UTF-16) or Excel file as text, with its header row found."""
    lower = (name or "").lower()
    if raw[:2] == b"PK" or lower.endswith((".xlsx", ".xls")):
        table = pd.read_excel(io.BytesIO(raw), header=None, dtype=str)
    else:
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text = raw.decode("utf-16")
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("latin-1")
        first = text.split("\n", 1)[0]
        sep = max([",", ";", "\t"], key=first.count)
        table = pd.read_csv(io.StringIO(text), header=None, dtype=str, sep=sep, keep_default_na=False,
                            on_bad_lines="skip", engine="python")
    table = table.fillna("")
    # the header is the first of the first ten rows that names a source URL or a domain column
    known = {n for names in list(COLUMNS.values()) + list(DOMAIN_COLUMNS.values()) for n in names}
    for i in range(min(10, len(table))):
        cells = {_norm_col(v) for v in table.iloc[i].tolist()}
        if len(cells & known) >= 2:
            out = table.iloc[i + 1:].reset_index(drop=True)
            out.columns = [str(v).strip() or f"Column {j + 1}" for j, v in enumerate(table.iloc[i].tolist())]
            return out
    raise ValueError("no header row with backlink columns (Source url, Target url ...) was found")


def _flag(series: pd.Series) -> pd.Series:
    return series.astype(str).str.strip().str.lower().isin(TRUE)


def _num(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.astype(str).str.replace(",", "").str.strip(), errors="coerce")


def read_export(name: str, raw: bytes) -> dict:
    """Reads one export. Returns {kind: 'backlinks' | 'domains', site, table, rows, note}."""
    table = _read_table(name, raw)
    cols = _match(list(table.columns), COLUMNS)
    if "source" in cols and "target" in cols:
        return _read_backlinks(name, table, cols)
    dcols = _match(list(table.columns), DOMAIN_COLUMNS)
    if "domain" in dcols:
        return _read_domains(name, table, dcols)
    raise ValueError("this is not a backlinks or referring domains export (no Source url and Target url columns, "
                     "and no Domain column)")


def _read_backlinks(name: str, table: pd.DataFrame, cols: dict) -> dict:
    src = table[cols["source"]].astype(str).str.strip()
    keep = table[src.str.match(r"(?i)^https?://") & (table[cols["target"]].astype(str).str.strip() != "")]
    keep = keep.reset_index(drop=True)

    def kcol(key):
        return keep[cols[key]] if key in cols else pd.Series([""] * len(keep))

    df = pd.DataFrame({
        "Source URL": kcol("source").astype(str).str.strip(),
        "Target URL": kcol("target").astype(str).str.strip(),
        "Source Title": kcol("title").astype(str).map(core.clean),
        "Anchor": kcol("anchor").astype(str).map(core.clean),
    })
    df["Page AS"] = _num(kcol("page_as"))
    df["Domain AS (file)"] = _num(kcol("domain_as"))
    df["External Links"] = _num(kcol("external"))
    df["Internal Links"] = _num(kcol("internal"))
    ltype = kcol("link_type").astype(str).str.lower()
    df["Nofollow"] = _flag(kcol("nofollow")) | ltype.str.contains("nofollow")
    df["Sponsored"] = _flag(kcol("sponsored")) | ltype.str.contains("sponsored")
    df["UGC"] = _flag(kcol("ugc")) | ltype.str.contains("ugc")
    df["Image"] = _flag(kcol("image")) | ltype.str.contains("image")
    df["Frame"] = _flag(kcol("frame")) | ltype.str.contains("frame")
    df["Form"] = _flag(kcol("form")) | ltype.str.contains("form")
    df["Sitewide"] = _flag(kcol("sitewide"))
    df["First Seen"] = kcol("first_seen").astype(str).str[:10]
    df["Last Seen"] = kcol("last_seen").astype(str).str[:10]
    df["New"] = _flag(kcol("new"))
    df["Lost"] = _flag(kcol("lost"))
    df["Source Host"] = df["Source URL"].map(host_of)
    df["Referring Domain"] = df["Source Host"].map(root_domain)
    targets = df["Target URL"].map(host_of).map(root_domain)
    site = targets.value_counts().index[0] if len(targets) else ""
    note = ""
    other = int((targets != site).sum())
    if other:
        note = f"{other:,} links point to other domains than {site} (kept, counted for {site})."
    if not len(df):
        raise ValueError("the file has the backlink columns but no rows with a source URL")
    return {"kind": "backlinks", "site": site, "table": df, "rows": len(df), "note": note, "name": name}


def _read_domains(name: str, table: pd.DataFrame, cols: dict) -> dict:
    out = pd.DataFrame({"Domain": table[cols["domain"]].astype(str).str.strip().str.lower()})
    out["Domain"] = out["Domain"].map(lambda d: root_domain(host_of(d) if "://" in d else d.split("/")[0]))
    out["Domain AS"] = _num(table[cols["domain_as"]]) if "domain_as" in cols else float("nan")
    out["IP"] = table[cols["ip"]].astype(str).str.strip() if "ip" in cols else ""
    out["Country"] = table[cols["country"]].astype(str).str.strip() if "country" in cols else ""
    out["Category"] = table[cols["category"]].astype(str).str.strip() if "category" in cols else ""
    out = out[out["Domain"].str.contains(r"\.", regex=True)].reset_index(drop=True)
    if not len(out):
        raise ValueError("the file has a Domain column but no domains")
    note = "" if "domain_as" in cols else "No Authority Score column was found, so this file adds only IP and country."
    return {"kind": "domains", "site": "", "table": out, "rows": len(out), "note": note, "name": name}


def domain_lookup(domain_files: list) -> pd.DataFrame:
    """One row per linking domain from all referring domain files: the highest score, IP and country."""
    if not domain_files:
        return pd.DataFrame(columns=["Domain", "Domain AS", "IP", "Country", "Category"])
    allf = pd.concat([f["table"] for f in domain_files], ignore_index=True)
    allf = allf.sort_values("Domain AS", ascending=False, na_position="last")
    return allf.drop_duplicates("Domain").reset_index(drop=True)


# ==========================================================================
# Grading and typing every link
# ==========================================================================
def _points(value, table):
    for limit, pts in table:
        if value >= limit:
            return pts
    return 0


def _outbound_points(n):
    for limit, pts in OUTBOUND_POINTS:
        if n <= limit:
            return pts
    return 0


def _shared_ips(lookup: pd.DataFrame) -> dict:
    """IP -> number of linking domains on it (outside big CDNs), for IPs with SHARED_IP_DOMAINS or more."""
    if lookup.empty or not lookup["IP"].astype(bool).any():
        return {}
    counts = lookup[lookup["IP"].astype(bool)].groupby("IP")["Domain"].nunique()
    out = {}
    for ip, n in counts.items():
        if n < SHARED_IP_DOMAINS:
            continue
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if any(addr in net for net in CDN_RANGES):
            continue
        out[ip] = int(n)
    return out


def classify(df: pd.DataFrame, lookup: pd.DataFrame, own_domains: set, brands: set = None) -> pd.DataFrame:
    """Adds Quality, Quality Score, Why, Link Type, Type Reason, Follow, Placement and Authority columns."""
    look = lookup.set_index("Domain") if not lookup.empty else None
    shared = _shared_ips(lookup)
    brands = brands or {_brand_part(d) for d in own_domains if d}
    out = {k: [] for k in ["Follow", "Placement", "Domain AS", "Authority Used", "IP", "Country",
                           "Quality Score", "Quality", "Why", "Link Type", "Type Reason"]}
    cols = ["Referring Domain", "Source Host", "Source URL", "Source Title", "Anchor", "Page AS", "Domain AS (file)",
            "External Links", "Nofollow", "Sponsored", "UGC", "Image", "Frame", "Form", "Sitewide"]
    for (rd, host, url, title, anchor, page_as, dom_as, ext, nofollow, sponsored, ugc, image, frame, form,
         sitewide) in zip(*[df[c].tolist() for c in cols]):
        ip = country = ""
        if look is not None and rd in look.index:
            lrow = look.loc[rd]
            if pd.isna(dom_as) and pd.notna(lrow["Domain AS"]):
                dom_as = lrow["Domain AS"]
            ip, country = lrow["IP"], lrow["Country"]
        try:
            path = urlsplit(url).path or "/"
        except ValueError:
            path = "/"
        follow = "sponsored" if sponsored else "ugc" if ugc else "nofollow" if nofollow else "dofollow"
        placement = "Image" if image else "Frame" if frame else "Form" if form else "Text"
        ext_n = 0 if pd.isna(ext) else int(ext)
        tld = rd.rsplit(".", 1)[-1]

        # ---- signals
        strong, weak = [], []
        text_all = f"{host} {title} {anchor} {url}"
        is_stats = bool(STATS_HOSTS.search(host) or STATS_TITLE.search(title or ""))
        selling = bool(LINK_SELLING_TITLE.search(title or "") or LINK_SELLING_TITLE.search(anchor or ""))
        seo_host = bool(SEO_HOST_WORDS.search(host))
        known_as = dom_as if pd.notna(dom_as) else None
        strong_domain = known_as is not None and known_as >= STRONG_DOMAIN_AS or (pd.notna(page_as) and page_as >= STRONG_DOMAIN_AS)
        if SPAM_WORDS.search(text_all):
            strong.append("Gambling, adult or pharma words on the page")
        if selling:
            strong.append("The page sells links or SEO services (link network)")
        if ext_n >= LINK_FARM_LINKS and not strong_domain:
            strong.append(f"The page links out to {ext_n:,} sites (link farm)")
        elif ext_n >= LINK_FARM_LINKS:
            weak.append(f"The page links out to {ext_n:,} sites")
        if seo_host:
            (strong if (tld in CHEAP_TLDS or ext_n >= 300) else weak).append("SEO or link words in the domain name")
        if tld in CHEAP_TLDS:
            weak.append(f"Cheap .{tld} domain often used by link networks")
        if anchor and own_domains:
            alt = re.findall(r"\b([a-z0-9-]+\.(?:com|net|org|in|co|io|info))\b", anchor.lower())
            if any(root_domain(a) not in own_domains and any(b and b in a.replace("-", "") for b in brands)
                   for a in alt):
                strong.append("The anchor names look-alike domains of your brand (spam network)")
        if ip and ip in shared:
            weak.append(f"Shares an IP address with {shared[ip] - 1} other linking domains")
        if is_stats:
            weak.append("Auto-generated stats page")
        if not (title or "").strip():
            weak.append("The page has no title")
        hyphens, digits = rd.count("-"), sum(ch.isdigit() for ch in rd.split(".")[0])
        if hyphens >= 3 or digits >= 4:
            weak.append("Random-looking domain name")

        # ---- score
        pts, why = 0, []
        if known_as is not None:
            pts += _points(known_as, DOMAIN_AS_POINTS)
            auth = f"Domain AS {int(known_as)}"
        elif pd.notna(page_as) and page_as > 0:
            pts += _points(page_as, PAGE_AS_POINTS)
            auth = f"Page AS {int(page_as)}"
        else:
            auth = "Unknown (page AS 0)" if pd.notna(page_as) else "Unknown"
        pts += FOLLOW_POINTS[follow]
        pts += PLACEMENT_POINTS[placement]
        if sitewide:
            pts -= SITEWIDE_PENALTY
        pts += _outbound_points(ext_n)
        pts -= 10 * min(len(weak), 3)
        pts = max(0, min(100, pts))

        why.append(auth)
        why.append({"dofollow": "dofollow", "nofollow": "nofollow", "ugc": "UGC (user content)",
                    "sponsored": "sponsored (paid)"}[follow])
        if placement != "Text":
            why.append(f"{placement.lower()} link")
        if sitewide:
            why.append("sitewide")
        if pd.notna(ext):
            why.append(f"{ext_n:,} external links on the page")

        if strong or len(weak) >= 3 or (is_stats and (tld in CHEAP_TLDS or ext_n >= 300)):
            quality = "Spam"
        elif pts >= HIGH_FROM:
            quality = "High"
        elif pts >= MEDIUM_FROM:
            quality = "Medium"
        else:
            quality = "Low"
        if quality == "High" and follow != "dofollow":
            quality = "Medium"
            why.append("not High because the link is not dofollow")
        if quality in ("High", "Medium") and known_as is not None and known_as < LOW_DOMAIN_AS:
            quality = "Low"
            why.append(f"domain Authority Score under {LOW_DOMAIN_AS}")
        if quality in ("High", "Medium") and weak:
            quality = "Low" if quality == "Medium" else "Medium"
        reason = "; ".join(strong + weak + why)

        ltype, treason = link_type(rd, host, path, title or "", anchor or "", url, follow, placement, sitewide,
                                   ext_n, strong, is_stats, own_domains, brands)
        if ltype in ("Search or scraper page", "Short link") and quality != "Spam":
            quality = "Low"
        if ltype in USER_MADE and quality == "High":
            quality = "Medium"
            reason += "; not High because anyone can make this kind of page"
        for k, v in zip(out, [follow, placement, known_as, auth, ip, country, pts, quality, reason, ltype, treason]):
            out[k].append(v)
    res = df.copy()
    for k, v in out.items():
        res[k] = v
    return res


ARTICLE_PATH = re.compile(r"/(blog|blogs|news|article|articles|post|posts|story|stories|insights|resources|"
                          r"magazine|journal|guides?|learn|knowledge|tech|technology|business)/|/20[0-3]\d/", re.I)
SLUG = re.compile(r"/[a-z0-9]+(?:-[a-z0-9]+){3,}/?(?:\.html?|\.php)?$", re.I)
LISTICLE = re.compile(r"\b(top|best)\s+\d{1,3}\b|\b\d{1,3}\s+(best|top|leading|great)\b|^(top|best|leading)\b|"
                      r"\b(best|top|leading) [\w\s&,-]{2,40} (companies|agencies|firms|providers|vendors|tools|software|"
                      r"apps|platforms|services|consultants|partners|developers|websites|sites)\b|"
                      r"\b(alternatives|competitors) (to|of)\b|\bresources?\b|\buseful links\b|\blist of\b|"
                      r"\bmejores\b|\bmeilleur", re.I)
PROFILE_PATH = re.compile(r"/(user|users|member|members|profile|profiles|author|authors|u|people|account|"
                          r"accounts|participant|community/user)/|/@[\w.-]+/?$|/~[\w.-]+/?$|"
                          r"[?&](u|uid|user|userid|member)=", re.I)
PROFILE_TITLE = re.compile(r"\b(member profile|user profile|'s profile|profile -|- profile|profile \||"
                           r"public profile|about me)\b", re.I)
FORUM_PATH = re.compile(r"/(forum|forums|thread|threads|topic|topics|discussion|discussions|community|"
                        r"questions?|answers?|t|viewtopic\.php|showthread\.php|board|boards|qa)(/|$|\?)|"
                        r"viewtopic|showthread", re.I)
FORUM_HOST = re.compile(r"^(forum|forums|community|communities|discuss|discussion|answers|qa|ask|board)\.", re.I)
COMMENT = re.compile(r"#comment|comment-page-|/comments?/|replytocom|#respond|#reply", re.I)
DIRECTORY_HOST = re.compile(r"director(y|ies)|webdir|^linkz?\.|linksdir|linkdir|add-?url|submit-?(url|site)", re.I)
DIRECTORY_TITLE = re.compile(r"\bdirector(y|ies)\b|\bweb ?dir\b|\badd ?url\b|\bsubmit (your )?(url|site|link)\b", re.I)
BUSINESS_PATH = re.compile(r"/(company|companies|biz|listing|listings|vendor|vendors|provider|providers|agency|"
                           r"agencies|firm|firms|organization|organizations|employer|employers|org-profile|company-details|"
                           r"company-profile|company-visit|contractors|cmp|co)/[^/]+", re.I)
BUSINESS_TITLE = re.compile(r"company profile|company overview|company insights|business profile|reviews? (and|&) "
                            r"ratings|\bworking at\b|careers and jobs|\bjobs at\b|\bemployees\b|\bfunding\b|"
                            r"phone number|contact (details|info)|opening hours|\bfinancials\b|key executives|"
                            r"\bheadquarters\b|\blocated\b|tech stack|private limited|\bpvt\.? ltd|\binc\.?\s*[|-]", re.I)
SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "ow.ly", "buff.ly", "rebrand.ly", "cutt.ly", "is.gd", "shorturl.at",
              "rb.gy", "tiny.cc", "bl.ink", "s.id", "short.io", "lnkd.in", "goo.gl", "v.gd", "clck.ru", "u.to"}
PRESS_PATH = re.compile(r"press-?release|news-?release|/pr/|/newsroom/|/press/", re.I)
SEARCH_PATH = re.compile(r"/search|[?&](q|query|s|search|p)=", re.I)


def link_type(rd, host, path, title, anchor, url, follow, placement, sitewide, ext_n, strong, is_stats, own,
              brands=()) -> tuple:
    """(type, why) for one link. The first rule that matches wins."""
    tld = rd.rsplit(".", 1)[-1]
    labels = host.split(".")
    squashed_title = _squash(title)
    brand_named = any(b in squashed_title for b in brands)
    if strong:
        return "Link farm / SEO spam", strong[0]
    rd_part = _brand_part(rd)
    if rd not in own and any(len(b) >= 5 and b in rd_part for b in brands):
        return "Brand-name domain", "The linking domain contains your or a competitor's brand name"
    if is_stats:
        return "Auto-generated stats page", "Site worth, traffic or 'top websites' page made automatically"
    if tld in ("edu", "gov", "mil") or re.search(r"\.(edu|gov|ac|mil|gob|gouv|gc)\.[a-z]{2}$|\.gc\.ca$|\.ac\.[a-z]{2}$", host):
        return "Edu / Gov", "Education or government domain"
    if _domain_in(host, path, WIKI_HOSTS) or "wiki" in labels[0] or "/wiki/" in path:
        return "Wiki", "Wiki site"
    if _domain_in(host, path, SEARCH) and (SEARCH_PATH.search(url) or "search" in host or "images" in path):
        return "Search or scraper page", "Search results page"
    if host.startswith("search.") or "search results" in title.lower() or (
            re.search(r"[?&](q|query|search|s|keyword)=", url) and ("search" in title.lower() or "/search" in path)):
        return "Search or scraper page", "Search results page"
    if _domain_in(host, path, SHORTENERS):
        return "Short link", "URL shortener (someone shortened the address)"
    if _domain_in(host, path, SOCIAL):
        return "Social profile", f"Social network ({rd})"
    if _domain_in(host, path, BUSINESS):
        return "Business listing / profile", f"Business, review or company profile platform ({rd})"
    if _domain_in(host, path, PRESS) or PRESS_PATH.search(path):
        return "Press release", "Press release site or newsroom page"
    if _domain_in(host, path, NEWS) and not PROFILE_PATH.search(path):
        return "News / media", f"News or media site ({rd})"
    if _domain_in(host, path, APPS):
        return "App store / software listing", "App store or software download site"
    if _domain_in(host, path, CODE):
        return "Code repository", "Code hosting site"
    if _domain_in(host, path, DOCS) or path.lower().endswith((".pdf", ".ppt", ".pptx", ".doc", ".docx")):
        return "Document sharing", "Document, slide or PDF sharing"
    if _domain_in(host, path, BOOKMARKS) or "bookmark" in host:
        return "Social bookmarking", "Bookmarking or link sharing site"
    seg = path.strip("/")
    if PROFILE_PATH.search(path) or PROFILE_TITLE.search(title) or (
            seg and re.fullmatch(r"[A-Za-z0-9_]{4,30}", seg) and _squash(seg) == squashed_title
            and len(title.split()) >= 2):
        return "Profile link", "User profile page"
    if _domain_in(host, path, FORUMS) or FORUM_HOST.search(host) or (FORUM_PATH.search(path) and not ARTICLE_PATH.search(path)):
        return "Forum / Q&A", "Forum, community or Q&A page"
    if COMMENT.search(url) or (follow == "ugc" and ARTICLE_PATH.search(path)):
        return "Blog comment", "Comment on a blog post (UGC)"
    if _domain_in(host, path, ARTICLE_SITES):
        return "Article site / Web 2.0", f"Open article or free blog platform ({rd})"
    if tld == "directory" or DIRECTORY_HOST.search(rd) or "directory" in host or re.search(r"/director(y|ies)\b", path, re.I) or (
            DIRECTORY_TITLE.search(title) and (ext_n >= 50 or brand_named)):
        return "Directory", "Web or business directory"
    if (BUSINESS_PATH.search(path) and (brand_named or BUSINESS_TITLE.search(title))) or \
            (BUSINESS_TITLE.search(title) and brand_named):
        return "Business listing / profile", "Company or business listing page"
    if LISTICLE.search(title):
        return "Listicle / roundup", "'Top' or 'best' list, roundup or resource page"
    if path in ("", "/") or re.fullmatch(r"/(index\.(html?|php))?", path):
        if sitewide:
            return "Homepage / partner link", "Link on the homepage (sitewide)"
        return "Homepage / partner link", "Link on the site's homepage (partner, client or sister site)"
    if placement == "Image":
        return "Image link", "Image linking to the site"
    if ARTICLE_PATH.search(path) or SLUG.search(path) or len(title.split()) >= 6:
        if follow == "dofollow" and placement == "Text" and ext_n <= 40:
            return "Guest post / article", "Article page with a dofollow link in the text and few outbound links"
        return "Guest post / article", "Article or blog post page"
    if sitewide:
        return "Homepage / partner link", "Sitewide link (footer or sidebar)"
    return "Other", "No pattern matched"


# ==========================================================================
# The comparison
# ==========================================================================
def _best_links(df: pd.DataFrame) -> pd.DataFrame:
    """One row per referring domain: its best link (active first, then highest score)."""
    ranked = df.assign(_active=~df["Lost"], _q=df["Quality"].map(QUALITY_RANK))
    ranked = ranked.sort_values(["Referring Domain", "_active", "_q", "Quality Score"], ascending=[True, False, False, False])
    return ranked.drop_duplicates("Referring Domain").drop(columns=["_active", "_q"])


def analyse(files: list, yours: str, min_comps: int = 2, count_lost: bool = False) -> dict:
    """files = read_export() results. yours = your domain ('' to compare competitors only)."""
    link_files = [f for f in files if f["kind"] == "backlinks"]
    domain_files = [f for f in files if f["kind"] == "domains"]
    lookup = domain_lookup(domain_files)
    # one entry per site (two files for the same site are joined)
    by_site = {}
    for f in link_files:
        by_site.setdefault(f["site"], []).append(f["table"])
    sites = list(by_site)
    if yours and yours in sites:
        sites = [yours] + [s for s in sites if s != yours]
    else:
        yours = ""
    comps = [s for s in sites if s != yours]
    own = set(sites)

    tables, trimmed = {}, {}
    for s in sites:
        t = pd.concat(by_site[s], ignore_index=True).drop_duplicates(["Source URL", "Target URL", "Anchor"])
        before = len(t)
        if before > 2 * t["Referring Domain"].nunique():
            # an export with every backlink (not 1 link per domain): keep the best few links of each linking domain
            t = t.assign(_pas=t["Page AS"].fillna(0)).sort_values(["Lost", "Nofollow", "_pas"],
                                                                 ascending=[True, True, False])
            t = t.groupby("Referring Domain", sort=False).head(MAX_LINKS_PER_DOMAIN).drop(columns="_pas").sort_index()
            trimmed[s] = (before, len(t))
        tables[s] = t
    brands = set().union(*[brand_keys(s, tables[s]["Anchor"]) for s in sites]) if sites else set()
    links = []
    for s in sites:
        t = tables[s]
        t = t[~t["Referring Domain"].isin(own | {s})]  # links between the compared sites are not backlinks to count
        t = classify(t, lookup, own, brands)
        t.insert(0, "Site", s)
        t.insert(1, "Role", "Your site" if s == yours else "Competitor")
        links.append(t)
    links = pd.concat(links, ignore_index=True) if links else pd.DataFrame()

    best = {s: _best_links(links[links["Site"] == s]) for s in sites}
    min_comps = max(1, min(min_comps, len(comps) or 1))
    gap = _gap_table(best, sites, yours, comps, min_comps, count_lost)
    return {
        "sites": sites, "yours": yours, "competitors": comps, "links": links, "best": best, "gap": gap,
        "overview": _overview(best, links, sites, yours), "types": _type_table(best, sites, gap),
        "top_pages": _top_pages(links, comps), "min_comps": min_comps, "count_lost": count_lost,
        "brands": sorted(brands), "trimmed": trimmed, "has_domain_as": bool(len(lookup)) and lookup["Domain AS"].notna().any(),
        "domain_files": len(domain_files), "files": [(f["name"], f["kind"], f["site"], f["rows"], f["note"]) for f in files],
    }


def _status(row) -> str:
    if row is None:
        return ""
    if row["Lost"]:
        return "Lost"
    return "Yes" if row["Follow"] == "dofollow" else f"Yes ({row['Follow']})"


def _gap_table(best: dict, sites: list, yours: str, comps: list, min_comps: int, count_lost: bool) -> pd.DataFrame:
    index = {s: best[s].set_index("Referring Domain") for s in sites}
    domains = sorted(set().union(*[set(index[s].index) for s in sites])) if sites else []
    rows = []
    n_comp = max(len(comps), 1)
    for d in domains:
        have = {}
        for s in sites:
            if d in index[s].index:
                have[s] = index[s].loc[d]
        active = {s: r for s, r in have.items() if count_lost or not r["Lost"]}
        comp_rows = [have[s] for s in comps if s in active]
        n = len(comp_rows)
        you_row = have.get(yours) if yours else None
        you_active = yours in active
        if yours and you_active:
            category = "Shared" if n else "Only you"
        elif yours and you_row is not None and n:
            category = "Win back (you lost it)"
        elif n >= min_comps:
            category = "Gap"
        elif n:
            category = "Gap (fewer competitors)"
        elif yours and you_row is not None:
            category = "Lost (yours)"
        else:
            category = "Lost (competitors)"
        pool = comp_rows or list(have.values())
        top = max(pool, key=lambda r: (QUALITY_RANK[r["Quality"]], r["Quality Score"]))
        # the domain is spam only when every link from it is spam
        quality = top["Quality"]
        ease = TYPE_INFO[top["Link Type"]][0]
        priority = 0
        if quality != "Spam" and ease > 0 and category.startswith(("Gap", "Win back")):
            priority = round(0.6 * top["Quality Score"] + 30 * n / n_comp + ease)
            if category.startswith("Win back"):
                priority += 10
            priority = min(priority, 100)
        row = {
            "Referring Domain": d, "Category": category, "Competitors Linking": n, "Priority": priority,
            "Quality": quality, "Quality Score": int(top["Quality Score"]), "Link Type": top["Link Type"],
            "Authority": top["Authority Used"], "Follow": top["Follow"],
            "Action": ("Ask the site to restore your link (it was removed or the page changed). "
                       if category.startswith("Win back") else "") + TYPE_INFO[top["Link Type"]][1],
            "Example Link": top["Source URL"], "Example Title": top["Source Title"], "Anchor": top["Anchor"],
            "Links To": top["Target URL"], "Why (quality)": top["Why"], "Why (type)": top["Type Reason"],
            "Country": top["Country"], "IP": top["IP"],
        }
        for s in sites:
            row[_site_col(s, yours)] = _status(have.get(s))
        rows.append(row)
    cols = ["Referring Domain", "Category", "Competitors Linking", "Priority", "Quality", "Quality Score", "Link Type"] + \
        [_site_col(s, yours) for s in sites] + ["Authority", "Follow", "Action", "Example Link", "Example Title",
                                                "Anchor", "Links To", "Why (quality)", "Why (type)", "Country", "IP"]
    gap = pd.DataFrame(rows, columns=cols)
    order = {"Gap": 0, "Win back (you lost it)": 1, "Gap (fewer competitors)": 2, "Shared": 3, "Only you": 4,
             "Lost (yours)": 5, "Lost (competitors)": 6}
    gap["_o"] = gap["Category"].map(order)
    gap = gap.sort_values(["_o", "Priority", "Quality Score"], ascending=[True, False, False]).drop(columns="_o")
    return gap.reset_index(drop=True)


def _site_col(site: str, yours: str) -> str:
    return f"{site} (you)" if site == yours else site


def _overview(best: dict, links: pd.DataFrame, sites: list, yours: str) -> pd.DataFrame:
    measures = {}
    for s in sites:
        b = best[s]
        act = b[~b["Lost"]]
        good = act[act["Quality"] != "Spam"]
        q = act["Quality"].value_counts()
        n = len(act)

        def pct(k):
            return f"{int(q.get(k, 0)):,} ({100 * q.get(k, 0) / n:.0f}%)" if n else "0"

        top_types = good["Link Type"].value_counts().head(3)
        auth = pd.to_numeric(good["Domain AS"], errors="coerce").dropna()
        page_auth = good["Page AS"].dropna()
        measures[_site_col(s, yours)] = {
            "Links in the file": f"{int((links['Site'] == s).sum()):,}",
            "Linking domains (active)": f"{n:,}",
            "Linking domains lost": f"{int(b['Lost'].sum()):,}",
            "High quality domains": pct("High"),
            "Medium quality domains": pct("Medium"),
            "Low quality domains": pct("Low"),
            "Spam domains": pct("Spam"),
            "Real (non-spam) domains": f"{len(good):,}",
            "Dofollow share of real domains": f"{100 * (good['Follow'] == 'dofollow').mean():.0f}%" if len(good) else "-",
            "Median Domain AS of real domains": f"{auth.median():.0f}" if len(auth) else "Not in the files",
            "Real domains with page AS 10+": f"{int((page_auth >= 10).sum()):,}",
            "Top link types (real domains)": ", ".join(f"{t} ({c})" for t, c in top_types.items()) or "-",
        }
    out = pd.DataFrame(measures)
    out.index.name = "Measure"
    return out.reset_index()


def _type_table(best: dict, sites: list, gap: pd.DataFrame) -> pd.DataFrame:
    yours = next((s for s in sites if gap.columns.str.endswith("(you)").any() and f"{s} (you)" in gap.columns), "")
    rows = []
    for t in TYPES:
        row = {"Link Type": t}
        for s in sites:
            b = best[s]
            row[_site_col(s, yours)] = int(((b["Link Type"] == t) & ~b["Lost"]).sum())
        g = gap[gap["Category"].str.startswith("Gap") & (gap["Link Type"] == t) & (gap["Quality"] != "Spam")]
        row["Gap Domains (not spam)"] = len(g)
        row["What to do"] = TYPE_INFO[t][1]
        rows.append(row)
    out = pd.DataFrame(rows)
    counts = out[[c for c in out.columns if c not in ("Link Type", "What to do")]]
    return out[counts.sum(axis=1) > 0].reset_index(drop=True)


def _top_pages(links: pd.DataFrame, comps: list) -> pd.DataFrame:
    """Competitor pages with the most real (non-spam) linking domains: content that attracts links."""
    if links.empty or not comps:
        return pd.DataFrame(columns=["Site", "Page", "Linking Domains", "High or Medium", "Example Linking Domains"])
    real = links[links["Role"].eq("Competitor") & (links["Quality"] != "Spam") & ~links["Lost"]].copy()
    real["Page"] = real["Target URL"].map(lambda u: "https://" + host_of(u) + (urlsplit(u).path or "/")
                                          + (f"?{urlsplit(u).query}" if urlsplit(u).query else ""))
    real["_good"] = real["Quality"].isin(["High", "Medium"])
    g = real.groupby(["Site", "Page"]).agg(**{
        "Linking Domains": ("Referring Domain", "nunique"),
        "High or Medium": ("_good", "sum"),
        "Example Linking Domains": ("Referring Domain", lambda s: ", ".join(list(dict.fromkeys(s))[:5])),
    }).reset_index()
    g["High or Medium"] = g["High or Medium"].astype(int)
    return g.sort_values(["Linking Domains", "High or Medium"], ascending=False).head(200).reset_index(drop=True)


# ==========================================================================
# Views used by the screen and the downloads
# ==========================================================================
QUICK_TYPES = {"Business listing / profile", "Directory", "Social profile", "Profile link", "App store / software listing",
               "Press release", "Document sharing"}


def gap_rows(result: dict) -> pd.DataFrame:
    g = result["gap"]
    return g[g["Category"].str.startswith(("Gap", "Win back"))].reset_index(drop=True)


def quick_wins(result: dict) -> pd.DataFrame:
    g = gap_rows(result)
    return g[g["Link Type"].isin(QUICK_TYPES) & g["Quality"].isin(["High", "Medium", "Low"])
             & ~((g["Link Type"] == "Directory") & (g["Quality"] == "Low"))].reset_index(drop=True)


def your_spam(result: dict) -> pd.DataFrame:
    if not result["yours"]:
        return pd.DataFrame()
    b = result["best"][result["yours"]]
    s = b[(b["Quality"] == "Spam") & ~b["Lost"]]
    cols = ["Referring Domain", "Link Type", "Why", "Source URL", "Source Title", "Anchor", "Target URL", "Follow",
            "External Links", "First Seen", "Last Seen", "Lost"]
    return s[cols].rename(columns={"Why": "Why (quality)"}).reset_index(drop=True)


def disavow_text(result: dict) -> bytes:
    spam = your_spam(result)
    lines = [f"# Disavow file for {result['yours']} made by the SEO Audit Toolkit on {date.today():%Y-%m-%d}",
             "# Review every line before uploading. Google ignores most spam links by itself, so a disavow file is",
             "# only needed for links you built or bought, or after a manual action. Delete lines you want to keep.",
             ""]
    lines += [f"domain:{d}" for d in sorted(spam["Referring Domain"].unique())] if len(spam) else []
    return ("\n".join(lines) + "\n").encode("utf-8")


def quality_mix(result: dict, site: str) -> dict:
    b = result["best"][site]
    q = b[~b["Lost"]]["Quality"].value_counts()
    return {k: int(q.get(k, 0)) for k in QUALITIES}


def summary_numbers(result: dict) -> dict:
    g = result["gap"]
    gaps = gap_rows(result)
    real = gaps[(gaps["Quality"] != "Spam") & gaps["Category"].str.startswith("Gap")]
    n = result["min_comps"]
    out = {"Sites compared": len(result["sites"]), "Linking domains in total": len(g),
           "Gap domains (not spam)": len(real)}
    if n > 1:
        out[f"Gap domains linking to {n}+ competitors (not spam)"] = int(real["Category"].eq("Gap").sum())
    out["High or Medium quality gap domains"] = int(real["Quality"].isin(["High", "Medium"]).sum())
    out["Quick wins"] = len(quick_wins(result))
    if result["yours"]:
        back = gaps[(gaps["Quality"] != "Spam") & gaps["Category"].str.startswith("Win back")]
        out["Win back (links you lost)"] = len(back)
        out["Spam domains linking to you"] = len(your_spam(result))
    for site, (before, after) in result.get("trimmed", {}).items():
        out[f"{site}: links kept (best {MAX_LINKS_PER_DOMAIN} per linking domain)"] = f"{after:,} of {before:,}"
    return out


LINK_COLS = ["Site", "Role", "Referring Domain", "Quality", "Quality Score", "Link Type", "Follow", "Placement",
             "Authority Used", "Source URL", "Source Title", "Anchor", "Target URL", "External Links", "Internal Links",
             "Sitewide", "First Seen", "Last Seen", "New", "Lost", "Country", "IP", "Why", "Type Reason"]


def all_links(result: dict) -> pd.DataFrame:
    links = result["links"]
    return links[[c for c in LINK_COLS if c in links.columns]].rename(columns={"Why": "Why (quality)",
                                                                              "Type Reason": "Why (type)"})


def run_info(result: dict) -> dict:
    info = {"Your site": result["yours"] or "None (competitors only)",
            "Competitors": ", ".join(result["competitors"]) or "None",
            "Gap rule": f"Links to at least {result['min_comps']} competitor{'s' if result['min_comps'] != 1 else ''} "
                        "and not to you",
            "Lost links": "Counted as links" if result["count_lost"] else "Not counted (only active links)",
            "Authority": "Domain Authority Score from the referring domains files" if result["has_domain_as"]
            else "Page Authority Score only (add Semrush Referring Domains exports for domain scores)",
            "Made on": date.today().strftime("%Y-%m-%d")}
    return info


def excel_bytes(result: dict) -> bytes:
    import seo_checks as checks
    sheets = [("Overview", result["overview"]), ("Gap list", gap_rows(result)), ("Quick wins", quick_wins(result)),
              ("Link types", result["types"]), ("Competitor top pages", result["top_pages"])]
    if result["yours"]:
        sheets.append(("Your spam links", your_spam(result)))
    links = all_links(result)
    if len(links) > MAX_SHEET_ROWS:  # keep the file small enough for Google Sheets; the best links first
        links = links.assign(_q=links["Quality"].map(QUALITY_RANK)).sort_values(["_q", "Quality Score"],
                                                                                 ascending=False)
        links = links.head(MAX_SHEET_ROWS).drop(columns="_q")
    sheets += [("All linking domains", result["gap"]), ("All links", links)]
    return checks.simple_excel("Backlink gap", run_info(result), summary_numbers(result), sheets)


def gap_csv(result: dict) -> bytes:
    return core.to_csv_bytes(gap_rows(result))


# ==========================================================================
# Word report
# ==========================================================================
def _widths(table, cms: list):
    """Column widths in cm (Word and Google Docs both keep them)."""
    from docx.shared import Cm
    table.autofit = False
    for col, w in zip(table.columns, cms):
        col.width = Cm(w)
    for row in table.rows:
        for cell, w in zip(row.cells, cms):
            cell.width = Cm(w)


def page_name(url: str) -> str:
    """A readable name for a page: 'Why your business needs video surveillance', 'Homepage', 'Image: ...'."""
    try:
        path = urlsplit(url).path
    except ValueError:
        return url
    parts = [p for p in path.split("/") if p]
    if not parts:
        return "Homepage"
    last = re.sub(r"\.(php|html?|aspx?|jsp)$", "", parts[-1], flags=re.I)
    is_file = re.search(r"\.(jpe?g|png|gif|webp|svg|pdf)$", last, re.I)
    last = re.sub(r"\.[a-z0-9]{2,4}$", "", last, flags=re.I)
    name = re.sub(r"[-_+]+", " ", last).strip()
    name = (name[:1].upper() + name[1:]) if name else path
    if is_file:
        return ("PDF: " if is_file.group(1).lower() == "pdf" else "Image: ") + name
    return name


def build_report(result: dict, brand: dict = None) -> bytes:
    from docx import Document
    from docx.shared import Pt
    doc = Document()
    doc.styles["Normal"].font.name = "Arial"
    doc.styles["Normal"].font.size = Pt(10.5)
    report.apply_brand(doc, brand)
    yours = result["yours"]
    doc.add_heading(f"Backlink gap: {yours}" if yours else "Backlink gap", level=0)
    doc.add_paragraph().add_run(
        report.brand_line(brand) + f"Compared with {', '.join(result['competitors'])}. "
        f"Prepared on {date.today().strftime('%d %B %Y')}.").italic = True

    nums = summary_numbers(result)
    doc.add_heading("Summary", level=1)
    gaps = gap_rows(result)
    real = gaps[gaps["Quality"] != "Spam"]
    strict = f"Gap domains linking to {result['min_comps']}+ competitors (not spam)"
    lines = [f"{nums['Gap domains (not spam)']:,} real (non-spam) domains link to a competitor but not to "
             f"{yours or 'your site'}" + (f"; {nums[strict]:,} of them link to at least {result['min_comps']} "
                                          "competitors" if strict in nums else "")
             + f". {nums['High or Medium quality gap domains']:,} are High or Medium quality.",
             f"{nums['Quick wins']:,} are quick wins: business profiles, directories, social and community profiles "
             "that can be created without outreach."]
    if yours:
        mix = quality_mix(result, yours)
        total = sum(mix.values()) or 1
        lines.append(f"Of the {total:,} domains linking to {yours}, {mix['Spam']:,} ({100 * mix['Spam'] / total:.0f}%) "
                     "look like spam. Google ignores most of these by itself; see the last section.")
        if nums.get("Win back (links you lost)"):
            lines.append(f"{nums['Win back (links you lost)']:,} real domains linked to {yours} before and still link "
                         "to a competitor: ask them to restore the link.")
    for line in lines:
        doc.add_paragraph(line, style="List Bullet")

    doc.add_heading("Sites compared", level=1)
    ov = result["overview"]
    t = report._table(doc, list(ov.columns), ov.values.tolist())
    _widths(t, [5.0] + [12.0 / (len(ov.columns) - 1)] * (len(ov.columns) - 1))

    doc.add_heading("Top opportunities", level=1)
    doc.add_paragraph("The real gap domains with the highest priority. Priority weighs the link quality, how many "
                      "competitors have the link and how easy this type of link is to get.")
    top = real[real["Quality"].isin(["High", "Medium"])].head(30)
    if top.empty:
        top = real.head(30)
    if top.empty:
        doc.add_paragraph("No real gap domains were found.")
    else:
        t = report._table(doc, ["Linking site", "Type", "Quality", "Competitors", "What to do"],
                          [["", r["Link Type"], r["Quality"], r["Competitors Linking"], r["Action"]]
                           for r in top.to_dict("records")])
        _widths(t, [3.8, 2.8, 1.6, 2.4, 6.4])
        for i, r in enumerate(top.to_dict("records"), 1):
            p = t.rows[i].cells[0].paragraphs[0]
            report._link(p, r["Example Link"], r["Referring Domain"])

    doc.add_heading("Quick wins", level=1)
    qw = quick_wins(result).head(30)
    if qw.empty:
        doc.add_paragraph("No profile, listing or directory links were found in the gap.")
    else:
        doc.add_paragraph("Profiles and listings your competitors have and you do not. Create them with the same "
                          "company name, address and description everywhere.")
        t = report._table(doc, ["Platform", "Type", "What to do"],
                          [["", r["Link Type"], r["Action"]] for r in qw.to_dict("records")])
        _widths(t, [4.2, 3.6, 9.2])
        for i, r in enumerate(qw.to_dict("records"), 1):
            report._link(t.rows[i].cells[0].paragraphs[0], r["Example Link"], r["Referring Domain"])

    doc.add_heading("Link types", level=1)
    ty = result["types"].drop(columns=["What to do"])
    t = report._table(doc, list(ty.columns), ty.values.tolist())
    _widths(t, [5.0] + [12.0 / (len(ty.columns) - 1)] * (len(ty.columns) - 1))

    tp = result["top_pages"].head(15)
    if len(tp):
        doc.add_heading("Competitor pages that attract links", level=1)
        doc.add_paragraph("The competitor pages with the most real linking domains. Similar or better content on your "
                          "site gives you a reason to ask for the same links.")
        multi = len(result["competitors"]) > 1
        t = report._table(doc, ["Page"] + (["Site"] if multi else []) + ["Linking domains", "High or Medium"],
                          [[""] + ([r["Site"]] if multi else []) + [r["Linking Domains"], r["High or Medium"]]
                           for r in tp.to_dict("records")])
        _widths(t, [8.0, 4.0, 2.5, 2.5] if multi else [11.0, 3.0, 3.0])
        for i, r in enumerate(tp.to_dict("records"), 1):
            report._link(t.rows[i].cells[0].paragraphs[0], r["Page"], page_name(r["Page"]))

    if yours:
        spam = your_spam(result)
        doc.add_heading("Spam links to your site", level=1)
        if spam.empty:
            doc.add_paragraph("No spam links were found.")
        else:
            reasons = spam["Link Type"].value_counts()
            doc.add_paragraph(f"{len(spam):,} linking domains look like spam: "
                              + ", ".join(f"{t.lower()} ({n:,})" for t, n in reasons.items()) + ".")
            doc.add_paragraph("Google says it ignores most spam links on its own. Disavow only links you or an earlier "
                              "agency built or bought, or when Google Search Console shows a manual action for "
                              "unnatural links. The disavow file from the tool lists these domains for review.")

    doc.add_heading("How links are graded", level=1)
    for line in [
        "High: a strong site (Authority Score 20+), a dofollow link in the text, on a page with few outbound links.",
        "Medium: a real site and page, with less authority, a nofollow link, or a busier page.",
        "Low: a weak site (domain Authority Score under 10), an image, sitewide or form link, a page with hundreds of "
        "outbound links, or one warning sign (cheap domain, no title, random domain name).",
        "Spam: a link network or link-selling page, 1,000+ outbound links on a weak site, gambling, adult or pharma "
        "pages, or three or more warning signs together.",
        "Grades come from the data in the exports. Open a link before acting on it; the Why columns in the Excel file "
        "explain every grade.",
    ]:
        doc.add_paragraph(line, style="List Bullet")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
