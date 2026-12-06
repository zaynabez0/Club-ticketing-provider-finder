"""Find the ticketing provider of sports clubs with a smolagents CodeAgent.

Usage:
    python find_provider.py clubs.csv            # writes results.csv
    python find_provider.py clubs.csv -o run2.csv --workers 8
"""
import argparse
import csv
import os
import re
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


def _clues(html: str, base_host: str) -> tuple[list[str], list[str]]:
    """Generic clues, no provider list: the external domains the page loads or links to
    (scripts, iframes, links) and any 'powered by' / 'propulsé par' style mentions."""
    domains = set()
    for url in re.findall(r'(?:src|href|action)=["\'](https?://[^"\'/]+)', html):
        host = urlparse(url).hostname or ""
        if host and not host.endswith(base_host):
            domains.add(host)
    text = re.sub(r"<[^>]+>", " ", html)
    mentions = re.findall(r"(?i)(?:propuls[ée]+ par|powered by|billetterie (?:g[ée]r[ée]e )?par|r[ée]alis[ée] par)\s*:?\s*[\w .\-]{2,40}", text)
    return sorted(domains)[:40], [" ".join(m.split()) for m in mentions[:5]]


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
    """OpenAI web search (included in the provided key). One instance per club, so it
    can count its own calls and tokens for the cost estimate."""
    name = "web_search"
    description = "Searches the web and returns a short answer with the source URLs."
    inputs = {"query": {"type": "string",
                        "description": 'The search query, e.g. "SLUC Nancy billetterie officielle".'}}
    output_type = "string"

    def __init__(self):
        super().__init__()
        self.calls = self.tokens_in = self.tokens_out = 0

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
        return resp.output_text[:3000]


@tool
def inspect_ticketing_page(url: str) -> str:
    """Opens a web page (and up to 3 ticketing links found on it) and reports clues about
    who runs the ticketing: final URL after redirects, DNS CNAME records of the host,
    external domains the page loads scripts/iframes/links from, and 'powered by' /
    'propulsé par' mentions. Use it on the club's official website and on its
    'billetterie' page, then work out the provider from these clues.

    Args:
        url: Full URL to inspect, e.g. "https://www.sluc-nancy.com".
    """
    report, to_visit, seen = [], [url], set()
    for depth in range(2):
        next_round = []
        for u in to_visit[:4]:
            if u in seen:
                continue
            seen.add(u)
            try:
                r = requests.get(u, headers=HEADERS, timeout=12, allow_redirects=True)
            except Exception as e:
                report.append(f"- {u}: could not open ({type(e).__name__})")
                continue
            host = urlparse(r.url).hostname or ""
            cnames = _cname_chain(host)
            html = r.text
            links = re.findall(r'href=["\']([^"\'#]+)', html)
            ticket_links = []
            for href in links:
                full = urljoin(r.url, href)
                if any(w in full.lower() for w in TICKET_WORDS) and full not in ticket_links:
                    ticket_links.append(full)
            base = ".".join(host.split(".")[-2:])
            domains, mentions = _clues(html, base)
            report.append(
                f"- {u} -> final URL {r.url} (HTTP {r.status_code})\n"
                f"  CNAME chain: {cnames or 'none'}\n"
                f"  'powered by' mentions: {mentions or 'none'}\n"
                f"  external domains used by the page: {domains or 'none'}\n"
                f"  ticketing links: {ticket_links[:10]}"
            )
            if depth == 0:
                next_round += ticket_links[:3]
        to_visit = next_round
    return "\n".join(report)[:4000]


# --- the agent ---------------------------------------------------------------------------
TASK = """Find the ONLINE TICKETING PROVIDER currently used by this French sports club.
Club: {club} | Sport: {sport}

Method:
1. Find the club's official website with web_search (it is French; search in French,
   e.g. "{club} {sport} billetterie").
2. Call inspect_ticketing_page on the official site and then on its billetterie page.
   Clubs often use a white-label sub-domain (billetterie.club.fr): the CNAME, redirects,
   external domains and footers ("propulsé par", "powered by") reveal the real provider.
   Ignore generic domains (Google, Facebook, analytics, CDNs, payment processors).
3. If a domain looks like a ticketing vendor you do not know, search it to confirm
   what company it is. If the pages give nothing, search the web for clues.
Rules:
- Prefer evidence from the club's own ticketing page over news articles.
- Resale sites (StubHub, Viagogo, SeatPick...) are NOT the provider.
- provider = "none" if the club sells no tickets online; "unknown" if you cannot tell.
- Do at most 4 web searches.
Return with final_answer a Python dict with exactly these keys:
  provider (lowercase short name), provider_website (domain), ticketing_url,
  confidence ("high" = seen on the ticketing page, "medium" = from a search result,
  "low" = guess), evidence (one sentence a sales rep can check).
"""


def make_agent(search):
    model = OpenAIServerModel(model_id=AGENT_MODEL, temperature=0)
    return CodeAgent(tools=[search, inspect_ticketing_page], model=model,
                     max_steps=8, verbosity_level=0)


def run_club(row):
    club, sport = row["club_name"].strip(), row["sport"].strip()
    start = time.time()
    search = WebSearchTool()
    agent = make_agent(search)
    try:
        out = agent.run(TASK.format(club=club, sport=sport))
        out = out if isinstance(out, dict) else {"provider": "unknown", "evidence": str(out)[:300]}
    except Exception as e:
        cause = e.__cause__ or e.__context__
        print(f"--- {club} failed ---", flush=True)
        traceback.print_exception(cause or e)
        out = {"provider": "unknown", "evidence": f"error: {e}"[:300]}
    usage = agent.monitor.get_total_token_counts()
    tok_in = usage.input_tokens + search.tokens_in
    tok_out = usage.output_tokens + search.tokens_out
    cost = (tok_in / 1e6 * PRICE_IN_PER_M + tok_out / 1e6 * PRICE_OUT_PER_M
            + search.calls * PRICE_PER_SEARCH)
    result = {
        "club_name": club,
        "sport": sport,
        "provider": str(out.get("provider", "unknown")).strip().lower() or "unknown",
        "provider_website": out.get("provider_website", "") or "",
        "ticketing_url": out.get("ticketing_url", "") or "",
        "confidence": out.get("confidence", "low"),
        "evidence": str(out.get("evidence", "")).replace("\n", " "),
        "seconds": round(time.time() - start, 1),
        "est_cost_usd": round(cost, 4),
    }
    print(f"[{result['seconds']:>5}s ${result['est_cost_usd']:.3f}] {club}: {result['provider']} ({result['confidence']})", flush=True)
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
