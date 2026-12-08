# Vibe Coded Stuffs

Small, standalone Python scripts for working with Project Sekai card assets. Both scripts use only the Python standard library — no `pip install` needed.

## Scripts

### `pjskCardsDownloader.py`

Downloads card artwork from [sekai.best](https://sekai.best) into a folder organized by character:

```
<OUTPUT_DIR>/<Character>/<Card title>_<variant>.webp
```

3★ and 4★ cards get both `normal` and `after_training` variants; birthday cards (and a few special cases) get only the available variant. Already downloaded files are skipped, transient HTTP errors are retried, and cards with a future release date are ignored by default (their assets usually 404 until release).

```sh
python3 pjskCardsDownloader.py [OUTPUT_DIR] [options]
```

Examples:

```sh
# Default: 3★/4★/birthday cards into ~/Wallpapers/Project Sekai
python3 pjskCardsDownloader.py

# Download only 4★ and birthday cards into ./cards
python3 pjskCardsDownloader.py ./cards -r 4 birthday

# Everything, in PNG, with 8 parallel downloads
python3 pjskCardsDownloader.py ./cards -r all -p -c 8

# Only Miku and Rin's 4★ cards
python3 pjskCardsDownloader.py ./cards -r 4 -ch miku rin

# All VIRTUAL SINGER cards, including spoilers
python3 pjskCardsDownloader.py ./cards -ch piapro --include-spoilers

# Full names with spaces must be quoted as one argument
python3 pjskCardsDownloader.py ./cards -ch "hinomori shiho"

# Try a small batch, including unreleased cards
python3 pjskCardsDownloader.py ./cards --limit 10 --include-spoilers

# Preview a filtered run without downloading anything
python3 pjskCardsDownloader.py ./cards -r 4 -ch ln --dry-run

# Keep wallpapers in place, add Dark/Light symlinks for wallpaper pickers
python3 pjskCardsDownloader.py --split-by-theme

# Discover characters, IDs, aliases and units
python3 pjskCardsDownloader.py --list-characters
python3 pjskCardsDownloader.py --list-characters miku piapro
python3 pjskCardsDownloader.py --list-units
```

| Option | Description |
| --- | --- |
| `OUTPUT_DIR` | Destination directory (default: `~/Wallpapers/Project Sekai`) |
| `-c`, `--concurrency N` | Number of parallel downloads (default: 16) |
| `--limit N` | Stop after N cards; `0` means no limit (default: 0) |
| `-p`, `--png` | Download PNG instead of WebP (default: WebP) |
| `-r`, `--rarity RARITY ...` | Rarities to download: `1 2 3 4 birthday all`. Aliases like `3*`, `bday`, and comma-separated values (`3,4`) are accepted (default: `3 4 birthday`) |
| `-ch`, `--character CHARACTER ...` | Characters to download: numeric ID, given/surname, full name, unit, or `all`. Comma-separated values and aliases like `ln`, `mmj`, `vbs`, `wxs`, `n25`, `piapro` are accepted (default: `all`) |
| `--include-spoilers` | Also attempt cards with a future release date (usually 404) |
| `--dry-run` | Show the tasks a run would perform; no files or directories are created |
| `--split-by-theme` | Add `Dark/` and `Light/` symlinks next to the output directory based on image luminance (off by default; needs Pillow) |
| `--list-characters [CHARACTER ...]` | Print character IDs, names, units and aliases; accepts the same filters as `-ch` |
| `--list-units` | Print unit keys, CLI aliases and current members |

Characters are selected by exact token; a shared surname such as `hinomori` is rejected with suggestions — use a full name (`"hinomori shiho"`, or `hinomori_shiho`) or an ID (`4`) instead. Japanese names and rubies also work. Unit tokens expand to the unit's members using the live master data.

`--dry-run`, `--list-characters` and `--list-units` still fetch card/character metadata, but they never download images or write to the output directory. Use them to verify a filter before running a real download.

### Theme symlinks

`--split-by-theme` is off by default. When enabled, real card files stay in the output directory exactly as before, and the script adds relative symlinks next to it:

```
~/Wallpapers/
  Project Sekai/            # real files, unchanged
    Hatsune Miku/
      card_normal.webp
  Dark/
    Project Sekai/
      Hatsune Miku/
        card_normal.webp -> ../../../Project Sekai/Hatsune Miku/card_normal.webp
  Light/
    Project Sekai/
      Hatsune Miku/
        card_normal.webp -> ../../../Project Sekai/Hatsune Miku/card_normal.webp
```

The theme is decided by average luminance: clearly dark images go to `Dark/`, clearly light images to `Light/`, and borderline images are linked in **both** folders. Images that already exist are classified from the local file, so enabling the feature later does not re-download anything. `--dry-run --split-by-theme` reports the theme of existing files without creating symlinks.

Pillow is only required for this opt-in feature; normal downloads still use the standard library. The dev shell includes it (`nix develop`), or install it with `python3 -m pip install --user pillow`.

Re-run the script later to pick up cards whose assets were not uploaded yet.

### `pjskImageBenchmark.py`

Compares PNG and WebP card assets: file size, download time, and bandwidth saved. Both formats are downloaded into memory (nothing is written to disk), and the download order alternates between cards to reduce timing bias.

```sh
python3 pjskImageBenchmark.py [options]
```

Examples:

```sh
python3 pjskImageBenchmark.py                          # 5 pairs, normal variant
python3 pjskImageBenchmark.py -n 10 --scan-limit 50
python3 pjskImageBenchmark.py -n 5 --variant after_training
```

| Option | Description |
| --- | --- |
| `-n`, `--count N` | Number of successful PNG/WebP pairs to collect (default: 5) |
| `--scan-limit N` | Maximum number of unique assets to inspect (default: 30) |
| `--variant {normal,after_training}` | Card variant to benchmark (default: `normal`) |
| `--timeout S` | HTTP timeout in seconds (default: 60) |

## Setup

Requires Python 3 and an internet connection. With Nix, you can enter the provided dev shell:

```sh
nix develop
```

## Data sources

- Card and character metadata: [sekai-world/sekai-master-db-diff](https://github.com/sekai-world/sekai-master-db-diff)
- Card images: `storage.sekai.best` (Project Sekai JP assets)
