
## Next step: a dynamic database of known providers

Most of the run-to-run instability comes from naming: the same provider under its product,
brand or legal name. To fix it, keep a database of providers that grows as clubs are processed
(name, website, platform domains, legal entity), and add one step for the agent:

1. Once it has found a provider, it tries to match it with a known provider (same platform
   domain, same legal entity, or same company behind a product name).
2. If it finds a match, it answers with that provider's name.
3. If no match is found, it proposes a new provider, which is added to the database.

This keeps provider names consistent between runs, lets the workflow get better at
recognising providers over time, and still lets it find providers it has never seen.
