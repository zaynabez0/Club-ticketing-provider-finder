# Finding a club's ticketing provider: note for the sales team

## How it works
For each club, an AI assistant does what a rep would do by hand, then the program checks how well its answer is supported.
1. **Find the club's official website** with a web search.
2. **Open the site and its "Billetterie" page** and collect technical clues:
   - where the ticket button really leads;
   - whose servers the ticketing site actually runs on, since many clubs use a provider under their own name (e.g. billetterie.club.fr);
   - ticket widgets built into the page;
   - "powered by…" mentions.
3. **Read the legal notice or terms of sale** of the ticketing site to find the company behind it.
4. **Return** the provider, its website, its company name, and one sentence of evidence a rep can check.

There is no built-in list of providers, so it can find providers nobody has heard of.

**Confidence score.** It isn't the AI's opinion. It's computed afterwards from the clues actually found, each with a fixed strength:
- ticketing site running on the provider's servers, or ticket button landing on its site: 0.9;
- ticket widget from the provider: 0.8;
- provider named on the club's ticketing or legal pages: 0.6;
- a simple link: 0.45;
- only a web search: 0.25.

Clues add up. Clues found on every page of the club's site (website builder, web agency credit) don't count, and the score drops if the ticketing flow also leads to another company. **High** = 0.85 or more, **medium** = 0.60 or more, **low** below that. In practice: trust "high", check the rest.

**On 20 clubs with a known answer:**
- The right company for 15–16 clubs per run.
- 20 of the 22 "high" answers were right. Both misses are Montpellier, whose ticketing site clearly runs on Eventori, so our reference may be out of date.
- Cost and time: about $0.05 and 26 seconds per club, so about $10 and about 11 minutes for 200 clubs.

## What didn't work
- **A list of known providers:** dropped, because it can't find new ones.
- **Letting the AI rate its own confidence:** wrong answers came back marked "high".
- **Piling on instructions** (forcing company vs brand name, extra checks): answers got worse and less stable. I went back to the simpler version.
- **Spotting ticketing links by keywords:** "shop" led to the club's merchandise store, and "abonnement" to a TV subscription (beIN Sports).
- **Trusting web search results:** resale and travel sites gave wrong providers (Lille → P1 Travel).

## Known limits
- **Names vary:** sometimes the product (Digitick, Hubber, Eventori) instead of the company (See Tickets, Wetix, Wiremind). Exact-name accuracy is only 10/20, against 15–16/20 at company level.
- **Stability:** across two runs, the same provider name for 11/20 clubs and the same company for 16/20. 4 clubs flip between an answer and "unknown" (Cournon, Valence, Lille, Rouen).
- **Website builders can mislead it:** Paris Volley came out as Shopify (medium), because its site is built on Shopify.
- **Clubs that hide their provider** (Lille, Rouen) often end up "unknown".
- **Ambiguous club names:** it can pick the wrong club. Check the website it used.
- **20 test clubs is a small sample:** treat the figures as indicative.
