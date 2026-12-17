"""Find every difference in game_values between two patches."""

# Order sources so gameplay changes are listed first
SOURCE_ORDER = [
    "base_stats",
    "abilities",
    "spells",
    "items",
    "item_values",
    "items_other_modes",
    "runes",
    "summoner_spells",
    "champion_info",
]

# A source only counts if both patches have it. Without this, a source that
# failed to download for one patch would show up as thousands of changes.
DIFF_QUERY = """
SELECT n.source, n.entity, n.path, o.value, n.value, o.value_num, n.value_num,
       CASE WHEN o.value IS NULL THEN 'added' ELSE 'changed' END
FROM game_values n
LEFT JOIN game_values o
  ON o.patch_version = :old AND o.source = n.source
 AND o.entity = n.entity AND o.path = n.path
WHERE n.patch_version = :new
  AND (o.value IS NULL OR o.value <> n.value)
  AND n.source IN (SELECT DISTINCT source FROM game_values WHERE patch_version = :old)
UNION ALL
SELECT o.source, o.entity, o.path, o.value, NULL, o.value_num, NULL, 'removed'
FROM game_values o
LEFT JOIN game_values n
  ON n.patch_version = :new AND n.source = o.source
 AND n.entity = o.entity AND n.path = o.path
WHERE o.patch_version = :old
  AND n.value IS NULL
  AND o.source IN (SELECT DISTINCT source FROM game_values WHERE patch_version = :new)
"""


def version_key(version):
    """Sort patch versions numerically: 16.9.1 before 16.10.1."""
    return tuple(int(part) for part in version.split("."))


def source_rank(source):
    return SOURCE_ORDER.index(source) if source in SOURCE_ORDER else len(SOURCE_ORDER)


def compare(conn, newer, older):
    """Return a list of differences between two patches."""
    changes = []
    for row in conn.execute(DIFF_QUERY, {"new": newer, "old": older}):
        source, entity, path, old, new, old_num, new_num, kind = row
        pct = None
        if kind == "changed" and old_num not in (None, 0) and new_num is not None:
            pct = round((new_num - old_num) / abs(old_num) * 100, 1)
        changes.append({
            "source": source,
            "entity": entity,
            "path": path,
            "old": old,
            "new": new,
            "change": kind,
            "pct": pct,
            "old_num": old_num,
            "new_num": new_num,
        })
    changes.sort(key=lambda c: (source_rank(c["source"]), c["entity"], c["path"]))
    return changes


def new_entities(conn, newer, older):
    """(source, entity) pairs that exist in the newer patch only, for sources
    both patches have (a new champion, item, rune or summoner spell)."""
    query = "SELECT DISTINCT source, entity FROM game_values WHERE patch_version = ?"
    new_pairs = set(conn.execute(query, (newer,)))
    old_pairs = set(conn.execute(query, (older,)))
    shared = {s for s, _ in new_pairs} & {s for s, _ in old_pairs}
    return sorted(pair for pair in new_pairs - old_pairs if pair[0] in shared)


def missing_sources(conn, newer, older):
    """Sources present in only one of the two patches (not compared)."""
    query = "SELECT DISTINCT source FROM game_values WHERE patch_version = ?"
    new_sources = {row[0] for row in conn.execute(query, (newer,))}
    old_sources = {row[0] for row in conn.execute(query, (older,))}
    return sorted(new_sources ^ old_sources)
