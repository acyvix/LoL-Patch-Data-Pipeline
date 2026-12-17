"""Group raw differences into patch-notes style summaries: buffs, nerfs,
system changes and new content.

Whether a change is a buff or a nerf is estimated from the direction of the
number. For most values higher is better (damage, health, range); for
cooldowns, costs and gold prices lower is better. This is a heuristic, so
champions with changes in both directions are labeled "adjusted", and ones
with only wording or non-numeric changes are labeled "updated".

Values under "...ModeOverride" apply to other game modes (for example
"cherry", the internal name for Arena). They are kept in the data but do not
count toward a Summoner's Rift buff or nerf.
"""
import re
from collections import defaultdict

CHAMPION_SOURCES = ("base_stats", "abilities", "spells")
SYSTEM_SOURCES = ("items", "item_values", "runes", "summoner_spells")
# Sources shown together: an item's Data Dragon fields and its CommunityDragon numbers
SYSTEM_GROUP = {"item_values": "items"}

LOWER_IS_BETTER = re.compile(
    # "mana", "manaValues": lowercase engine fields are spell costs. PascalCase data
    # values like "ManaRestore" are not, so that part is case-sensitive.
    r"cooldown|cost|price|casttime|delay|recharge|gold\.(base|total)|(^|\.)(?-i:mana)(Values)?(\[|\.|$)",
    re.IGNORECASE
)
# Not counted as a buff or nerf: sell price, other game modes ("cherry" is Arena),
# unnamed fields (shown as {hash}), and which-stat pointers inside formulas.
# Formula ratios (mCoefficient) and base numbers (mNumber) do count: many
# AD and AP ratio changes live there.
IGNORE_FOR_VERDICT = re.compile(
    r"gold\.sell|depth|ModeOverride|cherry|\{[0-9a-f]{8}\}|\.mStat(Formula)?$|(^|\.)(id|key)$",
    re.IGNORECASE)
MODE_NAMES = {"cherry": "Arena"}
# Path parts that only describe file structure, not the game value
STRUCTURE_TOKENS = {"mSpell", "mDataValues", "DataValues", "SpellDataValues", "mSpellCalculations"}
CHROMA_NAME = re.compile(r"^(.*) \(([^)]+)\)$")
SKIN_NAME = re.compile(r"^skins\[(\d+)\]\.name$")


NUMBER = re.compile(r"\d+(?:\.\d+)?")


def numbers_in_text(change):
    """For an item, rune or summoner spell whose text changed only in its
    numbers (e.g. "9% of current health" -> "8% of current health"), return
    the first (old, new) pair that differs. Otherwise None."""
    if change["source"] not in SYSTEM_SOURCES or change["change"] != "changed":
        return None
    old, new = change.get("old") or "", change.get("new") or ""
    if NUMBER.sub("#", old) != NUMBER.sub("#", new):
        return None  # the wording itself changed, not just numbers
    for a, b in zip(NUMBER.findall(old), NUMBER.findall(new)):
        if a != b:
            return float(a), float(b)
    return None


def with_text_numbers(change):
    """Copy of a text change with its changed number filled in as old_num and
    new_num, so it can count as a buff or nerf like any numeric field."""
    pair = numbers_in_text(change) if change.get("old_num") is None else None
    if not pair:
        return change
    old, new = pair
    pct = round((new - old) / abs(old) * 100, 1) if old else None
    return {**change, "old_num": old, "new_num": new, "pct": pct, "from_text": True}


def direction(change):
    """+1 for a buff, -1 for a nerf, 0 when it can't be told."""
    old, new = change.get("old_num"), change.get("new_num")
    if change["change"] != "changed" or old is None or new is None or old == new:
        return 0
    if IGNORE_FOR_VERDICT.search(change["path"]):
        return 0
    went_up = new > old
    better = not went_up if LOWER_IS_BETTER.search(change["path"]) else went_up
    return 1 if better else -1


