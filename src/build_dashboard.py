import argparse
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

import diff
import summarize

DB_PATH = Path("champions.db")
OUT_PATH = Path("dashboard.html")
DDRAGON = "https://ddragon.leagueoflegends.com"

KIND_LABEL = {
    "items": "Item", "runes": "Rune", "summoner_spells": "Summoner spell",
    "champion": "Champion", "skin": "Skin", "chroma": "Chromas",
}
VERDICT_LABEL = {"buff": "Buff", "nerf": "Nerf", "adjusted": "Mixed changes", "updated": "Minor update"}
NOTICE = ("Patch at a Glance was created under Riot Games' \"Legal Jibber Jabber\" policy using assets "
          "owned by Riot Games. Riot Games does not endorse or sponsor this project.")

# Each theme is a palette for the patch's featured skin line. The dashboard
# picks one from the skin line's name (Star Guardian, Firestarter, ...) and
# falls back to League-client navy and gold. Colors only: no Riot logos or art.
# Buff / nerf / adjusted colors stay the same in every theme so they always read the same.
DISPLAY_FONT = '"Bahnschrift", "Barlow Condensed", "Arial Narrow", "Segoe UI", sans-serif'


def palette(bg1, bg2, glow, sparkle, accent, muted):
    return {"bg1": bg1, "bg2": bg2, "glow": glow, "sparkle": sparkle, "accent": accent, "muted": muted,
            "text": "#f4eff8", "line": "rgba(255,255,255,.14)", "display": DISPLAY_FONT}


THEMES = {
    "hextech": palette("#0a1020", "#151d38", "rgba(200,170,110,.16)", "rgba(240,230,210,.8)", "#c8aa6e", "#9aa5bb"),
    "star-guardian": palette("#150a30", "#3a1262", "rgba(255,120,210,.30)", "#ffe8ff", "#ffb3e6", "#b9a8d4"),
    "firestarter": palette("#130507", "#3d0f08", "rgba(255,110,40,.30)", "#ffcf8a", "#ffb04a", "#c9a59a"),
    "arcana": palette("#0e0a26", "#2a1850", "rgba(227,194,122,.22)", "#fff1c9", "#e3c27a", "#b3a9cc"),
    "cafe-cuties": palette("#22101b", "#4a2034", "rgba(255,170,200,.28)", "#ffe3ee", "#ffb8cf", "#c9aab8"),
    "spirit-blossom": palette("#0f1430", "#2c1f52", "rgba(255,150,200,.24)", "#ffe6f2", "#ff9ec8", "#b2a9cf"),
}
THEME_ALIASES = {"ember": "firestarter"}
# Background particles per theme: stars twinkle, embers rise, petals drift down
THEME_FX = {"hextech": "stars", "star-guardian": "stars", "arcana": "stars",
            "firestarter": "embers", "cafe-cuties": "petals", "spirit-blossom": "petals"}


def pick_theme(requested, line_name):
    """An explicit --theme wins; "auto" matches the skin line's name to a palette."""
    if requested != "auto":
        return THEME_ALIASES.get(requested, requested)
    name = (line_name or "").lower().replace(" ", "-")
    return next((key for key in THEMES if key in name), "hextech")


TEMPLATE = (Path(__file__).resolve().parent / "dashboard_template.html").read_text(encoding="utf-8")


def riot_patch(version):
    """Riot's public patch name for a Data Dragon version. Data Dragon's first
    number is ten less than Riot's since 2025: 16.23.1 is "Patch 26.23"."""
    major, minor = (int(part) for part in version.split(".")[:2])
    return f"{major + 10 if major >= 15 else major}.{minor}"


def notes_url(patch):
    major, minor = patch.split(".")
    return ("https://www.leagueoflegends.com/en-us/news/game-updates/"
            f"league-of-legends-patch-{major}-{minor}-notes/")


def spell_slots(conn, version):
    """Spell ids by key from Data Dragon ("AlphaStrike" is Master Yi's Q), so
    abilities whose internal name doesn't end in Q/W/E/R are still named by key."""
    query = ("SELECT entity, path, value FROM game_values WHERE patch_version = ? "
             "AND source = 'spells' AND path LIKE '_.id'")
    return {(entity, value): path[0] for entity, path, value in conn.execute(query, (version,))}


def plain(text, width=220):
    """Strip HTML tags and placeholders from game text."""
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"\{\{[^}]*\}\}", "", text)
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 3] + "..."


def display_name(name):
    return re.sub(r" \(\d+\)$", "", name)


def initials(name):
    words = display_name(name).split()
    return "".join(w[0] for w in words[:2]).upper() or "?"


def value_at(conn, latest, source, entity, path):
    row = conn.execute(
        "SELECT value FROM game_values WHERE patch_version = ? AND source = ? AND entity = ? AND path = ?",
        (latest, source, entity, path),
    ).fetchone()
    return row[0] if row else None


