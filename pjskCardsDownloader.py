#!/usr/bin/env python3
"""Download Project Sekai card images (normal + after-training) to a local folder.

Standalone, stdlib-only. Usage:
    python3 pjskCardsDownloader.py [OUTPUT_DIR] [-c N] [--limit N] [-p]
                                   [-r RARITY ...] [-ch CHARACTER ...]
                                   [--include-spoilers]

Rarity values: 1 2 3 4 birthday all (default: 3 4 birthday)
Characters: name, ID, full name, unit, or all (default: all)
"""

import argparse
import email.utils
import http.client
import json
import random
import re
import sys
import threading
import time
import urllib.parse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

CARDS_URL = "https://sekai-world.github.io/sekai-master-db-diff/cards.json"
CHARACTERS_URL = (
    "https://sekai-world.github.io/sekai-master-db-diff/gameCharacters.json"
)
ASSET_BASE = "https://storage.sekai.best/sekai-jp-assets"
USER_AGENT = "sekai-card-downloader/1.0"

RARITY_LABELS = {
    "rarity_1": "1*",
    "rarity_2": "2*",
    "rarity_3": "3*",
    "rarity_4": "4*",
    "rarity_birthday": "birthday",
}
ALL_RARITIES = frozenset(RARITY_LABELS)
DEFAULT_RARITIES = frozenset({"rarity_3", "rarity_4", "rarity_birthday"})
TRAINABLE_RARITIES = frozenset({"rarity_3", "rarity_4"})
ALL_RARITY_TOKENS = {"all", "*", "any"}

ALL_CHARACTER_TOKENS = {"all", "*", "any"}
UNIT_ALIASES = {
    "light sound": "light_sound",
    "leo/need": "light_sound",
    "leo need": "light_sound",
    "leo": "light_sound",
    "ln": "light_sound",
    "idol": "idol",
    "mmj": "idol",
    "more more jump": "idol",
    "street": "street",
    "vbs": "street",
    "vivid bad squad": "street",
    "theme park": "theme_park",
    "wxs": "theme_park",
    "wonderlands showtime": "theme_park",
    "school refusal": "school_refusal",
    "n25": "school_refusal",
    "nightcord": "school_refusal",
    "piapro": "piapro",
    "virtual singer": "piapro",
    "vs": "piapro",
    "vocaloid": "piapro",
}


def _rarity_aliases():
    aliases = {}
    for number in (1, 2, 3, 4):
        for token in (
            str(number),
            f"{number}*",
            f"{number}star",
            f"{number}stars",
            f"rarity_{number}",
        ):
            aliases[token] = f"rarity_{number}"
    for token in ("birthday", "bday", "bd", "birth", "rarity_birthday"):
        aliases[token] = "rarity_birthday"
    return aliases


RARITY_ALIASES = _rarity_aliases()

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

REQUEST_TIMEOUT = 60
MAX_REDIRECTS = 5
MAX_ATTEMPTS = 4  # first try + 3 retries
BASE_RETRY_DELAY = 1.0

_print_lock = threading.Lock()


def log(message):
    with _print_lock:
        print(message, flush=True)


def parse_rarities(values):
    """Normalize CLI tokens (e.g. '3,4', 'bday', 'all') to rarity_* keys."""
    wanted = set()
    for value in values:
        for token in value.replace(",", " ").split():
            key = token.lower().strip()
            if key in ALL_RARITY_TOKENS:
                return set(ALL_RARITIES)
            canonical = RARITY_ALIASES.get(key)
            if canonical is None:
                raise ValueError(f"unknown rarity {token!r}")
            wanted.add(canonical)
    if not wanted:
        raise ValueError("no rarity specified")
    return wanted


def format_rarities(rarities):
    return ", ".join(
        RARITY_LABELS[key] for key in RARITY_LABELS if key in rarities
    )


def _normalize_character_token(token):
    key = token.lower().strip()
    key = re.sub(r"[-_]+", " ", key)
    return re.sub(r"\s+", " ", key)