STAT_NAMES = {
    "hp": "Health", "mp": "Mana", "movespeed": "Move speed", "armor": "Armor",
    "spellblock": "Magic resist", "attackrange": "Attack range", "hpregen": "Health regen",
    "mpregen": "Mana regen", "crit": "Crit", "attackdamage": "Attack damage",
    "attackspeed": "Attack speed",
}
ITEM_STATS = {
    "FlatPhysicalDamageMod": "Attack damage", "FlatMagicDamageMod": "Ability power",
    "FlatHPPoolMod": "Health", "FlatMPPoolMod": "Mana", "FlatArmorMod": "Armor",
    "FlatSpellBlockMod": "Magic resist", "PercentAttackSpeedMod": "Attack speed",
    "FlatCritChanceMod": "Crit chance", "FlatMovementSpeedMod": "Move speed",
    "PercentMovementSpeedMod": "Move speed %", "PercentLifeStealMod": "Life steal",
    "FlatHPRegenMod": "Health regen",
}
FIELD_NAMES = {
    "gold.total": "Total cost", "gold.base": "Combine cost", "gold.sell": "Sell value",
    "description": "Description", "plaintext": "Summary", "tooltip": "Tooltip",
    "shortDesc": "Description", "longDesc": "Full description", "cooldown": "Cooldown",
}


def pretty_label(source, label):
    """Turn a grouped field name into words, e.g. 'hpperlevel' -> 'Health per level'."""
    if source == "base_stats":
        base = label.removesuffix("perlevel")
        name = STAT_NAMES.get(base, base)
        return f"{name} per level" if label.endswith("perlevel") else name
    if label in FIELD_NAMES:
        return FIELD_NAMES[label]
    if label.startswith("stats."):
        return ITEM_STATS.get(label[6:], label[6:])
    return humanize(label.split(".")[-1])


def shorten(text, width=48):
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[: width - 3] + "..."


def mode_of(path):
    """The game mode a value belongs to, if it isn't the main map."""
    match = re.search(r"ModeOverride\.([^.]+)", path) or re.search(r"\.(cherry)\b", path)
    return MODE_NAMES.get(match.group(1), "other mode") if match else None


def typical(group):
    """The rank whose change is closest to the field's median, so the numbers
    shown are representative; the first row when nothing is numeric."""
    sign = field_direction(group)
    agreeing = [c for c in group if c.get("pct") is not None and direction(c) == sign != 0]
    if not agreeing:
        return group[0]
    mid = median([c["pct"] for c in agreeing])
    return min(agreeing, key=lambda c: abs(c["pct"] - mid))


def describe_change(group, slots=None):
    """One plain line for a field, e.g. "Q · AP ratio: 40% → 35% (5 ranks)"."""
    sample = typical(group)
    name = short_label(sample, slots)
    if sample["change"] == "changed" and sample.get("old_num") is not None:
        text = f"{name}: {format_value(sample['old_num'], name)} → {format_value(sample['new_num'], name)}"
        ranks = sum(1 for c in group if re.search(r"\[\d+\]$", c["path"]))
        if sample.get("from_text"):
            text += " (in its text)"
        elif ranks > 1:
            text += f" ({ranks} ranks)"
    elif sample["change"] == "changed":
        text = f"{name}: wording updated"
    else:
        text = f"{name}: {sample['change']}"
    mode = mode_of(sample["path"])
    return shorten(text + (f" ({mode} only)" if mode else ""), 90)


def highlight_lines(changes, limit=4, slots=None):
    """One line per field, buffs and nerfs first, then everything else."""
    groups = sorted(field_groups(changes),
                    key=lambda g: (field_direction(g) == 0, g[0]["change"] != "changed"))
    return [{"text": describe_change(g, slots), "dir": field_direction(g)} for g in groups[:limit]]


def field_groups(changes):
    """Group per-rank rows ("...values[0]", "...values[1]") into one field."""
    groups = defaultdict(list)
    for change in changes:
        groups[(change["source"], change["entity"], re.sub(r"\[\d+\]$", "", change["path"]))].append(change)
    return list(groups.values())


