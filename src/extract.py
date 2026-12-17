"""Turn raw game files into flat (source, entity, path, value) rows.

Every source is flattened the same way, so one comparison query can find
any difference between two patches, whatever the field is.
"""
import re

SPELL_SLOTS = ["Q", "W", "E", "R"]

# Data Dragon: images, icons and "...Burn" fields only repeat other data
DDRAGON_SKIP = {"image", "icon", "version", "recommended"}

# CommunityDragon: visual and audio fields change with art updates, not balance
NOISY_KEY = re.compile(
    r"particle|vfx|sound|anim|icon|texture|material|mesh|skin|color|hud|indicator|portrait|splash",
    re.IGNORECASE,
)
ASSET_VALUE = re.compile(
    r"\.(dds|tex|troy|scb|sco|skn|skl|anm|bnk|wpk|png|jpg|jpeg|webp)$", re.IGNORECASE
)


def ddragon_skip(key):
    return key in DDRAGON_SKIP or key.endswith("Burn")


def cdragon_skip(key):
    return key == "__type" or bool(NOISY_KEY.search(key))


def normalize(value):
    """Return (text, number) for storage. Floats are rounded so that
    32-bit noise like 0.4000000059604645 is stored as 0.4."""
    if isinstance(value, bool):
        return ("true" if value else "false"), None
    if isinstance(value, (int, float)):
        number = round(float(value), 6)
        if number.is_integer() and abs(number) < 1e15:
            return str(int(number)), number
        return repr(number), number
    return str(value), None


def list_key(item, name_keys):
    """The name field that identifies a list entry, if it has one."""
    if isinstance(item, dict):
        for key in name_keys:
            if isinstance(item.get(key), str):
                return key
    return None


def flatten(obj, prefix="", skip=lambda key: False, name_keys=("mName",)):
    """Flatten nested dicts and lists into (path, value) pairs.

    Lists of objects that each carry a name (CommunityDragon data values use
    "mName" in older files and "name" in newer ones) are keyed by that name
    instead of position, so inserting a new value does not shift every index
    after it.
    """
    rows = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            key = str(key)
            if skip(key):
                continue
            path = f"{prefix}.{key}" if prefix else key
            rows.extend(flatten(value, path, skip, name_keys))
    elif isinstance(obj, list):
        keys = [list_key(item, name_keys) for item in obj]
        named = bool(obj) and all(keys)
        for index, item in enumerate(obj):
            if named:
                child = {k: v for k, v in item.items() if k != keys[index]}
                rows.extend(flatten(child, f"{prefix}.{item[keys[index]]}", skip, name_keys))
            else:
                rows.extend(flatten(item, f"{prefix}[{index}]", skip, name_keys))
    elif obj is None:
        pass
    elif isinstance(obj, str) and ASSET_VALUE.search(obj):
        pass
    else:
        rows.append((prefix, obj))
    return rows


def extract_base_stats(champion_json):
    for champ in champion_json["data"].values():
        for stat, value in champ["stats"].items():
            yield ("base_stats", champ["name"], stat, value)


def extract_champion_full(full_json):
    """Spells and passives go to "spells"; everything else about the
    champion (tags, resource type, tips, skins) goes to "champion_info"."""
    for champ in full_json["data"].values():
        name = champ["name"]
        for index, spell in enumerate(champ.get("spells", [])):
            slot = SPELL_SLOTS[index] if index < len(SPELL_SLOTS) else f"spell{index}"
            for path, value in flatten(spell, slot, ddragon_skip):
                yield ("spells", name, path, value)
        for path, value in flatten(champ.get("passive", {}), "passive", ddragon_skip):
            yield ("spells", name, path, value)
        info = {k: v for k, v in champ.items() if k not in {"spells", "passive", "stats"}}
        for path, value in flatten(info, "", ddragon_skip):
            yield ("champion_info", name, path, value)


