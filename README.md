# Club ticketing provider finder

Takes a CSV of clubs (`club_name,sport`) and writes `results.csv` with the ticketing
provider of each club.

See [NOTE.md](NOTE.md), a note on how the tool works, how
far to trust its confidence levels, and the limits I identified.

## How it works

One smolagents `CodeAgent` per club, with three tools:

| Tool | What it does |
|---|---|
| `web_search` | OpenAI web search: finds the official site and billetterie page |
| `inspect_ticketing_page` | Opens a page and its ticketing links: redirects, DNS CNAME records, external domains, "powered by" mentions |
| `who_operates` | Reads a domain's homepage and legal pages to find the company behind it |

White-label ticketing usually gives the provider away through a redirect, a CNAME, a script or a "propulsé par" footer. The agent starts with no list of providers: it works the provider out from these clues. After the run,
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
  config.py       models, prices, score weights, time limit, output columns
  utils.py        text, URL and HTML helpers
evaluate.py       scores a run against labelled clubs
consistency.py    compares the answers of two runs
Results.md        results of two runs on the labelled clubs
clubs.csv         input
labelled.csv      expected providers, for evaluation only
NOTE.md           note for the sales team
```

## Run

From the repository root:

```bash
pip install -r requirements.txt
echo 'OPENAI_API_KEY=sk-...' > .env
python -m find_provider clubs.csv     # -> outputs results.csv by default
```

Options:

| Option | Default | Meaning |
|---|---|---|
| `-o FILE` | `results.csv` | output file, e.g. `-o run1.csv` |
| `--workers N` | `8` | number of clubs processed in parallel, e.g. `--workers 6` |

Example: `python -m find_provider clubs.csv -o run1.csv --workers 6`

To render JavaScript-built pages, also run `python -m playwright install chromium`.
Without it, those pages are read as plain HTML.

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | (required) | OpenAI key |
| `AGENT_MODEL` | `gpt-4.1-mini` | model that drives the agent |
| `SEARCH_MODEL` | `gpt-4.1-mini` | model used for web search |
| `PRICE_IN_PER_M`, `PRICE_OUT_PER_M`, `PRICE_PER_SEARCH` | 0.40, 1.60, 0.025 | prices for the cost estimate (from openai.com/api/pricing) |
| `RENDER_JS` | `auto` | browser rendering: `auto`, `always` or `never` |

Each block of code the agent runs, tool calls included, may take up to
`CODE_TIMEOUT_SECONDS` (180 s, in `config.py`; the smolagents default is 30 s).

## Output columns

| Column | Meaning |
|---|---|
| `club_name`, `sport` | from the input |
| `provider` | ticketing vendor; `none` if the club sells no tickets online, `unknown` if the agent could not tell |
| `legal_entity` | company behind it (first 2 words) |
| `provider_website` | the vendor's website |
| `confidence_score` | computed score, 0 to 1 |
| `confidence` | its band: `high`, `medium`, `low`, or `n/a` for `none` |
| `seconds`, `est_cost_usd` | time and estimated cost |
| `signals` | observations behind the score, strongest first |
| `evidence` | one sentence to check the answer |

## Confidence score

Each observation has a fixed weight, set in `config.py` (e.g. redirect or CNAME 0.90,
link 0.45, web search only 0.25). They combine as `1 - product(1 - weight)`, and the score is lowered when the flow also
redirects somewhere unexplained.
`high` is 0.85 or more, `medium` 0.60 or more. The weights are not calibrated.

## Evaluation and consistency

The results of two runs on the 20 labelled clubs (accuracy, confidence, cost, time,
consistency) are in [Results.md](Results.md).

**Evaluation against labelled data**

```bash
python -m find_provider clubs.csv -o run1.csv
python evaluate.py labelled.csv run1.csv # labelled.csv is the labelled data
```

Prints accuracy, precision when the agent answers, correctness by confidence level,
and cost and time per club.

**Consistency between 2 runs**

```bash
python -m find_provider clubs.csv -o run2.csv
python consistency.py run1.csv run2.csv
```

Prints the share of clubs with the same provider and provider website on both runs,
agreement by confidence band, and the clubs whose answers differ.