def field_direction(rows):
    """A field's direction is the majority of its ranks, so one odd rank
    (for example an unused rank 0) can't flip the whole field."""
    total = sum(direction(c) for c in rows)
    return (total > 0) - (total < 0)


def median(values):
    values = sorted(values)
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def verdict(changes):
    directions = [field_direction(rows) for rows in field_groups(changes)]
    buffs = sum(1 for d in directions if d > 0)
    nerfs = sum(1 for d in directions if d < 0)
    if buffs and not nerfs:
        return "buff"
    if nerfs and not buffs:
        return "nerf"
    if buffs and nerfs:
        return "adjusted"
    return "updated"


def summarize(changes, new_pairs, slots=None):
    """Return champions, systems and new-content lists for the dashboard."""
    changes = [with_text_numbers(c) for c in changes]
    new_set = set(new_pairs)
    by_champion = defaultdict(list)
    by_system = defaultdict(list)
    by_new = defaultdict(list)
    new_items = []
    new_skins = defaultdict(dict)
    chroma_index = defaultdict(set)

    for change in changes:
        source, entity = change["source"], change["entity"]
        if (source, entity) in new_set:
            by_new[(source, entity)].append(change)
            continue
        if source in CHAMPION_SOURCES:
            by_champion[entity].append(change)
        elif source in SYSTEM_SOURCES:
            by_system[(SYSTEM_GROUP.get(source, source), entity)].append(change)
        elif source == "champion_info" and change["change"] == "added":
            match = SKIN_NAME.match(change["path"])
            if match and change["new"] != "default":
                new_skins[entity][int(match.group(1))] = change["new"]
            chroma = re.match(r"^skins\[(\d+)\]\.parentSkin$", change["path"])
            if chroma:
                chroma_index[entity].add(int(chroma.group(1)))

    new_items.extend(group_skins(new_skins, chroma_index))

    for source, entity in new_pairs:
        rows = by_new.get((source, entity), [])
        if source == "base_stats":
            new_items.append({"kind": "champion", "name": entity, "lines": highlight_lines(rows, 6, slots)})
        elif source in SYSTEM_SOURCES:
            new_items.append({"kind": source, "name": entity, "lines": highlight_lines(rows, 6)})
    for item in new_items:
        item.setdefault("lines", [])

    champions = [
        {"name": name, "verdict": verdict(rows), "count": len(rows),
         "lines": highlight_lines(rows, 4, slots), "detail": highlight_lines(rows, 60, slots),
         **headline(rows, slots)}
        for name, rows in by_champion.items()
    ]
    champions.sort(key=lambda c: (-c["impact"], -c["count"], c["name"]))

    systems = [
        {"source": source, "name": entity, "verdict": verdict(rows), "count": len(rows),
         "lines": highlight_lines(rows), "detail": highlight_lines(rows, 60), **headline(rows)}
        for (source, entity), rows in by_system.items()
    ]
    systems.sort(key=lambda s: (-s["impact"], -s["count"], s["name"]))

    return {"champions": champions, "systems": systems, "new": new_items}


def group_skins(new_skins, chroma_index):
    """Turn added skin entries into one item per real skin. Chromas (color
    variants like "Cafe Cuties Neeko (Ruby)") are counted under their skin
    instead of being listed as separate skins."""
    items = []
    for champion, skins in new_skins.items():
        bases, chromas = {}, defaultdict(int)
        for index, name in skins.items():
            match = CHROMA_NAME.match(name)
            if index in chroma_index.get(champion, ()) or match:
                chromas[match.group(1) if match else name] += 1
            else:
                bases[name] = index
        for name, index in bases.items():
            items.append({"kind": "skin", "name": name, "champion": champion,
                          "num_index": index, "chromas": chromas.pop(name, 0)})
        for parent, count in chromas.items():
            items.append({"kind": "chroma", "name": parent, "champion": champion, "chromas": count})
    return items