def build_character_index(characters):
    """Build name -> ID aliases and unit -> IDs membership from master data."""
    aliases = {}
    units = {}

    def add(token, char_id):
        key = _normalize_character_token(token)
        if key:
            aliases.setdefault(key, set()).add(char_id)

    for character in characters:
        char_id = character["id"]
        units.setdefault(character.get("unit"), set()).add(char_id)
        add(str(char_id), char_id)

        first = (character.get("firstNameEnglish") or "").strip()
        given = (character.get("givenNameEnglish") or "").strip()
        add(given, char_id)
        add(first, char_id)
        if first and given:
            add(f"{first} {given}", char_id)
            add(f"{given} {first}", char_id)
        add(re.sub(r"^\d+", "", (character.get("modelName") or "").strip()), char_id)
        for field in ("firstName", "givenName", "firstNameRuby", "givenNameRuby"):
            add(character.get(field) or "", char_id)
    return aliases, units


def parse_characters(values, characters, character_map=None):
    """Normalize CLI tokens (IDs, names, full names, units, 'all') to character IDs.

    Tokens are separated by commas; whitespace inside one token is part of a
    name, so a full name must arrive as a single CLI argument (quote it in a
    shell).
    """
    if character_map is None:
        character_map = build_character_map(characters)
    aliases, units = build_character_index(characters)
    wanted = set()
    for value in values:
        for raw in value.split(","):
            key = _normalize_character_token(raw)
            if not key:
                continue
            if key in ALL_CHARACTER_TOKENS:
                return set(character_map)
            unit = UNIT_ALIASES.get(key)
            if unit is not None:
                members = units.get(unit)
                if not members:
                    raise ValueError(
                        f"unit {raw!r} has no characters in the master data"
                    )
                wanted.update(members)
                continue
            matches = aliases.get(key)
            if not matches:
                raise ValueError(f"unknown character {raw!r}")
            if len(matches) > 1:
                candidates = ", ".join(
                    f"{character_map[char_id]} ({char_id})"
                    for char_id in sorted(matches)
                    if char_id in character_map
                )
                raise ValueError(
                    f"ambiguous character {raw!r}: {candidates}; "
                    "use a full name or numeric ID"
                )
            wanted.update(matches)
    if not wanted:
        raise ValueError("no character specified")
    return wanted


def format_characters(wanted, character_map):
    if set(character_map).issubset(wanted):
        return "all"
    names = [
        name
        for char_id, name in sorted(character_map.items())
        if char_id in wanted
    ]
    return ", ".join(names) if names else "none"


class FetchError(Exception):
    """A transient HTTP/transport failure that can be retried."""

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class Task(NamedTuple):
    path: Path
    assetbundle_name: str
    variant: str
    extension: str


