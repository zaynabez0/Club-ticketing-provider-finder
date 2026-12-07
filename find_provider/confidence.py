"""Objective confidence score, computed after the run from what the tools observed.
The agent never sees it.
"""
from .config import (BAND_HIGH, BAND_MEDIUM, CONFLICT_FACTOR, EMBED_KINDS, MIN_NAME_LEN,
                     WEIGHTS)
from .tools import InspectTool, WebSearchTool, WhoOperatesTool
from .utils import _base, _label, _norm_url, _squash, _text


def _noisy_or(kinds) -> float:
    """Combined weight of independent signals: 1 - product of (1 - weight)."""
    miss = 1.0
    for k in kinds:
        miss *= 1 - WEIGHTS[k]
    return 1 - miss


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