def humanize(name):
    """Engine names to words: "APRatio" -> "AP ratio", "TibbersTotalHP" -> "Tibbers total HP"."""
    name = re.sub(r"^m(?=[A-Z])", "", name)
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name).split()
    words = [w if w.isupper() and len(w) > 1 else w.lower() for w in words]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def short_label(change, slots=None):
    """A two-to-four word name for the changed field, e.g. "W · Attack speed".
    Formula internals collapse to "<calculation> ratio/base/scaling"."""
    source, path = change["source"], change["path"]
    if source == "base_stats":
        return pretty_label(source, re.sub(r"\[\d+\]", "", path))
    if source == "spells":
        slot, _, stat = re.sub(r"\[\d+\]", "", path).partition(".")
        return f"{slot} · {humanize(stat)}" if stat else slot
    if source == "abilities":
        match = re.match(r"Spells/[^/]+/([^.]+)\.(.*)", path)
        spell, rest = match.groups() if match else ("", path.split(".", 1)[-1])
        if spell.endswith("Passive") or "Passive" in spell:
            slot = "Passive"
        else:
            letter = re.search(r"[a-z]([QWER])\d?$", spell)
            slot = (letter.group(1) if letter
                    else (slots or {}).get((change.get("entity"), spell), humanize(spell)))
        calc = re.search(r"mSpellCalculations\.([^.]+)", rest)
        if calc:
            kind = "ratio" if rest.endswith("mCoefficient") else "base" if rest.endswith("mNumber") else "scaling"
            return f"{slot} · {humanize(calc.group(1))} {kind}"
        names = [re.sub(r"\[\d+\]$", "", part) for part in rest.split(".")]
        wrappers = {"values", "mvalues", "mspell", "mvalue"}
        names = [n for n in names if n and n not in STRUCTURE_TOKENS and n.lower() not in wrappers]
        stat = names[-1] if names else "value"
        stat = {"mana": "Cost", "manaValues": "Cost", "cooldownTime": "Cooldown"}.get(stat, humanize(stat))
        return f"{slot} · {stat}"
    if source == "item_values":
        names = [n for n in path.split(".") if n not in {"mDataValues", "mValue", "dataValues", "value"}]
        return humanize(names[-1]) if names else "Value"
    return pretty_label(source, re.sub(r"\[\d+\]", "", path))


def format_value(value, field):
    """Show ratios and percents as percents: AP ratio 0.4 -> "40%", "Percent ... 9" -> "9%"."""
    if value is None:
        return "?"
    lowered = field.lower()
    if "ratio" in lowered or "multiplier" in lowered or ("percent" in lowered and abs(value) <= 1):
        return f"{round(value * 100, 1):g}%"
    if "percent" in lowered:
        return f"{value:g}%"
    return f"{round(value, 2):g}"


def headline(rows, slots=None):
    """The single most important change for an entity, for one-line display.
    A field's size is its typical (median) change across ranks, so one extreme
    rank can't dominate; impact is the largest such size."""
    best = None
    for group in field_groups(rows):
        sample = typical(group)
        if sample.get("pct") is not None and direction(sample) != 0:
            if best is None or abs(sample["pct"]) > abs(best[1]["pct"]):
                best = (group, sample)
    if best:
        group, sample = best
        field = short_label(sample, slots)
        values = f"{format_value(sample['old_num'], field)} → {format_value(sample['new_num'], field)}"
        return {"impact": abs(sample["pct"]), "headline": describe_change(group, slots), "field": field,
                "pct": round(sample["pct"], 1), "values": values}
    line = highlight_lines(rows, 1, slots)
    worded = all(c["change"] == "changed" and c.get("old_num") is None for c in rows)
    return {"impact": 0, "headline": line[0]["text"] if line else "Updated", "pct": None, "values": "",
            "field": "Wording updated" if worded else "Values adjusted"}