def plural(n, word):
    return f"{n} {word}{'s' if n != 1 else ''}"


def describe(conn, summary, latest):
    """Add display names, descriptions and Data Dragon image URLs."""
    cdn = f"{DDRAGON}/cdn/{latest}/img"
    champions = {row[0]: (row[1], row[2]) for row in
                 conn.execute("SELECT name, champion_id, title FROM champions")}

    def champion_fields(name):
        cid, title = champions.get(name, (None, None))
        tags = [value_at(conn, latest, "champion_info", name, f"tags[{i}]") for i in range(2)]
        tags = ", ".join(t for t in tags if t)
        title = title[:1].upper() + title[1:] if title else ""
        return cid, " · ".join(part for part in (title, tags) if part)

    def system_desc(source, name):
        path = {"items": "plaintext", "runes": "shortDesc", "summoner_spells": "description"}[source]
        text = value_at(conn, latest, source, name, path)
        if not text and source == "items":
            text = value_at(conn, latest, source, name, "description")
        return plain(text)

    def system_img(source, name):
        item_id = re.search(r"\((\d+)\)$", name)
        if source == "items" and item_id:
            return f"{cdn}/item/{item_id.group(1)}.png"
        if source == "summoner_spells":
            sid = value_at(conn, latest, source, name, "id")
            return f"{cdn}/spell/{sid}.png" if sid else None
        return None

    for champ in summary["champions"]:
        cid, desc = champion_fields(champ["name"])
        champ.update(label=champ["name"], initials=initials(champ["name"]), desc=desc,
                     img=f"{cdn}/champion/{cid}.png" if cid else None,
                     subtitle=f"{VERDICT_LABEL[champ['verdict']]} · {plural(champ['count'], 'change')}")

    for system in summary["systems"]:
        source, name = system["source"], system["name"]
        system.update(label=display_name(name), initials=initials(name), square=True,
                      desc=system_desc(source, name), img=system_img(source, name),
                      subtitle=f"{KIND_LABEL[source]} · {VERDICT_LABEL[system['verdict']]} · "
                               f"{plural(system['count'], 'change')}")

    for item in summary["new"]:
        kind, name = item["kind"], item["name"]
        item.update(label=display_name(name), initials=initials(name), desc="", img=None,
                    subtitle=f"New {KIND_LABEL[kind].lower()}", headline=f"New {KIND_LABEL[kind].lower()}")
        if kind == "skin":
            cid, _ = champions.get(item["champion"], (None, None))
            num = value_at(conn, latest, "champion_info", item["champion"],
                           f"skins[{item.pop('num_index')}].num")
            chromas = f" · {plural(item['chromas'], 'chroma')}" if item["chromas"] else ""
            variants = f" with {plural(item['chromas'], 'color variant')}" if item["chromas"] else ""
            item.update(subtitle=f"New skin · {item['champion']}",
                        headline=f"New skin for {item['champion']}{chromas}",
                        field=f"{item['champion']} skin{chromas}",
                        desc=f"A new skin for {item['champion']}{variants}.")
            if cid and num:  # loading-screen art for the card, small square crop for icons; never the full splash
                item["art"] = f"{DDRAGON}/cdn/img/champion/loading/{cid}_{num}.jpg"
                item["img"] = f"{DDRAGON}/cdn/img/champion/tiles/{cid}_{num}.jpg"
            elif cid:
                item["img"] = f"{cdn}/champion/{cid}.png"
        elif kind == "chroma":
            cid, _ = champions.get(item["champion"], (None, None))
            item.update(label=f"{name} chromas", initials=initials(name),
                        subtitle=f"New chromas · {item['champion']}",
                        headline=plural(item["chromas"], "new color variant"),
                        field=plural(item["chromas"], "new chroma"),
                        desc=f"New color variants for the existing {name} skin.",
                        img=f"{cdn}/champion/{cid}.png" if cid else None)
        elif kind == "champion":
            cid, desc = champion_fields(name)
            item.update(desc=desc, img=f"{cdn}/champion/{cid}.png" if cid else None)
        else:
            item.update(desc=system_desc(kind, name), img=system_img(kind, name), square=True,
                        field=f"New {KIND_LABEL[kind].lower()}")
            if item["lines"]:
                item["headline"] = item["lines"][0]["text"]


def featured_line(new_items, override=None):
    """The skin line this patch is built around: the name shared by the most
    new skins (for example "Cafe Cuties"), or the one passed in."""
    skins = [i for i in new_items if i["kind"] == "skin"]
    if override:
        chosen = [s for s in skins if override.lower() in s["name"].lower()]
        name = override
    else:
        lines = Counter(s["name"].replace(s["champion"], "").strip() for s in skins)
        if not lines:
            return None
        name = lines.most_common(1)[0][0]
        chosen = [s for s in skins if s["name"].replace(s["champion"], "").strip() == name]
    chromas = sum(s["chromas"] for s in chosen)
    sub = plural(len(chosen), "new skin") + (f" · {plural(chromas, 'chroma')}" if chromas else "")
    return {"name": name, "sub": sub if chosen else "Skin line spotlight"}


