# Note for the sales manager

## How it works
An AI agent follows these steps:
1. **Find the club's official website** with a web search.
2. **Open the site and its ticketing page** and collect technical clues:
   - where the ticket button really leads;
   - whose servers the ticketing site actually runs on, since many clubs use a provider under their own name;
   - ticket widgets built into the page;
   - "powered by…" mentions.
3. **Read the legal notice or terms of sale** of the ticketing site to find the company behind it.
4. **Return** the provider, its website, its company name, and one sentence of evidence a rep can check.

**Confidence score.** is computed afterwards from the clues actually found, each with a fixed weight:
- ticketing site running on the provider's servers, or ticket button landing on its site: 0.9;
- ticket widget from the provider: 0.8;
- provider named on the club's ticketing or legal pages: 0.6;
- a simple link: 0.45;
- only a web search: 0.25.

Clues add up. Clues found on every page of the club's site (website builder, web agency credit) don't count, and the score drops if the ticketing flow also leads to another company. 
**High** = 0.85 or more, **medium** = 0.60 or more, **low** below that. 
In practice I recommend to trust "high" and check the rest.

## Reading the results file
- **`evidence`:** one sentence from the agent saying what it found and where.
- **`signals`:** the clues behind the confidence score, strongest first (e.g. `cname+link`):
  - `redirect`: the club's ticket button lands on the provider's site;
  - `cname`: the club's ticketing address runs on the provider's servers;
  - `iframe` / `form`: the club's ticketing page shows a ticket box, or sends the order, from the provider;
  - `hosted`: the club links to its own ticketing page on the provider's site;
  - `script`: the club's ticketing page loads the provider's code;
  - `named`: the club's ticketing or legal pages name the provider;
  - `link`: a club page links to the provider's site;
  - `named_sitewide`: the provider's name is on every page (often the web agency's credit, so weak);
  - `web_search`: only a web search result names the provider;
  - `unsupported`: nothing seen supports the answer.

## What didn't work
- **A list of known providers:** dropped, because it can't find new ones.
- **Letting the AI rate its own confidence:** wrong answers came back marked "high".
- **Piling on instructions** (forcing company vs brand name, extra checks): answers got worse and less stable. I went back to the simpler version.
- **Spotting ticketing links by keywords:** "shop" led to the club's merchandise store, and "abonnement" to a TV subscription (beIN Sports).
- **Trusting web search results:** resale and travel sites gave wrong providers (Lille → P1 Travel).

## Known limits (based evaluating the 20 labelled clubs)
- **Names vary:** sometimes the product (Digitick, Hubber, Eventori) instead of the company (See Tickets, Wetix, Wiremind). Exact-name accuracy is only 10/20, against 15–16/20 at company level.
- **Stability:** across two runs, the same provider name for 11/20 clubs and the same company for 16/20. 4 clubs flip between an answer and "unknown" (Cournon, Valence, Lille, Rouen).
- **Website builders can mislead it:** Paris Volley came out as Shopify (medium), because its site is built on Shopify.
- **Clubs that hide their provider** (Lille, Rouen) often end up "unknown".
- **Ambiguous club names:** it can pick the wrong club.
