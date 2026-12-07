"""Small text, URL and HTML helpers shared by the other modules."""
import re
from urllib.parse import urljoin, urlparse


def _text(value, default=""):
    """None, lists, numbers -> clean one-line string."""
    if value is None:
        return default
    return " ".join(str(value).split()) or default


def _first_words(value, n: int) -> str:
    """First n words of a one-line text, without trailing punctuation. Used to shorten legal_entity."""
    words = _text(value).split()[:n]
    return " ".join(words).rstrip(",;:.-–—(") if words else ""


def _squash(s) -> str:
    """Lowercase, letters and digits only: 'See Tickets' -> 'seetickets'."""
    return "".join(c for c in str(s or "").lower() if c.isalnum())


def _host(url_or_domain) -> str:
    """Lowercase hostname of a URL or bare domain ('' if none)."""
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

TAG_RE = r"<(?:\"[^\"]*\"|'[^']*'|[^'\">])*>"  # a tag, even with '>' inside quoted attributes


def _page_text(html: str) -> str:
    """Visible text of an HTML page, one block element per line."""
    html = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", html)
    html = re.sub(r"(?i)<(?:br|/p|/div|/li|/h\d|/td|/tr)\b" + TAG_RE[1:], "\n", html)
    text = re.sub(TAG_RE, " ", html)
    for ent, ch in (("&nbsp;", " "), ("&amp;", "&"), ("&#039;", "'"), ("&rsquo;", "'"), ("&copy;", "©")):
        text = text.replace(ent, ch)
    return text
