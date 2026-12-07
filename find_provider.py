"""Find the ticketing provider of sports clubs with a smolagents CodeAgent.

Usage:
    python find_provider.py clubs.csv            # writes results.csv
    python find_provider.py clubs.csv -o run2.csv --workers 8
"""
import argparse
import csv
import os
import re
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import dns.resolver
import requests
from dotenv import load_dotenv
from openai import OpenAI
from smolagents import CodeAgent, OpenAIServerModel, Tool, tool

load_dotenv()  

AGENT_MODEL = os.getenv("AGENT_MODEL", "gpt-4.1-mini")
SEARCH_MODEL = os.getenv("SEARCH_MODEL", "gpt-4.1-mini")
# USD prices used only to *estimate* cost per club. Check them on openai.com/api/pricing.
PRICE_IN_PER_M = float(os.getenv("PRICE_IN_PER_M", "0.40"))
PRICE_OUT_PER_M = float(os.getenv("PRICE_OUT_PER_M", "1.60"))
PRICE_PER_SEARCH = float(os.getenv("PRICE_PER_SEARCH", "0.025"))

TICKET_WORDS = ("billet", "ticket", "abonn", "boutique-billet", "shop")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ticketing-finder/0.1)"}

_openai = OpenAI()

# --- objective confidence: fixed constants, not calibrated ------------------------------
WEIGHTS = {"redirect": 0.90, "cname": 0.90, "iframe": 0.80, "form": 0.80, "hosted": 0.80,
           "named": 0.60, "script": 0.60, "link": 0.45, "named_sitewide": 0.30,
           "web_search": 0.25, "unsupported": 0.10}
BAND_HIGH, BAND_MEDIUM = 0.85, 0.60   # score >= BAND_HIGH -> high, >= BAND_MEDIUM -> medium
CONFLICT_FACTOR = 0.7                 # the flow redirects to an unexplained domain
MIN_NAME_LEN = 3                      # shorter vendor names match too much text
EMBED_KINDS = ("iframe", "script", "form")  # the three embed signals defined above


# An absolute URL written inside JavaScript or JSON, also in escaped form (https:\/\/host).
JS_URL_RE = re.compile(r"""["'`](?:https?:)?\\?/\\?/([a-z0-9][a-z0-9.-]*\.[a-z]{2,})(?=[/\\"'`:?#])""", re.I)
# Markers of a page whose content is built by JavaScript in the browser.
JS_APP_RE = re.compile(r"""id=["'](?:root|app|__next|__nuxt)["']|__NEXT_DATA__|__NUXT__|ng-version="""
                       r"""|data-reactroot|enable javascript|activer javascript|javascript is required""", re.I)


def _clues(html: str, base_host: str, extra_hosts=()) -> tuple[list[str], list[str]]:
    """Generic clues, no provider list: the external domains the page loads or links to
    (scripts, iframes, links), the domains named inside its JavaScript/JSON (widgets and
    API endpoints of JavaScript-built pages), and any 'powered by' / 'propulsé par'
    mentions. extra_hosts: hosts the browser contacted while rendering the page."""
    hosts = {urlparse(u).hostname or "" for u in
             re.findall(r'(?:src|href|action)=["\'](https?://[^"\'/]+)', html)}
    for script in re.findall(r"(?is)<script\b[^>]*>(.*?)</script>", html):  # inline JS / JSON
        hosts.update(m.lower() for m in JS_URL_RE.findall(script))
    hosts.update(extra_hosts)
    domains = {h for h in hosts if h and not h.endswith(base_host)}
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)  # mentions: visible text only
    text = re.sub(r"<[^>]+>", " ", text)
    mentions = re.findall(r"(?i)(?:propuls[ée]+ par|powered by|billetterie (?:g[ée]r[ée]e )?par|r[ée]alis[ée] par)\s*:?\s*[\w .\-]{2,40}", text)
    return sorted(domains)[:40], [" ".join(m.split()) for m in mentions[:5]]


