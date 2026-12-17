# Patch at a Glance

A Python and SQL pipeline that downloads League of Legends game data for two patches, finds every value that changed, and builds a one-screen dashboard in the style of Riot's patch-at-a-glance graphic. On patch 26.23 its buff and nerf calls matched all 14 Summoner's Rift changes in the official notes, with no false positives. That's the patch the rules were tuned on, so the next patch is the real test.

## Four scripts take raw files to a dashboard

1. `src/fetch_data.py` downloads Data Dragon and CommunityDragon files for the two newest patches into `raw/<version>/`, skipping files it already has.
2. `src/load_db.py` flattens every file into one SQLite table and runs data checks.
3. `src/top_changes.py` lists every difference and can export it to CSV.
4. `src/build_dashboard.py` writes `dashboard.html` with two views: "At a glance" shows portraits grouped into nerfs, buffs and adjusted, plus items and new skins, and "Every number" is a sortable, searchable table of old and new values.

## Seven sources, one table

| Source | From | What it covers |
| --- | --- | --- |
| `base_stats` | Data Dragon `champion.json` | Champion base stats and per-level growth |
| `abilities` | CommunityDragon champion files | Ability damage, ratios, cooldowns, costs, ranges |
| `spells` | Data Dragon `championFull.json` | Spell cooldowns, costs, ranges, tooltip text |
| `items`, `item_values` | Data Dragon `item.json`, CommunityDragon `items.cdtb.bin.json` | Item gold, stats, build paths, and the numbers Data Dragon leaves out of descriptions |
| `runes` | Data Dragon `runesReforged.json` | Rune descriptions |
| `summoner_spells` | Data Dragon `summoner.json` | Summoner spell cooldowns and ranges |
| `champion_info` | Data Dragon `championFull.json` | Tags, resource type, skins |

Everything lands in `game_values`, one row per patch, source, entity and field path, with the value as text and as a number. Comparing two patches is one SQL query over that table. A source missing from either patch is skipped, so a failed download can't look like thousands of removed values. `patches` and `champions` hold the patch list and champion names.

CommunityDragon is a community unpack of the game files: the most complete source for ability numbers, but unofficial. Art and audio fields are skipped. Bug fixes and behavior changes aren't stored as numbers, so the pipeline can't see them.

## Setup

Requires Python 3.11 or newer.

```bash
pip install -r requirements.txt
```

## Run

```bash
python src/run_pipeline.py              # every step, then a pass/fail summary; --skip-fetch reuses downloads
```

Or step by step:

```bash
python src/fetch_data.py                 # --skip-abilities skips CommunityDragon
python src/load_db.py
python src/top_changes.py 16.23.1 16.22.1 --csv changes.csv    # --source abilities, --limit 20
python src/build_dashboard.py            # --theme star-guardian, --featured "Cafe Cuties", --no-art
```

Patch versions come from the `patches` table (Riot's patch 26.23 is data version 16.23.1). The first CommunityDragon download takes a few minutes. `raw/`, `champions.db`, `dashboard.html` and CSV exports are generated, and Git ignores them.

## Warnings on every load, plus an optional audit

`load_db.py` warns when a source is missing for one patch, a row count changes by more than 25%, a champion has no ability data, or new field names appear. Those are the signs that the files changed format.

To audit a patch against its official notes, list the changes in `expected/<patch>.csv` and run:

```bash
python src/validate.py
```

It prints which verdicts match, which were wrong or missed, and anything the pipeline found that the notes don't list. `docs/data-limits.html` covers what the data can't tell and how the score went from 12/14 to 14/14. `docs/design.md` has the design decisions and every fix made along the way, and `docs/how-it-works.html` explains the project for non-programmers.

## Tests

```bash
pip install pytest
python -m pytest tests
```

The tests include excerpts of the real 26.22 and 26.23 game files.

## Legal

Patch at a Glance was created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.

The dashboard uses Data Dragon images as content (portraits, item icons, skin art), never as backgrounds, and no Riot logos. `build_dashboard.py --no-art` builds it with no Riot images.
