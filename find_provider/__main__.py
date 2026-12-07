"""Command line entry point.

Usage:
    python -m find_provider clubs.csv            # writes results.csv
    python -m find_provider clubs.csv -o run2.csv --workers 8
"""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor

from .agent import run_club
from .config import COLUMNS


def main():
    """Read the clubs CSV, process clubs in parallel, write the results CSV."""
    p = argparse.ArgumentParser()
    p.add_argument("input_csv")
    p.add_argument("-o", "--output", default="results.csv")
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()

    with open(args.input_csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        print(f"No clubs in {args.input_csv}.")
        return
    total = 0.0
    # Rows are written in input order as soon as they are ready: a crash keeps them.
    with open(args.output, "w", newline="", encoding="utf-8") as f, \
            ThreadPoolExecutor(args.workers) as pool:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        for result in pool.map(run_club, rows):
            w.writerow(result)
            f.flush()
            total += result["est_cost_usd"]
    print(f"\n{len(rows)} clubs -> {args.output} | est. cost ${total:.2f} "
          f"(${total / len(rows):.3f}/club)")


if __name__ == "__main__":
    main()
