import gzip
import json
import sqlite3
from collections import Counter
from pathlib import Path

import checks
import diff
import extract

RAW_DIR = Path("raw")
DB_PATH = Path("champions.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS patches (
    patch_version TEXT PRIMARY KEY,
    loaded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS champions (
    champion_id TEXT PRIMARY KEY,
    champion_key INTEGER NOT NULL,
    name TEXT NOT NULL,
    title TEXT
);
-- Every field from every source, one row per patch, source, entity and field
CREATE TABLE IF NOT EXISTS game_values (
    patch_version TEXT NOT NULL REFERENCES patches(patch_version),
    source TEXT NOT NULL,
    entity TEXT NOT NULL,
    path TEXT NOT NULL,
    value TEXT NOT NULL,
    value_num REAL,
    PRIMARY KEY (patch_version, source, entity, path)
);
"""

# Data Dragon file name -> function that turns it into rows
DDRAGON_EXTRACTORS = {
    "champion.json": extract.extract_base_stats,
    "championFull.json": extract.extract_champion_full,
    "item.json": extract.extract_items,
    "runesReforged.json": extract.extract_runes,
    "summoner.json": extract.extract_summoners,
}


def load_patch(conn, version, payload):
    """Insert the patch and its champions. Re-running is safe."""
    conn.execute("INSERT OR IGNORE INTO patches (patch_version) VALUES (?)", (version,))
    for champ_id, champ in payload["data"].items():
        conn.execute(
            "INSERT OR IGNORE INTO champions "
            "(champion_id, champion_key, name, title) VALUES (?, ?, ?, ?)",
            (champ_id, int(champ["key"]), champ["name"], champ["title"]),
        )


def insert_values(conn, version, rows):
    """Insert (source, entity, path, value) rows. Returns a count per source."""
    counts = Counter()

    def records():
        for source, entity, path, value in rows:
            text, number = extract.normalize(value)
            counts[source] += 1
            yield (version, source, entity, path, text, number)

    conn.executemany("INSERT OR REPLACE INTO game_values VALUES (?, ?, ?, ?, ?, ?)", records())
    return counts


def read_json(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def load_game_values(conn, version, patch_dir, champion_payload, stats=None):
    # Start clean so a re-run reflects the current extraction rules
    conn.execute("DELETE FROM game_values WHERE patch_version = ?", (version,))
    counts = Counter()

    for name, extractor in DDRAGON_EXTRACTORS.items():
        path = patch_dir / name
        if path.exists():
            counts += insert_values(conn, version, extractor(read_json(path)))

    items_path, item_json_path = patch_dir / "cdragon_items.bin.json.gz", patch_dir / "item.json"
    if items_path.exists() and item_json_path.exists():
        rows = extract.extract_item_values(read_json(items_path), read_json(item_json_path))
        counts += insert_values(conn, version, rows)

    names = {cid.lower(): champ["name"] for cid, champ in champion_payload["data"].items()}
    for path in sorted((patch_dir / "cdragon").glob("*.bin.json.gz")):
        alias = path.name.removesuffix(".bin.json.gz")
        rows = extract.extract_abilities(names.get(alias, alias), read_json(path), stats)
        counts += insert_values(conn, version, rows)

    return counts


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)

    patch_dirs = sorted((p.parent for p in RAW_DIR.glob("*/champion.json")), key=lambda p: diff.version_key(p.name))
    for patch_dir in patch_dirs:
        version = patch_dir.name
        payload = read_json(patch_dir / "champion.json")
        load_patch(conn, version, payload)
        stats = {}
        counts = load_game_values(conn, version, patch_dir, payload, stats)
        conn.commit()
        summary = ", ".join(f"{source} {n:,}" for source, n in sorted(counts.items()))
        print(f"Loaded patch {version}: {summary}")
        if stats.get("stale_pairs"):
            print(f"  Skipped {stats['stale_pairs']:,} stale old fields that have a newer copy "
                  f"({stats.get('stale_disagree', 0):,} disagreed with it)")

    if len(patch_dirs) >= 2:
        warnings = checks.run_checks(conn, patch_dirs[-1].name, patch_dirs[-2].name)
        print("Checks: all passed" if not warnings else "Checks found problems:")
        for warning in warnings:
            print(f"  - {warning}")

    conn.close()
    print(f"Database saved to {DB_PATH}")


if __name__ == "__main__":
    main()