def _needs_js(html: str) -> bool:
    """True when the raw HTML is probably an empty shell filled in by JavaScript."""
    body = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", html)
    visible = " ".join(re.sub(r"<[^>]+>", " ", body).split())
    return len(visible) < 400 or bool(JS_APP_RE.search(html))


RENDER_JS = os.getenv("RENDER_JS", "auto")  # auto: only pages that need it | always | never
_BROWSERS = threading.Semaphore(3)  # at most 3 headless browsers at once, whatever --workers


def _render(url: str):
    """Opens the page in headless Chromium (Playwright) so its JavaScript runs.
    Returns (final_url, status, rendered_html, hosts_contacted), or None if Playwright
    is not installed or the page fails. A new browser per call: Playwright objects
    can't be shared between threads."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    hosts = set()
    with _BROWSERS:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                try:
                    page = browser.new_page(user_agent=HEADERS["User-Agent"])
                    page.on("request", lambda req: hosts.add(urlparse(req.url).hostname or ""))
                    resp = page.goto(url, wait_until="networkidle", timeout=20000)
                    page.wait_for_timeout(1000)  # late widgets (ticketing iframes, consent...)
                    return page.url, (resp.status if resp else 0), page.content(), hosts - {""}
                finally:
                    browser.close()
        except Exception:
            return None


def _cname_chain(host: str) -> list[str]:
    chain = []
    try:
        for _ in range(5):
            answer = dns.resolver.resolve(host, "CNAME", lifetime=3)
            host = str(answer[0].target).rstrip(".")
            chain.append(host)
    except Exception:
        pass
    return chain


class WebSearchTool(Tool):
    """OpenAI web search. One instance per club, so it
    can count its own calls and tokens for the cost estimate."""
    name = "web_search"
    description = "Searches the web and returns a short answer with the source URLs."
    inputs = {"query": {"type": "string",
                        "description": 'The search query, e.g. "SLUC Nancy billetterie officielle".'}}
    output_type = "string"

    def __init__(self):
        super().__init__()
        self.calls = self.tokens_in = self.tokens_out = 0
        self.texts: list[str] = []  # side effect for score_confidence(); never shown to the agent

    def forward(self, query: str) -> str:
        self.calls += 1
        resp = _openai.responses.create(
            model=SEARCH_MODEL,
            tools=[{"type": "web_search_preview", "search_context_size": "low"}],
            input=f"{query}\nAnswer briefly in English and list every URL you used.",
            temperature=0,
        )
        self.tokens_in += resp.usage.input_tokens
        self.tokens_out += resp.usage.output_tokens
        self.texts.append(resp.output_text)
        return resp.output_text[:3000]


@tool
def inspect_ticketing_page(url: str) -> str:
    """Opens a web page (and up to 3 ticketing links found on it) and reports clues about
    who runs the ticketing: final URL after redirects, DNS CNAME records of the host,
    external domains the page loads scripts/iframes/links from or names in its
    JavaScript (JavaScript-built pages are rendered in a browser), and 'powered by' /
    'propulsé par' mentions. Use it on the club's official website and on its
    'billetterie' page, then work out the provider from these clues.

    Args:
        url: Full URL to inspect, e.g. "https://www.sluc-nancy.com".
    """
    return _inspect_ticketing_page(url)


def _inspect_ticketing_page(url: str, record=None) -> str:
    """Body of inspect_ticketing_page, unchanged. record(requested, final, cnames, html),
    if given, is called for each page already fetched: a side effect, no extra request."""
    report, to_visit, seen = [], [url], set()
    for depth in range(2):
        next_round = []
        for u in to_visit[:4]:
            if u in seen:
                continue
            seen.add(u)
            try:
                r = requests.get(u, headers=HEADERS, timeout=12, allow_redirects=True)
                final_url, status, html = r.url, r.status_code, r.text
            except Exception as e:
                r, final_url, status, html = None, u, 0, ""
                error = type(e).__name__
            # JavaScript-built page (or blocked / unreachable without a browser): render it.
            contacted, how = (), "plain HTML"
            if RENDER_JS == "always" or (RENDER_JS == "auto" and (
                    r is None or status in (403, 429, 503) or _needs_js(html))):
                rendered = _render(u)
                if rendered:
                    final_url, status, html, contacted = rendered
                    how = "rendered in a browser (JavaScript executed)"
                elif r is not None:
                    how = "plain HTML (looks JavaScript-built; install playwright to render it)"
            if r is None and not contacted:
                report.append(f"- {u}: could not open ({error})")
                continue
            host = urlparse(final_url).hostname or ""
            cnames = _cname_chain(host)
            _safe_record(record, u, final_url, cnames, html)
            links = re.findall(r'href=["\']([^"\'#]+)', html)
            ticket_links = []
            for href in links:
                full = urljoin(final_url, href)
                if any(w in full.lower() for w in TICKET_WORDS) and full not in ticket_links:
                    ticket_links.append(full)
            base = ".".join(host.split(".")[-2:])
            domains, mentions = _clues(html, base, contacted)
            report.append(
                f"- {u} -> final URL {final_url} (HTTP {status}, {how})\n"
                f"  CNAME chain: {cnames or 'none'}\n"
                f"  'powered by' mentions: {mentions or 'none'}\n"
                f"  external domains used by the page: {domains or 'none'}\n"
                f"  ticketing links: {ticket_links[:10]}"
            )
            if depth == 0:
                next_round += ticket_links[:3]
        to_visit = next_round
    return "\n".join(report)[:4000]


# Link text / URL words that point to legal or "about" pages.
LEGAL_WORDS = ("mentions", "legal", "légal", "cgv", "cgu", "conditions", "terms", "about",
               "a-propos", "à propos", "qui-sommes", "qui sommes", "imprint", "impressum",
               "societe", "société", "entreprise", "company")
LEGAL_PATHS = ("/mentions-legales", "/cgv", "/legal")  # tried when no link is found
# Signals that a sentence names a company: legal forms, registry numbers, publisher wording.
# Legal forms and registry words are matched case-sensitively, so French "sa" ≠ "SA".
LEGAL_FORM_RE = re.compile(
    r"\b(?:SAS|SASU|SARL|EURL|SA|SCOP|SCIC|SNC|GIE|GmbH|AG|Ltd|Limited|Inc|LLC|B\.V|S\.L|S\.p\.A"
    r"|RCS|SIREN|SIRET)\b")
COMPANY_PHRASE_RE = re.compile(
    r"\b(?:capital (?:social )?de|immatricul|soci[ée]t[ée]|[ée]dit[ée] par|exploit[ée] par"
    r"|op[ée]r[ée] par|publi[ée] par|operated by|published by|owned by|marque (?:d[ée]pos[ée]e )?de"
    r"|trademark of|filiale|subsidiary|copyright)|©", re.I)
TAG_RE = r"<(?:\"[^\"]*\"|'[^']*'|[^'\">])*>"  # a tag, even with '>' inside quoted attributes


def _page_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", html)
    html = re.sub(r"(?i)<(?:br|/p|/div|/li|/h\d|/td|/tr)\b" + TAG_RE[1:], "\n", html)
    text = re.sub(TAG_RE, " ", html)
    for ent, ch in (("&nbsp;", " "), ("&amp;", "&"), ("&#039;", "'"), ("&rsquo;", "'"), ("&copy;", "©")):
        text = text.replace(ent, ch)
    return text


def _company_sentences(html: str) -> list[str]:
    found = []
    for line in _page_text(html).split("\n"):
        for s in re.split(r"(?<=[.!?])\s+", line):
            s = " ".join(s.split())
            if (15 <= len(s) <= 400 and s not in found
                    and (LEGAL_FORM_RE.search(s) or COMPANY_PHRASE_RE.search(s))):
                found.append(s)
    return found


def _get(url: str):
    try:
        r = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        return r if r.ok else None
    except Exception:
        return None


_fetch = _get  # alias used inside _who_operates, whose local _get adds the recording


@tool
def who_operates(domain: str) -> str:
    """Finds the company that operates a ticketing domain. Reads the domain's homepage
    and its legal pages (mentions légales, CGV, about) and returns the sentences
    that name a company (legal form, RCS/SIREN, 'édité par', 'operated by', ©...).
    Call it on every ticketing domain you find, to get the company behind it.

    Args:
        domain: a domain seen on the ticketing flow, e.g. "billetterie.lmbc.fr" or "eventori.io".
    """
    return _who_operates(domain)


def _who_operates(domain: str, record=None) -> str:
    """Body of who_operates, unchanged except that each page it already fetches is passed
    to record(requested, final, cnames, html): a side effect, no extra request."""
    def _get(url):  # same fetch as the module-level _get, plus the recording side effect
        r = _fetch(url)
        if r is not None:
            _safe_record(record, url, r.url, [], r.text)  # who_operates computes no CNAME
        return r

    host = urlparse(domain if "://" in domain else f"https://{domain}").hostname or domain
    hosts = [host]
    base = ".".join(host.split(".")[-2:])
    if base != host:
        hosts.append(base)  # a white-label sub-domain: also read the parent site

    report = []
    for h in hosts:
        home = _get(f"https://{h}") or _get(f"http://{h}")
        if home is None:
            report.append(f"## {h}: could not open")
            continue
        pages = [home.url]
        for href, label in re.findall(r'<a[^>]+href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', home.text, re.I | re.S):
            full = urljoin(home.url, href)
            label = re.sub(r"<[^>]+>", " ", label).lower()
            if (any(w in full.lower() or w in label for w in LEGAL_WORDS)
                    and urlparse(full).scheme in ("http", "https") and full not in pages):
                pages.append(full)
        if len(pages) == 1:
            pages += [urljoin(home.url, p) for p in LEGAL_PATHS]

        found, read = False, set()
        for i, url in enumerate(pages[:5]):
            r = home if i == 0 else _get(url)
            if r is None or r.url in read:  # several links can redirect to the same page
                continue
            read.add(r.url)
            sentences = _company_sentences(r.text)[:8]
            if sentences:
                found = found or any(LEGAL_FORM_RE.search(s) for s in sentences)
                report.append(f"## {r.url}\n" + "\n".join(f"- {s}" for s in sentences))
        if found:
            break  # the domain itself names a registered company: skip the parent site
    return ("\n".join(report) or f"No company sentence found for {domain}.")[:4000]


# --- per-club tool instances (same name / description / inputs as the @tool versions) ---
# The model-facing spec is copied from the @tool objects above, so it can't drift.
def _host(url_or_domain) -> str:
    s = str(url_or_domain or "").strip()
    if not s:
        return ""
    if "://" not in s and not s.startswith("//"):
        s = "https://" + s
    try:
        return (urlparse(s).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def _base(url_or_domain) -> str:
    """Last two labels of the host: https://billetterie.club.fr/x -> club.fr."""
    return ".".join(_host(url_or_domain).split(".")[-2:])