SUMMONERS_RIFT = "11"  # Data Dragon map id


def extract_items(item_json):
    """Items sold on Summoner's Rift go to "items"; items only in other modes
    (Arena, ARAM) go to "items_other_modes" so they stay out of the summary."""
    for item_id, item in item_json["data"].items():
        entity = f"{item.get('name', item_id)} ({item_id})"
        on_rift = item.get("maps", {}).get(SUMMONERS_RIFT, True)
        source = "items" if on_rift else "items_other_modes"
        for path, value in flatten(item, "", ddragon_skip):
            yield (source, entity, path, value)


def extract_runes(runes_json):
    for tree in runes_json:
        for slot in tree.get("slots", []):
            for rune in slot.get("runes", []):
                entity = f"{rune['name']} ({rune['id']})"
                for path, value in flatten(rune, "", ddragon_skip):
                    yield ("runes", entity, path, value)


def extract_summoners(summoner_json):
    for spell in summoner_json["data"].values():
        for path, value in flatten(spell, "", ddragon_skip):
            yield ("summoner_spells", spell["name"], path, value)


# Old field -> the newer field that replaced it. The game files still carry the
# old one, but it is no longer updated (Syndra E: mana 50 next to manaValues 60).
STALE_PAIRS = {"mana": "manaValues", "cooldownTime": "Cooldown"}


def drop_stale_fields(obj, stats=None):
    """Return a copy without old fields that have a newer sibling, and how many
    of those pairs disagreed. An old field with no newer sibling is kept.
    If stats is a dict, stats["stale_pairs"] counts every pair dropped."""
    disagree = 0
    if isinstance(obj, dict):
        clean = {}
        for key, value in obj.items():
            newer = STALE_PAIRS.get(key)
            if newer in obj:
                new_values = obj[newer].get("values") if isinstance(obj[newer], dict) else obj[newer]
                disagree += value != new_values
                if stats is not None:
                    stats["stale_pairs"] = stats.get("stale_pairs", 0) + 1
                continue
            clean[key], count = drop_stale_fields(value, stats)
            disagree += count
        return clean, disagree
    if isinstance(obj, list):
        items = [drop_stale_fields(item, stats) for item in obj]
        return [item for item, _ in items], sum(count for _, count in items)
    return obj, 0


def extract_item_values(items_bin, item_json):
    """Named values from CommunityDragon's item file (the real numbers that
    Data Dragon's descriptions leave out), for Summoner's Rift items only.
    Entities use the same "Name (id)" labels as extract_items."""
    rift = {item_id: item.get("name", item_id) for item_id, item in item_json["data"].items()
            if item.get("maps", {}).get(SUMMONERS_RIFT, True)}
    for key, value in items_bin.items():
        item_id = key.removeprefix("Items/")
        if key.startswith("Items/") and item_id in rift:
            entity = f"{rift[item_id]} ({item_id})"
            for path, leaf in flatten(value, "", cdragon_skip, ("mName", "name")):
                yield ("item_values", entity, path, leaf)


def extract_abilities(champion_name, bin_json, stats=None):
    """Keep a champion's spell objects and character records from its
    CommunityDragon bin file, without stale old fields. Paths drop the
    "Characters/<Name>/" prefix. If stats is a dict, counts of old/new pairs
    found and pairs that disagreed are added to it."""
    for key, value in bin_json.items():
        # Spells, and the main character record only: other records (URF, SLIME, ...)
        # are other game modes' versions of the champion
        if "/Spells/" not in key and not key.endswith("/CharacterRecords/Root"):
            continue
        value, disagree = drop_stale_fields(value, stats)
        if stats is not None:
            stats["stale_disagree"] = stats.get("stale_disagree", 0) + disagree
        short = key.split("/", 2)[2] if key.startswith("Characters/") else key
        for path, leaf in flatten(value, short, cdragon_skip, ("mName", "name")):
            yield ("abilities", champion_name, path, leaf)
