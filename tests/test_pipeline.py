import gzip
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import diff  # noqa: E402
import extract  # noqa: E402
import load_db  # noqa: E402


def champion_json(hp=590.0):
    return {"data": {"Ahri": {"key": "103", "name": "Ahri", "title": "the Nine-Tailed Fox",
                              "stats": {"hp": hp, "attackrange": 550.0}}}}


def champion_full(q_cooldown=7):
    return {"data": {"Ahri": {
        "name": "Ahri", "tags": ["Mage"], "image": {"full": "Ahri.png"},
        "stats": {"hp": 590.0},
        "spells": [{"id": "AhriQ", "cooldown": [q_cooldown, 7, 7], "cooldownBurn": "7",
                    "effect": [None, [40, 65]], "image": {"full": "AhriQ.png"}}],
        "passive": {"name": "Essence Theft", "description": "Heals."},
    }}}


def item_json(gold=3400):
    return {"data": {"3031": {"name": "Infinity Edge", "gold": {"total": gold},
                              "stats": {"FlatPhysicalDamageMod": 65},
                              "image": {"full": "3031.png"}}}}


def ahri_bin(base_damage=40.0):
    return {
        "Characters/Ahri/CharacterRecords/Root": {"__type": "CharacterRecord", "baseHP": 590.0},
        "Characters/Ahri/Spells/AhriQAbility/AhriQ": {
            "__type": "SpellObject",
            "mSpell": {
                "cooldownTime": [7.0, 7.0],
                "mDataValues": [
                    {"mName": "BaseDamage", "mValues": [base_damage, 65.0]},
                    {"mName": "APRatio", "mValues": [0.4000000059604645]},
                ],
                "mParticleName": "Ahri_Q_Orb",
                "mImgIconName": "ASSETS/Characters/Ahri/HUD/Icons2D/Ahri_Q.dds",
            },
        },
        "Characters/Ahri/Skins/Skin0": {"skinScale": 1.0},
    }


def test_normalize_rounds_float_noise():
    assert extract.normalize(0.4000000059604645) == ("0.4", 0.4)
    assert extract.normalize(550.0) == ("550", 550.0)
    assert extract.normalize(True) == ("true", None)
    assert extract.normalize("text") == ("text", None)


def test_flatten_paths_and_named_lists():
    data = {"a": {"b": [1, 2]}, "vals": [{"mName": "X", "mValues": [3]}], "none": None}
    assert extract.flatten(data) == [("a.b[0]", 1), ("a.b[1]", 2), ("vals.X.mValues[0]", 3)]


def test_champion_full_skips_images_and_burn_fields():
    rows = list(extract.extract_champion_full(champion_full()))
    paths = {(source, path) for source, _, path, _ in rows}
    assert ("spells", "Q.cooldown[0]") in paths
    assert ("spells", "Q.effect[1][0]") in paths
    assert ("spells", "passive.description") in paths
    assert ("champion_info", "tags[0]") in paths
    assert not any("image" in p or "Burn" in p for _, p in paths)
    assert not any(source == "champion_info" and p.startswith("stats") for source, p in paths)


def test_abilities_keep_spells_and_records_only():
    rows = list(extract.extract_abilities("Ahri", ahri_bin()))
    paths = {path for _, _, path, _ in rows}
    assert "CharacterRecords/Root.baseHP" in paths
    assert "Spells/AhriQAbility/AhriQ.mSpell.mDataValues.BaseDamage.mValues[0]" in paths
    assert not any("Skins" in p or "Particle" in p or "Icon" in p or "__type" in p for p in paths)


def write_patch(root, version, hp, gold, base_damage, with_abilities=True):
    patch = root / version
    patch.mkdir(parents=True)
    (patch / "champion.json").write_text(json.dumps(champion_json(hp)))
    (patch / "championFull.json").write_text(json.dumps(champion_full()))
    (patch / "item.json").write_text(json.dumps(item_json(gold)))
    if with_abilities:
        (patch / "cdragon").mkdir()
        with gzip.open(patch / "cdragon" / "ahri.bin.json.gz", "wt", encoding="utf-8") as f:
            json.dump(ahri_bin(base_damage), f)
    return patch