def _squash(s) -> str:
    """Lowercase, letters and digits only: 'See Tickets' -> 'seetickets'."""
    return "".join(c for c in str(s or "").lower() if c.isalnum())


def _attr_bases(html: str, tag: str, attr: str, page_url: str, page_base: str) -> set[str]:
    """Base domains of <tag attr=...> URLs outside the page's own base domain."""
    found = set()
    for value in re.findall(rf'<{tag}\b[^>]*?\b{attr}=["\']([^"\']+)', html, re.I):
        try:
            b = _base(urljoin(page_url, value.strip()))
        except ValueError:
            continue
        if b and b != page_base:
            found.add(b)
    return found


def _safe_record(record, requested, final_url, cnames, html):
    if record is None:
        return
    try:
        record(requested, final_url, cnames, html)
    except Exception:
        pass  # recording must never change or break what the tool returns


class _RecordingTool(Tool):
    """Base for tools that record, per club, the raw facts of the pages they fetch."""
    def __init__(self):
        super().__init__()
        self.pages: list[dict] = []

    def _record(self, requested, final_url, cnames, html):
        page_base = _base(final_url)
        self.pages.append({
            "requested": requested, "final": final_url, "cnames": list(cnames),
            "iframe": _attr_bases(html, "iframe", "src", final_url, page_base),
            "script": _attr_bases(html, "script", "src", final_url, page_base),
            "form": _attr_bases(html, "form", "action", final_url, page_base),
            "links": _attr_bases(html, "a", "href", final_url, page_base),
            "text": _squash(_page_text(html)),
        })


