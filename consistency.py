"""How often does the same club get the same answer on two runs?

    python consistency.py run_a.csv run_b.csv
"""
import csv
import re
import sys


def norm(value: str) -> str:
    """'See Tickets' -> 'seetickets'; 'https://www.Wetix.fr/' -> 'wetixfr'."""
    v = (value or "").lower().strip()
    v = re.sub(r"^https?://", "", v).removeprefix("www.").rstrip("/")
    return re.sub(r"[^a-z0-9]", "", v)


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        return {r["club_name"].strip(): r for r in csv.DictReader(f)}


def main():
    a, b = load(sys.argv[1]), load(sys.argv[2])
    clubs = sorted(set(a) & set(b))
    same_provider = [c for c in clubs if norm(a[c]["provider"]) == norm(b[c]["provider"])]
    same_website = [c for c in clubs
                    if norm(a[c].get("provider_website")) == norm(b[c].get("provider_website"))]
    both_unknown = [c for c in same_provider if norm(a[c]["provider"]) in ("unknown", "")]
    n = len(clubs)

    print(f"Clubs in both runs: {n}")
    print(f"Same provider:          {len(same_provider)}/{n} = {len(same_provider) / n:.0%}"
          f"  (of which unknown both times: {len(both_unknown)})")
    print(f"Same provider (named):  {len(same_provider) - len(both_unknown)}/{n} = "
          f"{(len(same_provider) - len(both_unknown)) / n:.0%}")
    print(f"Same provider_website:  {len(same_website)}/{n} = {len(same_website) / n:.0%}")

    if "confidence" in a[clubs[0]]:
        print("\nAgreement by confidence band (run A):")
        for band in ("high", "medium", "low"):
            sel = [c for c in clubs if a[c].get("confidence") == band]
            if sel:
                ok = sum(c in same_provider for c in sel)
                print(f"  {band:<7} {ok}/{len(sel)} same answer")

    diff = [c for c in clubs if c not in same_provider]
    print(f"\nDifferent answers ({len(diff)}):")
    for c in diff:
        print(f"  {c}: {a[c]['provider']} ({a[c].get('provider_website', '')}) "
              f"vs {b[c]['provider']} ({b[c].get('provider_website', '')})")


if __name__ == "__main__":
    main()