"""Data health checks that run after every load.

They can't prove the numbers are right (only a source of truth like the
official patch notes can), but they make sure problems show up as loud
warnings instead of quietly wrong answers: a missing download, a file that
suddenly has far more or fewer values, or new field names that suggest the
game files changed format.
"""
import re

import diff
import summarize

COUNT_CHANGE_LIMIT = 0.25  # warn when a source's row count changes by more than 25%


def counts(conn, version):
    query = "SELECT source, COUNT(*) FROM game_values WHERE patch_version = ? GROUP BY source"
    return dict(conn.execute(query, (version,)).fetchall())


def shapes(conn, version, source):
    """Field names with list positions removed, e.g. "skins[3].name" -> "skins.name"."""
    query = "SELECT DISTINCT path FROM game_values WHERE patch_version = ? AND source = ?"
    return {re.sub(r"\[\d+\]", "", row[0]) for row in conn.execute(query, (version, source))}


def run_checks(conn, newer, older):
    """Return one plain-language warning per problem; an empty list means all passed."""
    warnings = []
    missing = diff.missing_sources(conn, newer, older)
    if missing:
        warnings.append(f"Only one patch has {', '.join(missing)}, so those weren't compared. "
                        "Check that the download worked.")

    new_counts, old_counts = counts(conn, newer), counts(conn, older)
    for source in sorted(set(new_counts) & set(old_counts)):
        change = (new_counts[source] - old_counts[source]) / old_counts[source]
        if abs(change) > COUNT_CHANGE_LIMIT:
            warnings.append(f"{source} has {change:+.0%} values compared with {older} "
                            f"({old_counts[source]:,} -> {new_counts[source]:,}).")

    if "abilities" in new_counts:
        query = "SELECT DISTINCT entity FROM game_values WHERE patch_version = ? AND source = ?"
        champs = {row[0] for row in conn.execute(query, (newer, "base_stats"))}
        with_abilities = {row[0] for row in conn.execute(query, (newer, "abilities"))}
        lacking = sorted(champs - with_abilities)
        if lacking:
            warnings.append(f"{len(lacking)} champions have no ability data: {', '.join(lacking[:5])}"
                            + (" ..." if len(lacking) > 5 else ""))

    harmless = 0  # new fields the verdict rules ignore anyway (other modes, unnamed fields)
    for source in sorted(set(new_counts) & set(old_counts)):
        fresh = sorted(shapes(conn, newer, source) - shapes(conn, older, source))
        ignored = [f for f in fresh if summarize.IGNORE_FOR_VERDICT.search(f)]
        harmless += len(ignored)
        fresh = [f for f in fresh if f not in ignored]
        if fresh:
            warnings.append(f"{len(fresh)} new field names in {source} (the file format may have "
                            f"changed): {', '.join(fresh[:5])}" + (" ..." if len(fresh) > 5 else ""))
    if harmless:
        warnings.append(f"{harmless} new fields for other game modes or without names; "
                        "they can't affect the results.")
    return warnings
