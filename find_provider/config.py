"""Settings: models, prices, HTTP headers and confidence-score constants."""
import os

from dotenv import load_dotenv

load_dotenv()

AGENT_MODEL = os.getenv("AGENT_MODEL", "gpt-4.1-mini")
SEARCH_MODEL = os.getenv("SEARCH_MODEL", "gpt-4.1-mini")
# From openai.com/api/pricing.
PRICE_IN_PER_M = float(os.getenv("PRICE_IN_PER_M", "0.40"))
PRICE_OUT_PER_M = float(os.getenv("PRICE_OUT_PER_M", "1.60"))
PRICE_PER_SEARCH = float(os.getenv("PRICE_PER_SEARCH", "0.025"))

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ticketing-finder/0.1)"}
RENDER_JS = os.getenv("RENDER_JS", "auto")  # auto: only pages that need it | always | never

# Confidence score: weight of each kind of evidence. Fixed, not calibrated.
WEIGHTS = {"redirect": 0.90, "cname": 0.90, "iframe": 0.80, "form": 0.80, "hosted": 0.80,
           "named": 0.60, "script": 0.60, "link": 0.45, "named_sitewide": 0.30,
           "web_search": 0.25, "unsupported": 0.10}
BAND_HIGH, BAND_MEDIUM = 0.85, 0.60   # score >= BAND_HIGH -> high, >= BAND_MEDIUM -> medium
CONFLICT_FACTOR = 0.7                 # the flow redirects to an unexplained domain
MIN_NAME_LEN = 3                      # shorter vendor names match too much text
EMBED_KINDS = ("iframe", "script", "form")  # the three embed signals defined above

LEGAL_ENTITY_MAX_WORDS = 2

# Time limit for one block of agent code, tool calls included. The smolagents default
# (30 s) is too short for tools that download several slow pages.
CODE_TIMEOUT_SECONDS = 180

# Columns of the results CSV, left to right.
COLUMNS = ("club_name", "sport", "provider", "legal_entity", "provider_website",
           "confidence_score", "confidence", "seconds", "est_cost_usd", "signals", "evidence")
