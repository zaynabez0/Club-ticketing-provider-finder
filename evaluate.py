"""Score a run against labelled clubs.

    python evaluate.py labelled.csv run.csv

Prints accuracy, how often the agent says "unknown", precision when it does answer,
the answer confidence vs. correctness, and cost and time per club.
"""
import csv
import sys
from collections import Counter


def norm(p: str) -> str:
    p = (p or "").strip().lower().replace(" ", "").replace("-", "")
    return {"eventori": "wiremind", "hubberpro": "wetix", "seeticket": "seetickets"}.get(p, p)


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        return {r["club_name"].strip(): r for r in csv.DictReader(f)}


def score(gold, run, label):
    n = len(gold)
    right = answered = right_answered = 0
    by_conf = Counter()
    errors = []
    for club, g in gold.items():
        r = run.get(club, {})
        pred, exp = norm(r.get("provider")), norm(g["expected_provider"])
        ok = pred == exp
        right += ok
        if pred not in ("unknown", ""):
            answered += 1
            right_answered += ok
        by_conf[(r.get("confidence", "?"), ok)] += 1
        if not ok:
            errors.append(f"    {club}: expected {exp}, got {pred} — {r.get('evidence', '')[:90]}")
    secs = [float(r["seconds"]) for r in run.values()]
    cost = [float(r["est_cost_usd"]) for r in run.values()]
    print(f"\n== {label}")
    print(f"  accuracy           {right}/{n} = {right / n:.0%}")
    print(f"  answered (not unknown) {answered}/{n}; precision when answered "
          f"{right_answered / max(answered, 1):.0%}")
    for conf in ("high", "medium", "low"):
        ok, ko = by_conf[(conf, True)], by_conf[(conf, False)]
        if ok + ko:
            print(f"  confidence={conf:<6} {ok}/{ok + ko} correct")
    print(f"  time per club      {sum(secs) / len(secs):.1f}s (wall time is lower: runs in parallel)")
    print(f"  cost per club      ${sum(cost) / len(cost):.3f}  -> 200 clubs ≈ ${200 * sum(cost) / len(cost):.2f}")
    print("  errors:\n" + "\n".join(errors) if errors else "  no errors")


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: python evaluate.py labelled.csv run.csv")
    score(load(sys.argv[1]), load(sys.argv[2]), sys.argv[2])


if __name__ == "__main__":
    main()
