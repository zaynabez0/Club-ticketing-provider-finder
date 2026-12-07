"""The agent's three tools: web_search, inspect_ticketing_page and who_operates.

The docstrings of the @tool functions are read by the model: editing them changes
the agent's behaviour.
"""
import re
from urllib.parse import urljoin, urlparse

import requests
from openai import OpenAI
from smolagents import Tool, tool

from .config import HEADERS, RENDER_JS, SEARCH_MODEL
from .utils import _attr_bases, _base, _page_text, _squash
from .web import _clues, _cname_chain, _get, _needs_js, _render

_openai = OpenAI()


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

TICKET_WORDS = ("billet", "ticket", "abonn", "boutique-billet", "shop")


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
    """Logic of inspect_ticketing_page. record(requested, final, cnames, html), if given,
    is called for each page fetched: a side effect only, no extra request."""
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


def _company_sentences(html: str) -> list[str]:
    """Sentences of a page that look like they name a company."""
    found = []
    for line in _page_text(html).split("\n"):
        for s in re.split(r"(?<=[.!?])\s+", line):
            s = " ".join(s.split())
            if (15 <= len(s) <= 400 and s not in found
                    and (LEGAL_FORM_RE.search(s) or COMPANY_PHRASE_RE.search(s))):
                found.append(s)
    return found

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
    """Logic of who_operates. record(requested, final, cnames, html), if given, is called
    for each page fetched: a side effect only, no extra request."""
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


def _safe_record(record, requested, final_url, cnames, html):
    """Call the record hook, ignoring any error it raises."""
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


# The model-facing spec is copied from the @tool objects above, so it can't drift.
class InspectTool(_RecordingTool):
    """inspect_ticketing_page as a per-club instance that records what it reads."""
    name = inspect_ticketing_page.name
    description = inspect_ticketing_page.description
    inputs = inspect_ticketing_page.inputs
    output_type = inspect_ticketing_page.output_type

    def forward(self, url: str) -> str:
        return _inspect_ticketing_page(url, self._record)


class WhoOperatesTool(_RecordingTool):
    """who_operates as a per-club instance that records what it reads."""
    name = who_operates.name
    description = who_operates.description
    inputs = who_operates.inputs
    output_type = who_operates.output_type

    def forward(self, domain: str) -> str:
        return _who_operates(domain, self._record)