def _retry_after(response):
    value = response.getheader("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


class HttpClient:
    """Small HTTP client that reuses one keep-alive connection per host/thread."""

    def __init__(self):
        self._local = threading.local()
        self._connections = []
        self._lock = threading.Lock()

    def _connection(self, parts, timeout):
        key = (parts.hostname, parts.port or 443)
        conns = getattr(self._local, "connections", None)
        if conns is None:
            conns = self._local.connections = {}
        conn = conns.get(key)
        if conn is None or conn.sock is None:
            conn = http.client.HTTPSConnection(parts.hostname, key[1], timeout=timeout)
            conns[key] = conn
            with self._lock:
                self._connections.append(conn)
        else:
            conn.timeout = timeout
        return conn, key

    def _drop_connection(self, key):
        conns = getattr(self._local, "connections", None)
        if conns is not None:
            conns.pop(key, None)

    def get(self, url, timeout=REQUEST_TIMEOUT):
        """Return response bytes, None on 404, or raise FetchError."""
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            parts = urllib.parse.urlsplit(current)
            if parts.scheme != "https" or not parts.hostname:
                raise FetchError(f"unsupported URL: {current}")
            target = parts.path or "/"
            if parts.query:
                target += "?" + parts.query

            conn, key = self._connection(parts, timeout)
            try:
                conn.request("GET", target, headers={"User-Agent": USER_AGENT})
                response = conn.getresponse()
                body = response.read()
            except (OSError, http.client.HTTPException) as e:
                self._drop_connection(key)
                raise FetchError(f"{e} for {current}") from e

            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location:
                    raise FetchError(f"redirect without Location for {current}")
                current = urllib.parse.urljoin(current, location)
                continue
            if response.status == 404:
                return None
            if not 200 <= response.status < 300:
                raise FetchError(
                    f"HTTP {response.status} for {current}",
                    retry_after=_retry_after(response),
                )
            return body
        raise FetchError(f"too many redirects for {url}")

    def close_all(self):
        with self._lock:
            connections = self._connections[:]
            self._connections.clear()
        for conn in connections:
            try:
                conn.close()
            except OSError:
                pass


def fetch(client, url):
    for attempt in range(MAX_ATTEMPTS):
        try:
            return client.get(url)
        except FetchError as e:
            if attempt == MAX_ATTEMPTS - 1:
                raise
            delay = e.retry_after
            if delay is None:
                delay = min(BASE_RETRY_DELAY * 2**attempt, 30.0)
                delay += random.uniform(0, BASE_RETRY_DELAY * 0.5)
            else:
                delay = min(delay, 60.0)
            log(
                f"[RETRY] {e}, attempt {attempt + 1}/{MAX_ATTEMPTS - 1}, "
                f"wait {delay:.1f}s"
            )
            if delay:
                time.sleep(delay)
    raise AssertionError("unreachable")


def fetch_json(client, url):
    data = fetch(client, url)
    if data is None:
        raise RuntimeError(f"master data not found: {url}")
    return json.loads(data.decode("utf-8"))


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
    # Keep the first ID for the whole card, not just the first variant.
    first_id = seen_prefixes.setdefault(key, card_id)
    suffix = card_title if first_id == card_id else f"{card_title}_{card_id}"
    return out_dir / character_name / f"{suffix}_{variant}.{extension}"


def is_spoiler(card, now_ms=None):
    """Cards with a future releaseAt have no uploaded assets yet."""
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    return (card.get("releaseAt") or 0) > now_ms


def build_tasks(
    cards,
    character_map,
    out_dir,
    limit,
    extension,
    include_spoilers=False,
    now_ms=None,
    wanted_rarities=None,
    wanted_characters=None,
):
    tasks = []
    seen_prefixes = {}
    count = 0
    if now_ms is None:
        now_ms = int(time.time() * 1000)
    if wanted_rarities is None:
        wanted_rarities = DEFAULT_RARITIES
    # Lowest card ID keeps the plain prefix, so newly added duplicate titles
    # cannot steal an existing file's name on later runs.
    for card in sorted(cards, key=lambda c: c["id"]):
        rarity = card.get("cardRarityType")
        if rarity not in wanted_rarities:
            continue
        char_id = card.get("characterId")
        if wanted_characters is not None and char_id not in wanted_characters:
            continue
        if not include_spoilers and is_spoiler(card, now_ms):
            continue
        if limit and count >= limit:
            break
        count += 1
        character_name = character_map.get(char_id, f"Unknown_{char_id}")
        raw_prefix = (card.get("prefix") or "").strip()
        card_title = (
            INVALID_PATH_CHARS.sub("_", re.sub(r"^\[+|\]+$", "", raw_prefix))
            or f"card_{card['id']}"
        )
        # 1*, 2* and birthday cards cannot be trained: normal art only.
        variants = ["normal"]
        if rarity in TRAINABLE_RARITIES:
            variants.append("after_training")
            if card.get("assetbundleName") in ONLY_AFTER_TRAINING_ASSETS:
                variants = ["after_training"]
        for variant in variants:
            tasks.append(
                Task(
                    path=resolve_filename(
                        out_dir,
                        character_name,
                        card_title,
                        card["id"],
                        variant,
                        seen_prefixes,
                        extension,
                    ),
                    assetbundle_name=card["assetbundleName"],
                    variant=variant,
                    extension=extension,
                )
            )
    return tasks


def process_task(task, client):
    path = task.path
    if path.exists() and path.stat().st_size > 0:
        return "skipped"

    url = (
        f"{ASSET_BASE}/character/member/{task.assetbundle_name}/"
        f"card_{task.variant}.{task.extension}"
    )
    try:
        data = fetch(client, url)
    except Exception as e:
        log(f"[ERROR] {path}: {e}")
        return "errors"
    if data is None:
        log(f"[WARN] {path} - 404 (asset not on server yet), re-run later")
        return "warnings"

    temp = path.with_name(path.name + ".part")
    try:
        temp.write_bytes(data)
        temp.replace(path)
    except Exception as e:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        log(f"[ERROR] {path}: {e}")
        return "errors"
    log(f"[DOWNLOAD] {path}")
    return "downloaded"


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
    parser.add_argument(
        "-r",
        "--rarity",
        nargs="+",
        default=["3", "4", "birthday"],
        metavar="RARITY",
        help="rarities to download: 1 2 3 4 birthday all "
        "(default: 3 4 birthday)",
    )
    parser.add_argument(
        "-ch",
        "--character",
        nargs="+",
        default=["all"],
        metavar="CHARACTER",
        help="characters to download: name, ID, full name, unit, or all "
        "(default: all); e.g. -ch miku rin piapro",
    )
    parser.add_argument(
        "--include-spoilers",
        action="store_true",
        help="also try cards with a future release date (usually 404)",
    )
    args = parser.parse_args()
    if args.concurrency < 1:
        parser.error("--concurrency must be at least 1")
    if args.limit < 0:
        parser.error("--limit must be 0 or greater")
    try:
        wanted_rarities = parse_rarities(args.rarity)
    except ValueError as e:
        parser.error(f"invalid --rarity: {e}")

    log("Fetching data from sekai master DB...")
    client = HttpClient()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            cards_future = pool.submit(fetch_json, client, CARDS_URL)
            characters_future = pool.submit(fetch_json, client, CHARACTERS_URL)
            cards = cards_future.result()
            characters = characters_future.result()

        extension = "png" if args.png else "webp"
        character_map = build_character_map(characters)
        try:
            wanted_characters = parse_characters(
                args.character, characters, character_map
            )
        except ValueError as e:
            parser.error(f"invalid --character: {e}")
        now_ms = int(time.time() * 1000)
        tasks = build_tasks(
            cards,
            character_map,
            args.output_dir,
            args.limit,
            extension,
            include_spoilers=args.include_spoilers,
            now_ms=now_ms,
            wanted_rarities=wanted_rarities,
            wanted_characters=wanted_characters,
        )

        selected_cards = [
            c
            for c in cards
            if c["cardRarityType"] in wanted_rarities
            and c.get("characterId") in wanted_characters
        ]
        excluded = len(cards) - len(selected_cards)
        spoilers = (
            0
            if args.include_spoilers
            else sum(1 for c in selected_cards if is_spoiler(c, now_ms))
        )
        downloadable = len(selected_cards) - spoilers
        log(
            f"Total cards: {len(cards)}, rarities: {format_rarities(wanted_rarities)}, "
            f"characters: {format_characters(wanted_characters, character_map)}, "
            f"excluded by rarity/character: {excluded}, "
            f"future-release skipped: {spoilers}, downloadable: {downloadable}\n"
        )

        for directory in {task.path.parent for task in tasks}:
            directory.mkdir(parents=True, exist_ok=True)

        stats = Counter()
        with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
            futures = [pool.submit(process_task, task, client) for task in tasks]
            for future in as_completed(futures):
                stats[future.result()] += 1
    except Exception as e:
        print(f"Failed: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        client.close_all()

    log(
        f"\nDone. {stats['downloaded']} downloaded, {stats['skipped']} skipped, "
        f"{stats['warnings']} missing, {stats['errors']} errors."
    )
    if stats["warnings"]:
        log(
            "Tip: 404s usually mean the asset isn't uploaded yet (common for new cards). "
            "Just re-run the script later and it'll pick them up."
        )


if __name__ == "__main__":
    main()
