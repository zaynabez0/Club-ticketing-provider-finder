"""The agent: its task prompt, its construction, and the processing of one club."""
import time
import traceback

from smolagents import CodeAgent, OpenAIServerModel

from .confidence import score_confidence
from .config import (AGENT_MODEL, LEGAL_ENTITY_MAX_WORDS, PRICE_IN_PER_M, PRICE_OUT_PER_M,
                     PRICE_PER_SEARCH)
from .tools import (InspectTool, WebSearchTool, WhoOperatesTool, inspect_ticketing_page,
                    who_operates)
from .utils import _first_words, _text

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
    """Build the CodeAgent and its three tools."""
    model = OpenAIServerModel(model_id=AGENT_MODEL, temperature=0)
    return CodeAgent(tools=[search, inspect, who], model=model,
                     max_steps=8, verbosity_level=0)


def run_club(row):
    """Run the agent on one CSV row and return the output row, with its score."""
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
