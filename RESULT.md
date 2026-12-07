# Results' analysis

Two independent runs on the 20 labelled clubs (`labelled.csv`) `run1.csv` and `run2.csv`. 


| | Run 1 | Run 2 |
|---|---|---|
| **Cost per club** | $0.052 | $0.050 |
| **Time per club** | 26.1 s (max 39.9 s) | 22.3 s (max 29.1 s) |
| **Same answer on both runs** | 11/20 clubs (55%) same provider name; 16/20 (80%) same company; 15/20 (75%) same provider website | |

## What counts as a right answer

The provider in the output is compared with the provider in `labelled.csv`, in two ways:

- **Exact name** (`evaluate.py`): the names must match after normalisation.
- **Same company**: the agent sometimes gives a product or a legal name instead of the
  company name used in the labels. These are counted as right: Digitick = See Tickets,
  Hubber = Wetix, Eventori = Wiremind, EAS Sport = EAS, Fan Experience = FanXP,
  billetterie-club = Sulf.

`unknown` is never a right answer.

## Accuracy

| | Run 1 | Run 2 |
|---|---|---|
| Exact name (`evaluate.py`) | 10/20 (50%) | 11/20 (55%) |
| **Same company** | **16/20 (80%)** | **15/20 (75%)** |
| Answered (not `unknown`) | 19/20 | 17/20 |
| Wrong provider given | 3 (Lille, Montpellier, Paris Volley) | 2 (Montpellier, Paris Volley) |

## Is the confidence score reliable?

Same-company accuracy for each confidence band:

| Band | Run 1 | Run 2 | Both runs |
|---|---|---|---|
| high (score ≥ 0.85) | 11/12 | 9/10 | **20/22 (91%)** |
| medium (≥ 0.60) | 4/5 | 4/5 | 8/10 (80%) |
| low (< 0.60) | 1/3 | 2/5 | 3/8 (38%) |

Accuracy goes down with the band, as it should. Both wrong "high" answers are Montpellier,
whose ticketing site has a DNS alias to Eventori (Wiremind) in both runs: the label (EAS)
may be out of date. The other wrong answer in medium is Paris Volley → Shopify.

Answers that stayed the same on both runs, by band of run 1: high 5/12, medium 5/5,
low 1/3. Most of the "high" changes are the same company under two names
(Digitick / See Tickets, Hubber / Wetix, Wiremind / Eventori).

## Club by club

| Club | Expected | Run 1 (confidence) | Run 2 (confidence) |
|---|---|---|---|
| LDLC ASVEL | seetickets | digitick (high 0.98) | see tickets (high 0.96) |
| SLUC Nancy | wetix | wetix (high 0.90) | hubber (high 0.90) |
| Fos Provence Basket | seetickets | digitick (high 0.89) | see tickets (low 0.45) |
| Sharks d'Antibes | wiremind | eventori (high 0.90) | eventori (high 0.90) |
| Angers | wiremind | eventori (high 0.90) | eventori (high 0.90) |
| Lille | fanxp | p1 travel (low 0.45) | unknown |
| Montpellier | EAS | wiremind (high 0.90) | eventori (high 0.90) |
| Valenciennes | wetix | hubber (high 0.96) | wetix (medium 0.78) |
| HC Cournon d'Auvergne | sulf | billetterie-club.fr (high 0.89) | unknown |
| Pontault-Combault Handball | weezevent | weezevent (high 0.91) | weezevent (high 0.91) |
| Valence Drôme Handball | sulf | sulf (high 0.89) | unknown |
| Boxers de Bordeaux | sulf | billetterie-club (high 0.89) | billetterie-club (high 0.89) |
| Dogs de Cholet | billetweb | billetweb (medium 0.78) | billetweb (medium 0.78) |
| Ours de Villard-de-Lans | billetweb | billetweb (medium 0.60) | billetweb (high 0.89) |
| RC Toulon | fanxp | fan experience (medium 0.78) | fan experience (medium 0.78) |
| SU Agen Lot-et-Garonne | wetix | wetix (low 0.45) | wetix (high 0.90) |
| Racing Club Narbonnais | weezevent | weezevent (high 0.91) | weezevent (high 0.91) |
| Rouen Normandie Rugby | EAS | unknown | eas sport (low 0.45) |
| Arago de Sète | billetweb | billetweb (medium 0.78) | billetweb (medium 0.78) |
| Paris Volley | weezevent | shopify (medium 0.61) | shopify (medium 0.61) |

## Main errors

- **Naming:** the right platform under a product or legal name (Digitick, Hubber, Eventori,
  Fan Experience, billetterie-club). This is most of the gap between exact-name and
  same-company accuracy, and most of the run-to-run differences.
- **Website builder taken for the provider:** Paris Volley → Shopify, in both runs.
- **Weak sources:** Lille → P1 Travel in run 1 came from a hospitality listing found by web
  search (scored low).
- **Answer vs `unknown` between runs:** Cournon, Valence, Lille and Rouen. These clubs'
  ticketing sites show few clues, so one run finds the provider and the other does not.
- **Possibly outdated label:** Montpellier.

## Limits of this evaluation

20 clubs and two runs are a small sample: each club moves accuracy by 5 points, so the
figures are indicative. The same-company count relies on the name equivalences listed
above, which were checked by hand on these clubs.

## Suggestion to improve the results (not implemented)

Most of the run-to-run instability comes from naming: the same provider under its product,
brand or legal name. To fix it, keep a database of providers that grows as clubs are processed
(name, website, platform domains, legal entity), and add one step for the agent:

1. Once it has found a provider, it tries to match it with a known provider (same platform
   domain, same legal entity, or same company behind a product name).
2. If it finds a match, it answers with that provider's name.
3. If no match is found, it proposes a new provider, which is added to the database.

This keeps provider names consistent between runs, lets the workflow get better at
recognising providers over time, and still lets it find providers it has never seen.
