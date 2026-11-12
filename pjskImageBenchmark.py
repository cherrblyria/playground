#!/usr/bin/env python3
"""Benchmark PNG vs WebP Project Sekai card assets.

Downloads both formats into memory and compares:
- File size
- Download time
- Total bandwidth saved

Usage:
    python3 pjskImageBenchmark.py
    python3 pjskImageBenchmark.py -n 10
    python3 pjskImageBenchmark.py -n 5 --scan-limit 30
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

CARDS_URL = "https://sekai-world.github.io/sekai-master-db-diff/cards.json"

ASSET_BASE = "https://storage.sekai.best/sekai-jp-assets"
USER_AGENT = "sekai-image-benchmark/1.0"


def fetch_json(url, timeout=60):
    """Fetch and decode JSON."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT},
    )

    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode("utf-8"))


def fetch_asset(url, timeout=60):
    """Download an asset into memory and measure its size and time."""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT},
    )

    start = time.perf_counter()

    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            data = res.read()

        elapsed = time.perf_counter() - start

        return {
            "ok": True,
            "size": len(data),
            "time": elapsed,
            "status": res.status,
        }

    except urllib.error.HTTPError as e:
        elapsed = time.perf_counter() - start

        return {
            "ok": False,
            "size": 0,
            "time": elapsed,
            "status": e.code,
        }

    except urllib.error.URLError as e:
        elapsed = time.perf_counter() - start

        return {
            "ok": False,
            "size": 0,
            "time": elapsed,
            "status": str(e.reason),
        }

    except TimeoutError:
        elapsed = time.perf_counter() - start

        return {
            "ok": False,
            "size": 0,
            "time": elapsed,
            "status": "Timeout",
        }


def build_candidates(cards):
    """Get unique assetbundle names from card metadata."""
    candidates = []
    seen = set()

    for card in cards:
        bundle = card.get("assetbundleName")

        if not bundle or bundle in seen:
            continue

        seen.add(bundle)

        candidates.append(
            {
                "bundle": bundle,
                "card_id": card.get("id", "?"),
                "prefix": (card.get("prefix") or "").strip(),
            }
        )

    return candidates


def format_size(size):
    """Format bytes into human-readable units."""
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MB"

    return f"{size / 1024:.2f} KB"


def benchmark_card(candidate, variant, index):
    """Benchmark one card's PNG and WebP assets."""
    bundle = candidate["bundle"]

    results = {}

    formats = ["png", "webp"]

    # Alternate download order to reduce ordering bias.
    if index % 2 == 1:
        formats.reverse()

    print(f"\n[TEST] {bundle}")
    print(f"       Card ID: {candidate['card_id']}")
    print(f"       Prefix:  {candidate['prefix'] or '-'}")

    for ext in formats:
        url = f"{ASSET_BASE}/character/member/{bundle}/card_{variant}.{ext}"

        result = fetch_asset(url)
        results[ext] = result

        if result["ok"]:
            print(
                f"  [OK] {ext.upper():4} "
                f"{format_size(result['size']):>10} "
                f"{result['time']:.3f}s"
            )
        else:
            print(f"  [MISS] {ext.upper():4} HTTP/Status: {result['status']}")

    return results


def print_summary(results):
    """Print aggregate benchmark results."""
    if not results:
        print("\nNo complete PNG/WebP pairs found.")
        return

    total_png_size = sum(item["png"]["size"] for item in results)
    total_webp_size = sum(item["webp"]["size"] for item in results)

    total_png_time = sum(item["png"]["time"] for item in results)
    total_webp_time = sum(item["webp"]["time"] for item in results)

    print("\n" + "=" * 65)
    print("BENCHMARK RESULTS")
    print("=" * 65)

    print(f"{'Asset':<22}{'PNG':>12}{'WebP':>12}{'Saved':>12}")

    print("-" * 65)

    for item in results:
        png = item["png"]["size"]
        webp = item["webp"]["size"]

        saved = (png - webp) / png * 100 if png else 0

        print(
            f"{item['bundle']:<22}"
            f"{format_size(png):>12}"
            f"{format_size(webp):>12}"
            f"{saved:>11.1f}%"
        )

    print("-" * 65)

    saved = (
        (total_png_size - total_webp_size) / total_png_size * 100
        if total_png_size
        else 0
    )

    print("\nTOTAL")
    print(f"  PNG size:       {format_size(total_png_size)}")
    print(f"  WebP size:      {format_size(total_webp_size)}")
    print(f"  Bandwidth saved: {saved:.2f}%")

    print("\nDOWNLOAD TIME")
    print(f"  PNG:            {total_png_time:.3f}s")
    print(f"  WebP:           {total_webp_time:.3f}s")

    if total_png_time > 0:
        time_saved = (total_png_time - total_webp_time) / total_png_time * 100

        print(f"  Time difference: {time_saved:.2f}%")

    print("\n" + "=" * 65)


def main():
    parser = argparse.ArgumentParser(
        description="Benchmark Project Sekai PNG vs WebP assets."
    )

    parser.add_argument(
        "-n",
        "--count",
        type=int,
        default=5,
        help="number of successful image pairs (default: 5)",
    )

    parser.add_argument(
        "--scan-limit",
        type=int,
        default=30,
        help="maximum unique assets to inspect (default: 30)",
    )

    parser.add_argument(
        "--variant",
        choices=["normal", "after_training"],
        default="normal",
        help="card variant to benchmark (default: normal)",
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=60,
        help="HTTP timeout in seconds (default: 60)",
    )

    args = parser.parse_args()

    if args.count < 1 or args.scan_limit < 1 or args.timeout < 1:
        parser.error("count, scan-limit and timeout must be positive.")

    print("Fetching card metadata...")

    try:
        cards = fetch_json(CARDS_URL, args.timeout)
    except Exception as e:
        print(f"Failed to fetch card metadata: {e}", file=sys.stderr)
        sys.exit(1)

    candidates = build_candidates(cards)[: args.scan_limit]

    print(f"Found {len(candidates)} candidate assets.")
    print(f"Target: {args.count} successful PNG/WebP pairs")
    print(f"Variant: {args.variant}")

    successful = []

    for index, candidate in enumerate(candidates):
        if len(successful) >= args.count:
            break

        try:
            result = benchmark_card(
                candidate,
                args.variant,
                index,
            )
        except Exception as e:
            print(f"[ERROR] {candidate['bundle']}: {e}")
            continue

        if result["png"]["ok"] and result["webp"]["ok"]:
            successful.append(
                {
                    "bundle": candidate["bundle"],
                    "png": result["png"],
                    "webp": result["webp"],
                }
            )
        else:
            print("  [SKIP] Missing one or both formats.")

    print_summary(successful)

    print(f"\nCompleted: {len(successful)}/{args.count} successful pairs.")

    if len(successful) < args.count:
        print("Tip: Increase --scan-limit to inspect more assets.")


if __name__ == "__main__":
    main()
