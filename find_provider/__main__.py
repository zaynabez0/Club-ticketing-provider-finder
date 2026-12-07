"""Command line entry point.

Usage:
    python -m find_provider clubs.csv            # writes results.csv
    python -m find_provider clubs.csv -o run2.csv --workers 8
"""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor

from .agent import run_club


def main():
    """Read the clubs CSV, process clubs in parallel, write the results CSV."""
    p = argparse.ArgumentParser()
    p.add_argument("input_csv")
    p.add_argument("-o", "--output", default="results.csv")
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()

    with open(args.input_csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(run_club, rows))
    with open(args.output, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)
    total = sum(r["est_cost_usd"] for r in results)
    print(f"\n{len(results)} clubs -> {args.output} | est. cost ${total:.2f} "
          f"(${total / len(results):.3f}/club)")


if __name__ == "__main__":
    main()
