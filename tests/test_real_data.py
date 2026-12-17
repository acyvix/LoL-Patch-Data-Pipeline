"""Regression tests on real game-file excerpts (tests/fixtures/real).
Expected verdicts are from the official patch 26.23 notes."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import diff  # noqa: E402
import extract  # noqa: E402
import load_db  # noqa: E402
import summarize  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "real"
DDRAGON_ITEMS = {"data": {"6699": {"name": "Voltaic Cyclosword", "maps": {"11": True}}}}


def load_fixture(conn, version):
    data = json.loads((FIXTURES / f"{version}.json").read_text())
    conn.execute("INSERT INTO patches (patch_version) VALUES (?)", (version,))
    rows = list(extract.extract_item_values(data, DDRAGON_ITEMS))
    for key, value in data.items():
        if key.startswith("Characters/"):
            champion = key.split("/")[1]
            rows += list(extract.extract_abilities(champion, {key: value}))
    load_db.insert_values(conn, version, rows)


def test_real_26_23_verdicts():
    conn = sqlite3.connect(":memory:")
    conn.executescript(load_db.SCHEMA)
    load_fixture(conn, "16.22.1")
    load_fixture(conn, "16.23.1")
    result = summarize.summarize(diff.compare(conn, "16.23.1", "16.22.1"), [])
    verdicts = {c["name"]: c["verdict"] for c in result["champions"]}
    verdicts.update({s["name"]: s["verdict"] for s in result["systems"]})
    assert verdicts["Syndra"] == "nerf"
    assert verdicts["Gnar"] == "buff"
    assert verdicts["Voltaic Cyclosword (6699)"] == "nerf"
    assert verdicts.get("Skarner") not in ("buff", "nerf")
