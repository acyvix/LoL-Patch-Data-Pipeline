import argparse
import csv
import sqlite3
from collections import Counter
from pathlib import Path

import diff

DB_PATH = Path("champions.db")


def short(value, width=50):
    if value is None:
        return "-"
    value = " ".join(str(value).split())
    return value if len(value) <= width else value[: width - 3] + "..."


def main():
    parser = argparse.ArgumentParser(description="List every difference between two patches")
    parser.add_argument("newer")
    parser.add_argument("older")
    parser.add_argument("--source", help="only show one source, e.g. abilities or items")
    parser.add_argument("--limit", type=int, default=40, help="rows to print per source")
    parser.add_argument("--csv", help="also write every difference to this CSV file")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    changes = diff.compare(conn, args.newer, args.older)
    skipped = diff.missing_sources(conn, args.newer, args.older)
    conn.close()

    if args.source:
        changes = [c for c in changes if c["source"] == args.source]

    printed = Counter()
    for c in changes:
        printed[c["source"]] += 1
        if printed[c["source"]] > args.limit:
            continue
        if printed[c["source"]] == 1:
            print(f"\n== {c['source']} ==")
        pct = f" ({c['pct']:+}%)" if c["pct"] is not None else ""
        print(
            f"{short(c['entity'], 25):25} {short(c['path'], 45):45} "
            f"{short(c['old'], 20)} -> {short(c['new'], 20)}{pct} [{c['change']}]"
        )

    print("\nSummary:")
    for source, count in printed.items():
        hidden = f" (showing {args.limit})" if count > args.limit else ""
        print(f"  {source}: {count} differences{hidden}")
    print(f"{len(changes)} differences between {args.older} and {args.newer}")
    if skipped:
        print(f"Not compared (only in one patch): {', '.join(skipped)}")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(changes[0]) if changes else ["source"])
            writer.writeheader()
            writer.writerows(changes)
        print(f"Wrote {args.csv}")


if __name__ == "__main__":
    main()