def load(conn, patch_dir):
    payload = json.loads((patch_dir / "champion.json").read_text())
    load_db.load_patch(conn, patch_dir.name, payload)
    load_db.load_game_values(conn, patch_dir.name, patch_dir, payload)


def make_db():
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(load_db.SCHEMA)
    return conn


def test_compare_finds_changes_across_sources(tmp_path):
    conn = make_db()
    load(conn, write_patch(tmp_path, "16.22.1", hp=590, gold=3400, base_damage=40))
    load(conn, write_patch(tmp_path, "16.23.1", hp=600, gold=3450, base_damage=45))

    changes = diff.compare(conn, "16.23.1", "16.22.1")
    found = {(c["source"], c["entity"], c["path"], c["old"], c["new"]) for c in changes}
    assert found == {
        ("base_stats", "Ahri", "hp", "590", "600"),
        ("items", "Infinity Edge (3031)", "gold.total", "3400", "3450"),
        ("abilities", "Ahri", "Spells/AhriQAbility/AhriQ.mSpell.mDataValues.BaseDamage.mValues[0]",
         "40", "45"),
    }
    assert changes[0]["source"] == "base_stats"
    gold = next(c for c in changes if c["source"] == "items")
    assert gold["pct"] == 1.5


def test_compare_reports_added_and_removed(tmp_path):
    conn = make_db()
    old = write_patch(tmp_path, "16.22.1", hp=590, gold=3400, base_damage=40)
    new = write_patch(tmp_path, "16.23.1", hp=590, gold=3400, base_damage=40)
    items = json.loads((new / "item.json").read_text())
    items["data"]["9999"] = {"name": "New Item", "gold": {"total": 100}}
    del items["data"]["3031"]["stats"]
    (new / "item.json").write_text(json.dumps(items))
    load(conn, old)
    load(conn, new)

    kinds = {(c["entity"], c["change"]) for c in diff.compare(conn, "16.23.1", "16.22.1")}
    assert ("New Item (9999)", "added") in kinds
    assert ("Infinity Edge (3031)", "removed") in kinds


def test_source_missing_from_one_patch_is_not_compared(tmp_path):
    conn = make_db()
    load(conn, write_patch(tmp_path, "16.22.1", hp=590, gold=3400, base_damage=40))
    load(conn, write_patch(tmp_path, "16.23.1", hp=590, gold=3400, base_damage=40,
                           with_abilities=False))

    assert diff.compare(conn, "16.23.1", "16.22.1") == []
    assert diff.missing_sources(conn, "16.23.1", "16.22.1") == ["abilities"]


def test_reloading_a_patch_is_idempotent(tmp_path):
    conn = make_db()
    patch = write_patch(tmp_path, "16.22.1", hp=590, gold=3400, base_damage=40)
    load(conn, patch)
    first = conn.execute("SELECT COUNT(*) FROM game_values").fetchone()[0]
    load(conn, patch)
    assert conn.execute("SELECT COUNT(*) FROM game_values").fetchone()[0] == first


import summarize  # noqa: E402


def change(path, old, new, source="abilities", entity="Ahri", kind="changed"):
    return {"source": source, "entity": entity, "path": path, "old": str(old), "new": str(new),
            "change": kind, "pct": None, "old_num": old, "new_num": new}


def test_direction_respects_lower_is_better_fields():
    assert summarize.direction(change("Spells/A/AhriQ.mSpell.mDataValues.BaseDamage.mValues[0]", 40, 45)) == 1
    assert summarize.direction(change("Spells/A/AhriQ.mSpell.cooldownTime[0]", 7, 6)) == 1
    assert summarize.direction(change("Q.cost[0]", 50, 60, source="spells")) == -1
    assert summarize.direction(change("gold.total", 3400, 3450, source="items")) == -1
    assert summarize.direction(change("gold.sell", 2380, 2415, source="items")) == 0
    assert summarize.direction(change("hp", 600, 590, source="base_stats")) == -1


