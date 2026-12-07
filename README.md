# Club ticketing provider finder (smolagents)

Takes a CSV of clubs (`club_name,sport`) and writes `results.csv` with the ticketing
provider of each club.

## How it works

One smolagents `CodeAgent` per club, with three tools:

| Tool | What it does | Cost |
|---|---|---|
| `web_search` | OpenAI web search: finds the official site and billetterie page | paid (OpenAI) |
| `inspect_ticketing_page` | Opens a page and its ticketing links: redirects, DNS CNAME records, external domains, "powered by" mentions | free |
| `who_operates` | Reads a domain's homepage and legal pages to find the company behind it | free |

White-label ticketing (e.g. `billetterie.club.fr`) usually gives the provider away
through a redirect, a CNAME, a script or a "propulsé par" footer. The agent starts
with no list of providers: it works the provider out from these clues. After the run,
a confidence score is computed in Python from what the tools actually observed.
Clubs run in parallel (8 threads by default).

## Project layout

```
find_provider/
  __main__.py     command line: read the CSV, run clubs in parallel, write results
  agent.py        task prompt, agent construction, processing of one club
  tools.py        the three tools
  web.py          page download, browser rendering, DNS, clues in a page
  confidence.py   objective confidence score
  config.py       models, prices, score weights and thresholds
  utils.py        text, URL and HTML helpers
evaluate.py       scores runs against labelled clubs
clubs.csv         input
labelled.csv      expected providers, for evaluation only
```

## Run

From the repository root:

```bash
pip install -r requirements.txt
echo 'OPENAI_API_KEY=sk-...' > .env   # read automatically, ignored by git
python -m find_provider clubs.csv     # -> results.csv
```

Options: `-o other.csv`, `--workers 8`.

To render JavaScript-built pages, also run `python -m playwright install chromium`.
Without it, those pages are read as plain HTML.

Environment variables (all optional except the key):

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | (required) | OpenAI key |
| `AGENT_MODEL` | `gpt-4.1-mini` | model that drives the agent |
| `SEARCH_MODEL` | `gpt-4.1-mini` | model used for web search |
| `PRICE_IN_PER_M`, `PRICE_OUT_PER_M`, `PRICE_PER_SEARCH` | 0.40, 1.60, 0.025 | prices for the cost estimate (check openai.com/api/pricing) |
| `RENDER_JS` | `auto` | browser rendering: `auto`, `always` or `never` |

## Output columns

| Column | Meaning |
|---|---|
| `club_name`, `sport` | from the input |
| `provider` | ticketing vendor; `none` if the club sells no tickets online, `unknown` if the agent could not tell |
| `legal_entity` | company behind it (first 2 words) |
| `club_website`, `provider_website`, `ticketing_url` | links found |
| `evidence` | one sentence to check the answer |
| `confidence` | computed band: `high`, `medium`, `low`, or `n/a` for `none` |
| `confidence_score` | 0 to 1 |
| `signals` | observations behind the score, strongest first |
| `vendor_domain` | domain the observations point to |
| `conflict` | set when the flow also redirects somewhere unexplained |
| `confidence_model` | the model's own confidence, for comparison |
| `seconds`, `est_cost_usd` | time and estimated cost |

## Confidence score

Each observation has a fixed weight, set in `config.py` (e.g. redirect or CNAME 0.90,
link 0.45, web search only 0.25). They combine as `1 - product(1 - weight)`.
`high` is 0.85 or more, `medium` 0.60 or more. The weights are not calibrated.

## Evaluate

```bash
python -m find_provider clubs.csv -o run1.csv
python -m find_provider clubs.csv -o run2.csv
python evaluate.py labelled.csv run1.csv run2.csv
```

Prints accuracy, precision when the agent answers, correctness by confidence level,
cost and time per club, and the share of clubs with the same answer on both runs.
`labelled.csv` holds the 20 clubs from the brief and is used **only** for evaluation;
the agent never sees it. Add your own labelled clubs to it.
