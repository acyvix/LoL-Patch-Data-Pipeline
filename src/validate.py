"""Check the dashboard's buff/nerf verdicts against changes typed in from the
official patch notes (expected/<patch>.csv). Prints what matched, what got
the wrong verdict, what was missed, and what was found that the notes don't
list for Summoner's Rift."""
import csv
import re
import sqlite3
import sys
from pathlib import Path

import diff
import summarize

DB_PATH = Path("champions.db")


def main():
    conn = sqlite3.connect(DB_PATH)
    patches = sorted((r[0] for r in conn.execute("SELECT patch_version FROM patches")), key=diff.version_key)
    if len(patches) < 2:
        sys.exit("Load two patches first.")
    newer, older = patches[-1], patches[-2]
    expected_path = Path("expected") / f"{newer}.csv"
    if not expected_path.exists():
        sys.exit(f"No expected file at {expected_path}")

    summary = summarize.summarize(diff.compare(conn, newer, older), diff.new_entities(conn, newer, older))
    found = {c["name"]: c["verdict"] for c in summary["champions"] if c["verdict"] != "updated"}
    changes = diff.compare(conn, newer, older)
    details = {c["name"]: c["detail"] for c in summary["champions"]}
    details.update({re.sub(r" \(\d+\)$", "", s["name"]): s["detail"] for s in summary["systems"]})
    found.update({re.sub(r" \(\d+\)$", "", s["name"]): s["verdict"] for s in summary["systems"]
                  if s["source"] == "items" and s["verdict"] != "updated"})

    with expected_path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(line for line in f if not line.startswith("#")))

    matched, wrong, missed = [], [], []
    for row in rows:
        got = found.get(row["name"])
        if got == row["verdict"]:
            matched.append(row["name"])
        elif got:
            wrong.append(f"{row['name']} (expected {row['verdict']}, got {got})")
        else:
            missed.append(f"{row['name']} ({row['verdict']})")
    extra = sorted(set(found) - {r["name"] for r in rows})

    print(f"Patch {newer} vs official notes: {len(matched)}/{len(rows)} correct "
          f"({len(matched) / len(rows):.0%})")
    print(f"  Correct: {', '.join(matched) or '-'}")
    print(f"  Wrong verdict: {', '.join(wrong) or '-'}")
    print(f"  Missed: {', '.join(missed) or '-'}")
    for row in rows:
        got = found.get(row["name"])
        if got and got != row["verdict"]:
            want = {"buff": 1, "nerf": -1}.get(row["verdict"])
            odd = [line["text"] for line in details.get(row["name"], [])
                   if want is not None and line["dir"] == -want]
            if odd:
                print(f"  Why {row['name']} differs: {'; '.join(odd[:4])}")
    for row in rows:
        if row["name"] not in found:
            rows_for = [c for c in changes if re.sub(r" \(\d+\)$", "", c["entity"]) == row["name"]]
            if rows_for:
                sample = "; ".join(f"{c['source']} {c['path']} [{c['change']}]" for c in rows_for[:4])
                print(f"  Data has for {row['name']}: {sample}")
            else:
                print(f"  Data has no changes for {row['name']} (not in these files)")
    conn.close()
    print(f"  Not in the notes ({len(extra)}): {', '.join(extra[:15]) or '-'}"
          + (" ..." if len(extra) > 15 else ""))


if __name__ == "__main__":
    main()
