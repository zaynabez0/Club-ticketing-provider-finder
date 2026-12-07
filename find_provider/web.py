"""Network access: page download, browser rendering, DNS, and clues found in a page."""
import re
import threading
from urllib.parse import urlparse

import dns.resolver
import requests

from .config import HEADERS


def _get(url: str):
    """GET a page; None if it fails or returns an HTTP error."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=12, allow_redirects=True)
        return r if r.ok else None
    except Exception:
        return None


def _cname_chain(host: str) -> list[str]:
    """DNS aliases of a host, in order (at most 5 hops); [] if it has none."""
    chain = []
    try:
        for _ in range(5):
            answer = dns.resolver.resolve(host, "CNAME", lifetime=3)
            host = str(answer[0].target).rstrip(".")
            chain.append(host)
    except Exception:
        pass
    return chain

# An absolute URL written inside JavaScript or JSON, also in escaped form (https:\/\/host).
JS_URL_RE = re.compile(r"""["'`](?:https?:)?\\?/\\?/([a-z0-9][a-z0-9.-]*\.[a-z]{2,})(?=[/\\"'`:?#])""", re.I)

# Markers of a page whose content is built by JavaScript in the browser.
JS_APP_RE = re.compile(r"""id=["'](?:root|app|__next|__nuxt)["']|__NEXT_DATA__|__NUXT__|ng-version="""
                       r"""|data-reactroot|enable javascript|activer javascript|javascript is required""", re.I)


def _needs_js(html: str) -> bool:
    """True when the raw HTML is probably an empty shell filled in by JavaScript."""
    body = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", html)
    visible = " ".join(re.sub(r"<[^>]+>", " ", body).split())
    return len(visible) < 400 or bool(JS_APP_RE.search(html))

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
