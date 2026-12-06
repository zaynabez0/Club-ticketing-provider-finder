# Club ticketing provider finder (smolagents)

Takes a CSV of clubs (`club_name,sport`) and writes `results.csv` with the ticketing
provider of each club.

## How it works

One smolagents `CodeAgent` per club, with two tools:

| Tool | What it does | Cost |
|---|---|---|
| `web_search` | OpenAI web search: finds the official site and billetterie page | paid (OpenAI) |
| `inspect_ticketing_page` | Opens the site and its ticketing links, follows redirects, reads DNS CNAME records, lists the external domains the page uses and any "powered by" mentions | free |

White-label ticketing (e.g. `billetterie.club.fr`) usually gives the provider away
through a redirect, a CNAME, a script or a "propulsé par" footer. The agent starts
with no list of providers: it works the provider out from these clues. The agent reports
the provider, the ticketing URL, a confidence level and one sentence of evidence.
Clubs run in parallel (8 threads by default).

## Run

```bash
pip install -r requirements.txt
echo 'OPENAI_API_KEY=sk-...' > .env   # read automatically, ignored by git
python find_provider.py clubs.csv            # -> results.csv
```

Options: `-o other.csv`, `--workers 8`.

Environment variables (all optional except the key):

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | (required) | OpenAI key |
| `AGENT_MODEL` | `gpt-4.1-mini` | model that drives the agent |
| `SEARCH_MODEL` | `gpt-4.1-mini` | model used for web search |
| `PRICE_IN_PER_M`, `PRICE_OUT_PER_M`, `PRICE_PER_SEARCH` | 0.40, 1.60, 0.025 | prices for the cost estimate (check openai.com/api/pricing) |

## Output columns

`club_name, sport, provider, provider_website, ticketing_url, confidence, evidence, seconds, est_cost_usd`

`provider` is `none` when the club sells no tickets online and `unknown` when the
agent could not tell.

## Evaluate

```bash
python find_provider.py clubs.csv -o run1.csv
python find_provider.py clubs.csv -o run2.csv
python evaluate.py labelled.csv run1.csv run2.csv
```

Prints accuracy, precision when the agent answers, correctness by confidence level,
cost and time per club, and the share of clubs with the same answer on both runs.
`labelled.csv` holds the 20 clubs from the brief and is used **only** for evaluation;
the agent never sees it. Add your own labelled clubs to it.