def headline_parts(top):
    """The sentence under the patch number: the single biggest change.
    Counts are in the section headings, so they aren't repeated here."""
    if not top:
        return [{"text": "No champion's numbers moved much this patch."}]
    slot, sep, stat = top["field"].partition(" · ")
    field = f"{slot} {stat[:1].lower()}{stat[1:]}" if sep else f"{slot[:1].lower()}{slot[1:]}"
    lead = {"buff": " got the biggest boost: ", "nerf": " took the biggest hit: "}.get(
        top["verdict"], " had the biggest change: ")
    cls = top["verdict"] if top["verdict"] in ("buff", "nerf") else None
    return [{"text": top["label"], "cls": cls}, {"text": f"{lead}{field}, {top['values']}."}]


def main():
    parser = argparse.ArgumentParser(description="Build the patch dashboard")
    parser.add_argument("--theme", choices=["auto"] + sorted(THEMES) + sorted(THEME_ALIASES), default="auto",
                        help="palette; auto picks one from the featured skin line")
    parser.add_argument("--featured", help='skin line to feature, e.g. "Cafe Cuties"')
    parser.add_argument("--no-art", action="store_true",
                        help="leave out every Riot image (champion, item and skin icons)")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    patches = sorted((row[0] for row in conn.execute("SELECT patch_version FROM patches")),
                     key=diff.version_key)
    latest = patches[-1] if patches else None
    previous = patches[-2] if len(patches) >= 2 else None

    changes, skipped, new_pairs = [], [], []
    if previous:
        changes = diff.compare(conn, latest, previous)
        skipped = diff.missing_sources(conn, latest, previous)
        new_pairs = diff.new_entities(conn, latest, previous)

    summary = summarize.summarize(changes, new_pairs, spell_slots(conn, latest) if latest else None)
    if latest:
        describe(conn, summary, latest)
    conn.close()
    if args.no_art:
        for group in ("champions", "systems", "new"):
            for item in summary[group]:
                item["img"] = item["art"] = None

    champs = summary["champions"]
    buffs = [c for c in champs if c["verdict"] == "buff"]
    nerfs = [c for c in champs if c["verdict"] == "nerf"]
    mixed = [c for c in champs if c["verdict"] == "adjusted"]
    updated = [c for c in champs if c["verdict"] == "updated"]
    updated += [s for s in summary["systems"] if s["verdict"] == "updated"]
    systems = [s for s in summary["systems"] if s["verdict"] != "updated"]
    kind_order = ["champion", "skin", "items", "runes", "summoner_spells", "chroma"]
    new_items = sorted(summary["new"], key=lambda i: kind_order.index(i["kind"]))

    ranked = sorted(buffs + nerfs + mixed, key=lambda c: -c["impact"])
    top = ranked[0] if ranked and ranked[0]["impact"] else None

    kind_label = {"champion": "champion", "skin": "skin", "chroma": "chroma", "items": "item",
                  "runes": "rune", "summoner_spells": "summoner spell"}
    for item in new_items:
        item["kind_label"] = kind_label.get(item["kind"], item["kind"])

    featured = featured_line(summary["new"], args.featured)
    theme_name = pick_theme(args.theme, featured and featured["name"])

    data = {
        "patch_short": riot_patch(latest) if latest else None,
        "notes_url": notes_url(riot_patch(latest)) if latest else None,
        "headline": headline_parts(top) if previous
                    else [{"text": "Only one patch is loaded. Run fetch_data.py and load_db.py to add the "
                                   "previous patch, then rebuild to see what changed."}],
        "source": ({"differences": f"{len(changes):,}", "versions": f"data {previous} → {latest}"}
                   if previous else None),
        # every champion with a buff, nerf or mixed change, biggest typical change first
        "champions": [dict(c, impact=round(min(c["impact"] or 0, 300), 1)) for c in ranked],
        "systems": systems,
        "new": new_items,
        "featured": featured,
        "updated": updated,
        "skipped": f"Not compared (missing from one patch): {', '.join(skipped)}" if skipped else None,
        "notice": NOTICE,
        "fx": THEME_FX.get(theme_name, "stars"),
    }

    css_vars = " ".join(f"--{name}: {value};" for name, value in THEMES[theme_name].items())
    payload = json.dumps(data).replace("</", "<\\/")  # keep "</" from closing the script tag
    html = (TEMPLATE.replace("__VARS__", css_vars)
            .replace("__PATCH__", data["patch_short"] or "")
            .replace("__DATA__", payload))
    OUT_PATH.write_text(html, encoding="utf-8")
    print(f"Wrote {OUT_PATH} ({theme_name} theme) with {len(changes):,} differences")


if __name__ == "__main__":
    main()
