#!/usr/bin/env python3
"""Download Project Sekai card images (normal + after-training) to a local folder.

Standalone, stdlib-only. Usage:
    python3 pjskCardsDownloader.py [OUTPUT_DIR] [-c N] [--limit N]
"""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

CARDS_URL = "https://sekai-world.github.io/sekai-master-db-diff/cards.json"
CHARACTERS_URL = (
    "https://sekai-world.github.io/sekai-master-db-diff/gameCharacters.json"
)
ASSET_BASE = "https://storage.sekai.best/sekai-jp-assets"

EXCLUDED_RARITIES = {"rarity_1", "rarity_2"}
TRAINABLE_RARITIES = {"rarity_3", "rarity_4"}
ONLY_AFTER_TRAINING_ASSETS = {
    "res001_no054",
    "res008_no057",
    "res010_no055",
    "res013_no057",
    "res017_no056",
    "res021_no054",
    "res025_no058",
}
INVALID_PATH_CHARS = re.compile(r'[/\\:*?"<>|]')


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=60) as res:
        return json.loads(res.read().decode("utf-8"))


def fetch_bytes(url, max_retries=3, delay=1.0):
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(
            url, headers={"User-Agent": "sekai-card-downloader/1.0"}
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return res.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if attempt == max_retries:
                raise
            print(
                f"[RETRY] HTTP {e.code} for {url}, attempt {attempt + 1}/{max_retries}"
            )
        except urllib.error.URLError as e:
            if attempt == max_retries:
                raise
            print(f"[RETRY] {e.reason} for {url}, attempt {attempt + 1}/{max_retries}")
        time.sleep(delay)
    return None


def build_character_map(characters):
    result = {}
    for c in characters:
        first = (c.get("firstNameEnglish") or "").strip()
        given = (c.get("givenNameEnglish") or "").strip()
        raw = f"{first} {given}" if first else given
        result[c["id"]] = " ".join(w.capitalize() for w in raw.split())
    return result


def resolve_filename(
    out_dir,
    character_name,
    card_title,
    card_id,
    variant,
    seen_prefixes,
    extension,
):
    key = f"{character_name}:{card_title}"
    suffix = card_title
    if key in seen_prefixes and seen_prefixes[key] != card_id:
        suffix = f"{card_title}_{card_id}"
    seen_prefixes[key] = card_id
    return out_dir / character_name / f"{suffix}_{variant}.{extension}"


def build_tasks(cards, character_map, out_dir, limit, extension):
    tasks = []
    seen_prefixes = {}
    count = 0
    for card in cards:
        if card.get("cardRarityType") in EXCLUDED_RARITIES:
            continue
        if limit and count >= limit:
            break
        count += 1
        char_id = card.get("characterId")
        character_name = character_map.get(char_id, f"Unknown_{char_id}")
        raw_prefix = (card.get("prefix") or "").strip()
        card_title = (
            INVALID_PATH_CHARS.sub("_", re.sub(r"^\[+|\]+$", "", raw_prefix))
            or f"card_{card['id']}"
        )
        variants = ["normal"]
        if card.get("cardRarityType") in TRAINABLE_RARITIES:
            variants.append("after_training")
        if card.get("assetbundleName") in ONLY_AFTER_TRAINING_ASSETS:
            variants = ["after_training"]
        for variant in variants:
            file_path = resolve_filename(
                out_dir,
                character_name,
                card_title,
                card["id"],
                variant,
                seen_prefixes,
                extension,
            )
            tasks.append((file_path, card["id"], card["assetbundleName"], variant))
    return tasks


def process_task(task):
    file_path, _card_id, assetbundle_name, variant = task
    if file_path.exists():
        return "skipped"

    extension = file_path.suffix.lstrip(".")
    url = f"{ASSET_BASE}/character/member/{assetbundle_name}/card_{variant}.{extension}"
    try:
        data = fetch_bytes(url)
        if data is None:
            print(f"[WARN] {file_path} - 404 (asset not on server yet), re-run later")
            return "warnings"
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(data)
        print(f"[DOWNLOAD] {file_path}")
        return "downloaded"
    except Exception as e:
        print(f"[ERROR] {file_path}: {e}")
        return "errors"


def main():
    parser = argparse.ArgumentParser(description="Download Project Sekai card images.")
    parser.add_argument(
        "output_dir",
        nargs="?",
        type=Path,
        default=Path.home() / "Wallpapers" / "Project Sekai",
        help="destination directory (default: ~/Wallpapers/Project Sekai)",
    )
    parser.add_argument(
        "-c",
        "--concurrency",
        type=int,
        default=16,
        help="download threads (default: 16)",
    )
    parser.add_argument(
        "--limit", type=int, default=0, help="stop after this many cards (for testing)"
    )
    parser.add_argument(
        "-p",
        "--png",
        action="store_true",
        help="download PNG instead of WebP (default: WebP)",
    )
    args = parser.parse_args()

    print("Fetching data from sekai master DB...")
    try:
        cards, characters = fetch_json(CARDS_URL), fetch_json(CHARACTERS_URL)
    except Exception as e:
        print(f"Failed to fetch data: {e}", file=sys.stderr)
        sys.exit(1)

    extension = "png" if args.png else "webp"

    character_map = build_character_map(characters)
    tasks = build_tasks(cards, character_map, args.output_dir, args.limit, extension)

    print(
        f"Total cards: {len(cards)}, after excluding 1*/2*: {sum(1 for c in cards if c['cardRarityType'] not in EXCLUDED_RARITIES)}\n"
    )
    stats = {"downloaded": 0, "skipped": 0, "warnings": 0, "errors": 0}
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [pool.submit(process_task, task) for task in tasks]
        for future in as_completed(futures):
            stats[future.result()] += 1

    print(
        f"\nDone. {stats['downloaded']} downloaded, {stats['skipped']} skipped, "
        f"{stats['warnings']} missing, {stats['errors']} errors."
    )
    if stats["warnings"]:
        print(
            "Tip: 404s usually mean the asset isn't uploaded yet (common for new cards). "
            "Just re-run the script later and it'll pick them up."
        )


if __name__ == "__main__":
    main()
