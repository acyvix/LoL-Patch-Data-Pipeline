import argparse
import gzip
import json
import time
from pathlib import Path

import requests

DDRAGON = "https://ddragon.leagueoflegends.com"
CDRAGON = "https://raw.communitydragon.org"
RAW_DIR = Path("raw")

# Data Dragon files downloaded for each patch
DDRAGON_FILES = [
    "champion.json",
    "championFull.json",
    "item.json",
    "runesReforged.json",
    "summoner.json",
]

session = requests.Session()


def get_json(url, retries=3):
    """Download JSON. Returns None for a 404; retries other failures."""
    for attempt in range(1, retries + 1):
        try:
            response = session.get(url, timeout=60)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except requests.RequestException:
            if attempt == retries:
                raise
            time.sleep(2 * attempt)


def save_json(path, payload, compress=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = gzip.open if compress else open
    with opener(path, "wt", encoding="utf-8") as f:
        json.dump(payload, f)


def fetch_ddragon(version):
    """Download each Data Dragon file once. Raw files never change for a
    released patch, so existing files are skipped."""
    for name in DDRAGON_FILES:
        path = RAW_DIR / version / name
        if path.exists():
            continue
        payload = get_json(f"{DDRAGON}/cdn/{version}/data/en_US/{name}")
        if payload is None:
            print(f"  Not found on Data Dragon: {name}")
            continue
        save_json(path, payload)
        print(f"  Saved {path}")


def cdragon_patch(version):
    """CommunityDragon folders use the first two parts: 16.23.1 -> 16.23."""
    return ".".join(version.split(".")[:2])


def fetch_cdragon_items(version):
    """Download CommunityDragon's item file, which has the item numbers that
    Data Dragon's descriptions leave out."""
    path = RAW_DIR / version / "cdragon_items.bin.json.gz"
    if path.exists():
        return
    payload = get_json(f"{CDRAGON}/{cdragon_patch(version)}/game/items.cdtb.bin.json")
    if payload is None:
        print(f"  CommunityDragon has no item file for {cdragon_patch(version)} yet.")
        return
    save_json(path, payload, compress=True)
    print(f"  Saved {path}")


def fetch_cdragon(version):
    """Download each champion's game data file from CommunityDragon."""
    with (RAW_DIR / version / "champion.json").open(encoding="utf-8") as f:
        champions = json.load(f)["data"]

    patch = cdragon_patch(version)
    out_dir = RAW_DIR / version / "cdragon"
    missing = []
    for count, champ_id in enumerate(sorted(champions), start=1):
        alias = champ_id.lower()
        path = out_dir / f"{alias}.bin.json.gz"
        if path.exists():
            continue
        url = f"{CDRAGON}/{patch}/game/data/characters/{alias}/{alias}.bin.json"
        payload = get_json(url)
        if payload is None:
            missing.append(champ_id)
            continue
        save_json(path, payload, compress=True)
        if count % 20 == 0:
            print(f"  {count}/{len(champions)} champions")
        time.sleep(0.1)  # be polite to a free community service

    if missing and len(missing) == len(champions):
        print(f"  CommunityDragon has no folder for {patch} yet. Try again later.")
    elif missing:
        print(f"  No CommunityDragon file for: {', '.join(missing)}")


def main():
    parser = argparse.ArgumentParser(description="Download raw game data")
    parser.add_argument("--patches", type=int, default=2, help="how many recent patches")
    parser.add_argument(
        "--skip-abilities", action="store_true", help="skip CommunityDragon ability data"
    )
    args = parser.parse_args()

    versions = get_json(f"{DDRAGON}/api/versions.json")
    for version in versions[: args.patches]:
        print(f"Patch {version}: Data Dragon")
        fetch_ddragon(version)
        if not args.skip_abilities:
            print(f"Patch {version}: CommunityDragon abilities")
            fetch_cdragon(version)
            fetch_cdragon_items(version)


if __name__ == "__main__":
    main()