def test_summary_groups_champions_systems_and_new():
    changes = [
        change("attackrange", 525, 550, source="base_stats", entity="Azir"),
        change("hp", 600, 590, source="base_stats", entity="Ahri"),
        change("Spells/A/AhriQ.mSpell.mDataValues.BaseDamage.mValues[0]", 40, 45),
        change("Spells/A/AhriQ.mSpell.mDataValues.BaseDamage.mValues[1]", 65, 70),
        change("gold.total", 3400, 3300, source="items", entity="Infinity Edge (3031)"),
        {"source": "champion_info", "entity": "Ahri", "path": "skins[12].name", "old": None,
         "new": "Star Guardian Ahri", "change": "added", "pct": None, "old_num": None, "new_num": None},
    ]
    result = summarize.summarize(changes, [("items", "New Item (9999)")])
    verdicts = {c["name"]: c["verdict"] for c in result["champions"]}
    assert verdicts == {"Azir": "buff", "Ahri": "adjusted"}
    ahri = next(c for c in result["champions"] if c["name"] == "Ahri")
    assert any(line["text"] == "Q · Base damage: 40 → 45 (2 ranks)" for line in ahri["lines"])
    assert result["systems"][0]["verdict"] == "buff"
    kinds = {(n["kind"], n["name"]) for n in result["new"]}
    assert kinds == {("skin", "Star Guardian Ahri"), ("items", "New Item (9999)")}
    assert summarize.verdict([change("description", 1, 1, kind="added")]) == "updated"


def test_newer_cdragon_lists_are_keyed_by_name():
    data = {"DataValues": [{"name": "AttackSpeed", "values": [0.5, 0.6]}]}
    rows = extract.flatten(data, "AzirW.mSpell", extract.cdragon_skip, ("mName", "name"))
    assert rows == [("AzirW.mSpell.DataValues.AttackSpeed.values[0]", 0.5),
                    ("AzirW.mSpell.DataValues.AttackSpeed.values[1]", 0.6)]


def test_ability_labels_are_readable_and_arena_is_separate():
    path = "Spells/AzirWAbility/AzirW.mSpell.DataValues.AttackSpeed.values[2]"
    arena = "Spells/ChogathRAbility/Feast.mSpell.DataValuesModeOverride.cherry.SpellDataValues.BaseDamage.values[0]"
    line = summarize.highlight_lines([change(path, 0.5, 0.6)], 1)[0]
    assert line["text"] == "W · Attack speed: 0.5 → 0.6"
    arena_change = change(arena, 100, 300, entity="Cho'Gath")
    assert summarize.direction(arena_change) == 0
    assert "(Arena only)" in summarize.highlight_lines([arena_change], 1)[0]["text"]


def test_chromas_are_counted_under_their_skin():
    items = summarize.group_skins(
        {"Neeko": {5: "Cafe Cuties Neeko", 6: "Cafe Cuties Neeko (Ruby)", 7: "Cafe Cuties Neeko (Obsidian)"},
         "Ahri": {3: "Arcana Ahri (Pearl)"}},
        {},
    )
    assert {(i["kind"], i["name"], i["chromas"]) for i in items} == {
        ("skin", "Cafe Cuties Neeko", 2), ("chroma", "Arcana Ahri", 1)}


def test_formula_ratios_count_and_read_well():
    path = "Spells/GnarQAbility/GnarQ.mSpell.mSpellCalculations.TotalDamage.mFormulaParts[1].mCoefficient"
    gnar = change(path, 1.25, 1.35, entity="Gnar")
    assert summarize.direction(gnar) == 1
    assert summarize.short_label(gnar) == "Q · Total damage ratio"


def test_one_odd_rank_does_not_drive_the_headline():
    base = "Spells/KSanteWAbility/KSanteW.mSpell.DataValues.BaseDamage.values"
    rows = [change(f"{base}[0]", 60, 20, entity="K'Sante")] + [
        change(f"{base}[{i}]", old, new, entity="K'Sante")
        for i, (old, new) in enumerate([(45, 45), (75, 85), (105, 125), (135, 165), (165, 205)], start=1)]
    for r in rows:
        r["pct"] = round((r["new_num"] - r["old_num"]) / r["old_num"] * 100, 1)
    result = summarize.headline(rows)
    assert result["pct"] > 0
    assert summarize.verdict(rows) == "buff"


