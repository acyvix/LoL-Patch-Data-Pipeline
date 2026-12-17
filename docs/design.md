# Patch at a Glance: design notes

Patch at a Glance compares two League of Legends patches value by value and shows the result the way Riot's own patch-at-a-glance graphic does. This file records how it's built, why, and what had to be fixed along the way. The plain-language explainer is `docs/how-it-works.html`, and the limits page for employers is `docs/data-limits.html`.

## Every value goes into one table, and only live values count

- **One long table.** Every source (base stats, abilities, spells, items, item values, runes, summoner spells, champion info) is flattened into `game_values(patch_version, source, entity, path, value, value_num)`. One SQL diff with two `LEFT JOIN`s and a `UNION ALL` finds changed, added and removed values for all of them, so adding a source never touches the comparison.
- **A source missing from either patch is left out** of the comparison, so a failed download can't show up as thousands of removed rows.
- **Only live values are loaded.** CommunityDragon keeps old copies next to current ones (`mana` next to `manaValues`, `cooldownTime` next to `Cooldown`). The old copy is dropped at load time. In 26.22, 45 of 3,432 old copies disagreed with the live value.
- **Other game modes never count as buffs or nerfs.** Arena (`cherry`), other `ModeOverride` values, unnamed `{8-hex}` fields and extra character records (URF, SLIME) are kept out of verdicts. Items not sold on Summoner's Rift go to `items_other_modes`.
- **A verdict uses every rank.** Abilities store ranks you can't reach in play, so each field's direction is its majority across ranks and its size is the median change. Cooldowns, costs, cast times and gold are lower-is-better.
- **Every load runs checks** and prints warnings: a source missing for one patch, a row count changing more than 25%, champions without ability data, and field names never seen before. New fields that can't affect results (other modes, unnamed fields) are counted, not listed.
- **Real files back the tests.** Excerpts of the real 26.22 and 26.23 files (Syndra E, Gnar Q, Skarner W, Voltaic Cyclosword) sit in `tests/fixtures/real` with the verdicts the official notes give.
- **The audit is optional.** `validate.py` scores the verdicts against `expected/<patch>.csv` from the official notes. It's a spot check, not a step the pipeline depends on.

Some things are out of scope on purpose. Verdicts never come from the patch notes, because then the pipeline would stop working things out from data. Mechanic changes and bug fixes aren't stored as numbers, so they can't be detected. No rule exists only to make one patch's list pass, and the project never claims 100% accuracy. The 14/14 score is on 26.23, the patch the rules were tuned on.

## The dashboard follows Riot's patch-at-a-glance graphic

A player should get the patch in about five seconds: who got nerfed, who got buffed, what changed in items, and what's new. `src/build_dashboard.py` fills `src/dashboard_template.html` with the data and writes one `dashboard.html` that needs no server.

**At a glance** (the default view) puts portrait grids for Nerfs, Buffs and Adjusted on the left. Systems (item, rune and summoner spell icons) and New (tall skin cards) are on the right. Ring color shows the verdict, and the biggest change comes first. Hovering shows the biggest change, and clicking opens every changed field in a side drawer.

**Every number** is one table with Champions and Items, runes & spells. Each row has a portrait, the biggest change, a bar (weaker left, stronger right), the size as a share of the old value, and old → new. A row opens to list every changed field. You can sort by name or size, filter by verdict and search.

The toggle's thumb slides between the two, and the content slides with a view transition while the header stays still.

**Fitting one laptop screen without scrolling:**
- Portraits start at a tenth of the window height and shrink until their column fits.
- The New cards try every column count and keep the one that makes them biggest. Any that still don't fit go behind "See everything new".
- Below 1100px wide or 620px tall the page scrolls and shows everything at full size. On phones the table hides two columns and shows each change under the name.

**The patch's skin line sets the palette.** It's the line shared by the most new skins, or the one passed with `--featured`. The palettes are Star Guardian, Firestarter, Arcana, Cafe Cuties, Spirit Blossom, and League-client navy and gold for anything else. Each palette sets the background gradient, glow, sparkle and accent colors, plus a particle style: stars, embers or petals. The verdict colors are the same in every theme: nerf `#ff7a86`, buff `#5ee0b0`, adjusted `#f2c46d`. Color is never the only signal, since every section also has a name and an arrow.

**Motion uses only transform and opacity.**
- On load, nerfs drop in, buffs bounce up, cards are dealt in and counts tick up.
- While idle, cards float and particles drift.
- On hover, portraits glow and skin cards tilt toward the cursor.

Reduced-motion settings turn all of it off.

**Riot's images are content, never backgrounds.** Portraits, item icons and skin loading art come from Data Dragon, one image per entry, and there are no Riot logos. Glow and particles are drawn with CSS. `--no-art` removes every Riot image, and missing images fall back to a monogram or the skin's name. The Riot "Legal Jibber Jabber" notice is on every page.

## Fixes made along the way

Each data fix went to the cause, not to the expected list. The audit on 26.23 went from 12/14 to 14/14 with no false positives.

| Problem | Cause | Fix |
| --- | --- | --- |
| Arena changes counted as buffs and nerfs | Mode values live inside each ability (`cherry`, unnamed fields) | Mode values are kept but left out of verdicts |
| Gnar's ratio buff missed | Ability formulas had been filtered out | `mCoefficient` ratios count again |
| K'Sante flipped by one odd rank | A verdict read a single, unreachable rank | Majority direction and median change across ranks |
| Syndra read as mixed | Her cost is in `manaValues`, next to a stale `mana` | Lowercase `mana`/`manaValues` count as cost; stale copies dropped |
| An Arena-only item appeared | Some items are only sold in other modes | Items split by the map they're sold on |
| Voltaic Cyclosword's nerf missed | Data Dragon strips numbers from item text | Item numbers come from CommunityDragon's `items.cdtb.bin.json` |
| URF and SLIME values mixed in | Extra character records in the same file | Only `CharacterRecords/Root` is loaded |
| `expected/16.23.1.csv` not in Git | The `*.csv` ignore rule caught it | `!expected/*.csv` exception |
| Rows meant to be hidden still showed | CSS `display` overrides the `hidden` attribute | `[hidden] { display: none !important; }` |
| Enter opened the drawer, then closed it | The same key press clicked the close button | `preventDefault` on Enter |
| Rows trimmed before the layout settled | Trimming ran before fonts loaded | Trim after placement and again on `document.fonts.ready` |
| Flash showed ▲ next to 300 → 280 | The arrow followed the verdict, not the number | Arrows dropped from values; verdict shown by color and section |
| Phone background turned light mid-page | The gradient was fixed to the body's height | Background color on `html` as well |
| Tab could reach the closed drawer | It was only moved off screen | The closed drawer is `inert` |
| Nerf/buff entrance animations never ran | The selector targeted the heading's class | Sections carry `data-kind` |
| Card grid and plain table felt generic and template-like | Every element was the same rounded card | Riot's patch-at-a-glance layout; the table became the Every number view |

Two process mistakes changed how work gets committed:
- One commit pushed tests without the fix they covered, because the commit was chained after a step whose failure didn't stop it.
- Another commit claimed the docs were updated after the doc script had failed.

Now every step, the tests included, has to pass before a commit, and a new test has to be seen failing first.