class InspectTool(_RecordingTool):
    name = inspect_ticketing_page.name
    description = inspect_ticketing_page.description
    inputs = inspect_ticketing_page.inputs
    output_type = inspect_ticketing_page.output_type

    def forward(self, url: str) -> str:
        return _inspect_ticketing_page(url, self._record)


class WhoOperatesTool(_RecordingTool):
    name = who_operates.name
    description = who_operates.description
    inputs = who_operates.inputs
    output_type = who_operates.output_type

    def forward(self, domain: str) -> str:
        return _who_operates(domain, self._record)


# --- objective confidence (computed after the run; the agent never sees it) --------------
def _noisy_or(kinds) -> float:
    miss = 1.0
    for k in kinds:
        miss *= 1 - WEIGHTS[k]
    return 1 - miss


def _norm_url(url) -> str:
    """Host without www + path, no query, no trailing slash: for matching pages."""
    s = str(url or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "https://" + s
    try:
        p = urlparse(s)
    except ValueError:
        return ""
    host = (p.hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    return host + p.path.rstrip("/")


def _label(base: str) -> str:
    """First label of a base domain, squashed: weezevent.com -> weezevent."""
    return _squash(base.split(".")[0]) if base else ""


def score_confidence(out: dict, inspect: InspectTool, who: WhoOperatesTool,
                     search: WebSearchTool):
    """Score computed only from facts the tools recorded for this club, never by the model.
    Returns (score 0-1, band, signals 'hosted+link', vendor_domain, conflict)."""
    provider = _text(out.get("provider"), "unknown").lower()
    if provider == "unknown":
        return 0.0, "low", "", "", ""
    if provider == "none":
        return 0.0, "n/a", "", "", ""

    names = {_squash(provider), _label(_base(out.get("provider_website"))),
             _squash(_text(out.get("legal_entity")).split(",")[0])}
    names = {n for n in names if len(n) >= MIN_NAME_LEN}

    def has_name(s: str) -> bool:
        return any(n in s for n in names)

    pages = inspect.pages + who.pages
    home_key, ticket_key = _norm_url(out.get("club_website")), _norm_url(out.get("ticketing_url"))
    club_base, ticket_base = _base(out.get("club_website")), _base(out.get("ticketing_url"))

    def is_page(p, key):
        return bool(key) and key in (_norm_url(p["requested"]), _norm_url(p["final"]))

    home_pages = [p for p in pages if is_page(p, home_key)]
    ticket_pages = [p for p in pages if is_page(p, ticket_key)]
    club_pages = [p for p in pages if club_base and _base(p["final"]) == club_base]

    # Observed domains (base domains other than the club's) and their signals.
    observed: dict[str, set[str]] = {}

    def add(base, kind):
        if base and base != club_base:
            observed.setdefault(base, set()).add(kind)

    for p in pages:
        if _base(p["final"]) != _base(p["requested"]):
            add(_base(p["final"]), "redirect")
        if p["cnames"] and _base(p["cnames"][0]) != _base(p["final"]):
            add(_base(p["cnames"][0]), "cname")
    home_embedded = set().union(*(p[k] for p in home_pages for k in EMBED_KINDS))
    for p in ticket_pages:
        for kind in EMBED_KINDS:
            for b in p[kind] - home_embedded:  # embedded site-wide = builder/analytics
                add(b, kind)
    for p in {id(p): p for p in club_pages + ticket_pages}.values():
        for b in p["links"]:
            add(b, "link")

    # Vendor domain: named after the vendor; otherwise named in the evidence.
    by_name = [b for b in observed
               if _label(b) and any(n in _label(b) or _label(b) in n for n in names)]
    if not by_name:
        evidence = _squash(out.get("evidence"))
        by_name = [b for b in observed if len(_label(b)) >= MIN_NAME_LEN and _label(b) in evidence]
    vendor = max(by_name, key=lambda b: (_noisy_or(observed[b]), b)) if by_name else ""
    kinds = set(observed.get(vendor, set()))

    if vendor and ticket_base == vendor and "link" in kinds:
        kinds.add("hosted")
    own_bases = {club_base, ticket_base} - {"", vendor}
    own_pages = [p for p in pages if _base(p["final"]) in own_bases]
    on_home = any(has_name(p["text"]) for p in home_pages)
    on_other = any(has_name(p["text"]) for p in own_pages if not any(p is h for h in home_pages))
    if names and on_other:
        kinds.add("named_sitewide" if on_home else "named")
    if not kinds:
        kinds.add("web_search" if names and any(has_name(_squash(t)) for t in search.texts)
                  else "unsupported")

    score = _noisy_or(kinds)
    rivals = sorted(b for b, k in observed.items()
                    if "redirect" in k and b != vendor and not has_name(_label(b)))
    conflict = ""
    if rivals:
        score *= CONFLICT_FACTOR
        conflict = "redirect to " + ", ".join(rivals)

    score = round(score, 2)
    band = "high" if score >= BAND_HIGH else "medium" if score >= BAND_MEDIUM else "low"
    signals = "+".join(sorted(kinds, key=lambda k: (-WEIGHTS[k], k)))
    return score, band, signals, vendor, conflict


# --- the agent ---------------------------------------------------------------------------
TASK = """Find the ONLINE TICKETING PROVIDER currently used by this French sports club.
Club: {club} | Sport: {sport}
Method:
1. Find the club's official website with web_search (e.g. "{club} {sport} billetterie").
   If several clubs match "{club}" + {sport} (other clubs in the same city, women's or
   amateur sections), mention the alternatives in evidence. Return its site as
   club_website.
2. Call inspect_ticketing_page on the official site and then on its billetterie page.
   Clubs often use a white-label sub-domain (billetterie.club.fr): the CNAME, redirects,
   external domains and footers ("propulsé par", "powered by") reveal the real provider.
   Ignore generic domains (Google, Facebook, analytics, CDNs, payment processors).
3. For any ticketing domain you find, call who_operates(domain) to get the company.
   If the pages give nothing, search the web for clues.
Rules:
- provider = the COMMERCIAL NAME of the ticketing vendor the club works with, as written
  on the vendor's own website.
  - Not a product name if the vendor sells several products.
  - Not the host, the CDN or the website builder.
- legal_entity = the registered company behind it, as found by who_operates.
- provider_website = the vendor's own website domain.
- Prefer evidence from the club's own ticketing page over news articles.
- Resale sites are NOT the provider.
- provider = "none" if the club sells no tickets online; "unknown" if you cannot tell.
- Do at most 4 web searches.
Return with final_answer a Python dict with exactly these keys:
  provider (the vendor's commercial name, lowercase), legal_entity, provider_website
  (domain), club_website, ticketing_url,
  confidence ("high" = seen on the ticketing page, "medium" = from a search result,
  "low" = guess), evidence (one sentence a sales rep can check).
"""


def make_agent(search, inspect=inspect_ticketing_page, who=who_operates):
    model = OpenAIServerModel(model_id=AGENT_MODEL, temperature=0)
    return CodeAgent(tools=[search, inspect, who], model=model,
                     max_steps=8, verbosity_level=0)


def _text(value, default=""):
    """None, lists, numbers -> clean one-line string."""
    if value is None:
        return default
    return " ".join(str(value).split()) or default


LEGAL_ENTITY_MAX_WORDS = 2


def _first_words(value, n: int) -> str:
    """First n words of a one-line text, without trailing punctuation:
    'WIREMIND SAS, société au capital…' -> 'WIREMIND SAS'."""
    words = _text(value).split()[:n]
    return " ".join(words).rstrip(",;:.-–—(") if words else ""


def run_club(row):
    club, sport = row["club_name"].strip(), row["sport"].strip()
    start = time.time()
    # one set of tools per club: what they record feeds score_confidence()
    search, inspect, who = WebSearchTool(), InspectTool(), WhoOperatesTool()
    agent = make_agent(search, inspect, who)
    try:
        out = agent.run(TASK.format(club=club, sport=sport))
        out = out if isinstance(out, dict) else {"provider": "unknown", "evidence": str(out)[:300]}
    except Exception as e:
        cause = e.__cause__ or e.__context__
        print(f"--- {club} failed ---", flush=True)
        traceback.print_exception(cause or e)
        out = {"provider": "unknown", "evidence": f"error: {e}"[:300]}

    try:
        usage = agent.monitor.get_total_token_counts()
        tok_in = usage.input_tokens + search.tokens_in
        tok_out = usage.output_tokens + search.tokens_out
    except Exception:
        tok_in, tok_out = search.tokens_in, search.tokens_out
    cost = (tok_in / 1e6 * PRICE_IN_PER_M + tok_out / 1e6 * PRICE_OUT_PER_M
            + search.calls * PRICE_PER_SEARCH)

    result = {
        "club_name": club,
        "sport": sport,
        "provider": _text(out.get("provider"), "unknown").lower(),
        "legal_entity": _first_words(out.get("legal_entity"), LEGAL_ENTITY_MAX_WORDS),
        "club_website": _text(out.get("club_website")),
        "provider_website": _text(out.get("provider_website")),
        "ticketing_url": _text(out.get("ticketing_url")),
        "confidence": _text(out.get("confidence"), "low").lower(),
        "evidence": _text(out.get("evidence")),
        "seconds": round(time.time() - start, 1),
        "est_cost_usd": round(cost, 4),
    }

    # A ticketing page was found: the club does sell online, so "none" is wrong.
    if result["provider"] == "none" and result["ticketing_url"]:
        result["provider"] = "unknown"
        result["evidence"] = "Ticketing page found but provider not identified. " + result["evidence"]
    # "unknown" can never be high confidence.
    if result["provider"] == "unknown":
        result["confidence"] = "low"

    # Objective confidence: replaces `confidence`; the model's own value is kept aside.
    confidence_model = result["confidence"]
    try:
        score, band, signals, vendor, conflict = score_confidence(
            {**out, "provider": result["provider"]}, inspect, who, search)
    except Exception as e:  # scoring must never cost the club its row
        score, band, signals, vendor, conflict = 0.0, "low", "", "", f"scoring error: {e}"[:120]
    result["confidence"] = band
    result.update(confidence_score=score, signals=signals, vendor_domain=vendor,
                  conflict=conflict, confidence_model=confidence_model)

    print(f"[{result['seconds']:>5}s ${result['est_cost_usd']:.3f}] {club}: "
          f"{result['provider']} ({result['confidence']})", flush=True)
    return result

def main():
    p = argparse.ArgumentParser()
    p.add_argument("input_csv")
    p.add_argument("-o", "--output", default="results.csv")
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()

    with open(args.input_csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(run_club, rows))
    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)
    total = sum(r["est_cost_usd"] for r in results)
    print(f"\n{len(results)} clubs -> {args.output} | est. cost ${total:.2f} "
          f"(${total / len(results):.3f}/club)")


if __name__ == "__main__":
    main()