def test_numbers_inside_item_text_count():
    text_change = {"source": "items", "entity": "Voltaic Cyclosword (6699)", "path": "description",
                   "old": "Firmament deals 9% current health", "new": "Firmament deals 8% current health",
                   "change": "changed", "pct": None, "old_num": None, "new_num": None}
    reworded = {**text_change, "new": "Firmament now deals bonus damage"}
    result = summarize.summarize([text_change, reworded], [])
    item = result["systems"][0]
    assert item["verdict"] == "nerf"
    assert item["lines"][0]["text"] == "Description: 9 → 8 (in its text)"
    assert summarize.with_text_numbers(reworded) is reworded


def test_mana_cost_segment_is_lower_is_better():
    syndra = change("Spells/SyndraEAbility/SyndraE.mSpell.mana.Values[1]", 50, 60, entity="Syndra")
    assert summarize.direction(syndra) == -1
    assert "Values" not in summarize.short_label(syndra)


def test_arena_only_items_are_kept_separately():
    data = {"data": {"1": {"name": "Rift Item", "maps": {"11": True, "30": False}},
                     "2": {"name": "Arena Item", "maps": {"11": False, "30": True}}}}
    sources = {entity: source for source, entity, _, _ in extract.extract_items(data)}
    assert sources == {"Rift Item (1)": "items", "Arena Item (2)": "items_other_modes"}


def test_mana_values_field_is_a_cost_but_mana_restore_is_not():
    syndra = change("Spells/SyndraEAbility/SyndraE.mSpell.manaValues[1]", 50, 60, entity="Syndra")
    assert summarize.direction(syndra) == -1
    assert summarize.short_label(syndra) == "E · Cost"
    assert summarize.highlight_lines([syndra], 1)[0]["text"] == "E · Cost: 50 → 60"
    restore = change("Spells/AnnieWAbility/AnnieW.mSpell.DataValues.ManaRestore.values[0]", 20, 30)
    assert summarize.direction(restore) == 1


def test_stale_old_field_is_dropped_when_newer_exists():
    spell = {"mana": [50, 50], "manaValues": {"values": [60, 60]}, "cooldownTime": [15], "Cooldown": {"values": [15]}}
    clean, disagree = extract.drop_stale_fields({"mSpell": spell})
    assert set(clean["mSpell"]) == {"manaValues", "Cooldown"}
    assert disagree == 1


def test_old_field_kept_when_alone():
    clean, disagree = extract.drop_stale_fields({"mSpell": {"mana": [50]}})
    assert clean == {"mSpell": {"mana": [50]}} and disagree == 0


def items_bin(melee):
    return {"Items/6699": {"mItemDataClient": {"mItemIconTexturePath": "x.dds"},
                           "mDataValues": [{"mName": "PercentCurrentHPMelee", "mValue": melee}]},
            "Items/226699": {"mDataValues": [{"mName": "PercentCurrentHPMelee", "mValue": 50}]}}


VOLTAIC_DD = {"data": {"6699": {"name": "Voltaic Cyclosword", "maps": {"11": True}},
                       "226699": {"name": "Voltaic Cyclosword", "maps": {"11": False}}}}


def test_item_values_only_for_rift_items():
    rows = list(extract.extract_item_values(items_bin(9), VOLTAIC_DD))
    assert {(s, e, p) for s, e, p, _ in rows} == {
        ("item_values", "Voltaic Cyclosword (6699)", "mDataValues.PercentCurrentHPMelee.mValue")}


def test_item_values_merge_with_items():
    def num(old, new, source, path):
        return {"source": source, "entity": "Voltaic Cyclosword (6699)", "path": path,
                "old": str(old), "new": str(new), "change": "changed",
                "pct": round((new - old) / old * 100, 1), "old_num": old, "new_num": new}
    wording = {"source": "items", "entity": "Voltaic Cyclosword (6699)", "path": "plaintext",
               "old": "Energized attacks", "new": "Energized attacks hit hard", "change": "changed",
               "pct": None, "old_num": None, "new_num": None}
    changes = [num(9, 8, "item_values", "mDataValues.PercentCurrentHPMelee.mValue"), wording]
    systems = summarize.summarize(changes, [])["systems"]
    assert len(systems) == 1
    assert systems[0]["verdict"] == "nerf" and systems[0]["count"] == 2


import checks  # noqa: E402


def test_checks_pass_on_matching_patches(tmp_path):
    conn = make_db()
    load(conn, write_patch(tmp_path, "16.22.1", hp=590, gold=3400, base_damage=40))
    load(conn, write_patch(tmp_path, "16.23.1", hp=600, gold=3450, base_damage=45))
    assert checks.run_checks(conn, "16.23.1", "16.22.1") == []


def test_checks_flag_missing_source_and_jumps(tmp_path):
    conn = make_db()
    load(conn, write_patch(tmp_path, "16.22.1", hp=590, gold=3400, base_damage=40))
    new = write_patch(tmp_path, "16.23.1", hp=590, gold=3400, base_damage=40, with_abilities=False)
    items = json.loads((new / "item.json").read_text())
    for i in range(5):
        items["data"][str(9000 + i)] = {"name": f"Extra {i}", "gold": {"total": 100}, "newField": 1}
    (new / "item.json").write_text(json.dumps(items))
    load(conn, new)
    warnings = " ".join(checks.run_checks(conn, "16.23.1", "16.22.1"))
    assert "abilities" in warnings
    assert "items" in warnings and "%" in warnings
    assert "newField" in warnings


def test_item_price_increase_is_a_nerf():
    price = change("price", 3000, 3100, source="item_values", entity="Voltaic Cyclosword (6699)")
    assert summarize.direction(price) == -1


def test_only_main_character_record_is_loaded():
    data = {"Characters/Ahri/CharacterRecords/Root": {"baseHP": 590},
            "Characters/Ahri/CharacterRecords/URF": {"baseHP": 900}}
    paths = {p for _, _, p, _ in extract.extract_abilities("Ahri", data)}
    assert paths == {"CharacterRecords/Root.baseHP"}


def test_new_fields_that_cannot_affect_results_are_summarized(tmp_path):
    conn = make_db()
    load(conn, write_patch(tmp_path, "16.22.1", hp=590, gold=3400, base_damage=40))
    load(conn, write_patch(tmp_path, "16.23.1", hp=590, gold=3400, base_damage=40))
    rows = [("abilities", "Ahri", "Spells/A/AhriQ.mSpell.DataValuesModeOverride.Kiwi.X.values[0]", 1),
            ("abilities", "Ahri", "CharacterRecords/Root.characterToolData.{d1df3c3f}", 1)]
    load_db.insert_values(conn, "16.23.1", rows)
    warnings = checks.run_checks(conn, "16.23.1", "16.22.1")
    assert any("2 new fields" in w and "can't affect" in w for w in warnings)
    assert not any("new field names" in w for w in warnings)


def test_theme_follows_skin_line():
    import build_dashboard as bd
    assert bd.pick_theme("auto", "Star Guardian") == "star-guardian"
    assert bd.pick_theme("auto", "Firestarter") == "firestarter"
    assert bd.pick_theme("auto", "Some New Line") == "hextech"
    assert bd.pick_theme("auto", None) == "hextech"
    assert bd.pick_theme("ember", "Star Guardian") == "firestarter"


def test_headline_names_the_biggest_change():
    import build_dashboard as bd
    nerf = {"label": "K'Sante", "verdict": "nerf", "field": "W · Base damage", "values": "60 → 20"}
    parts = bd.headline_parts(nerf)
    assert parts[0] == {"text": "K'Sante", "cls": "nerf"}
    assert parts[1]["text"] == " took the biggest hit: W base damage, 60 → 20."
    assert bd.headline_parts(None)[0]["text"].startswith("No champion")
