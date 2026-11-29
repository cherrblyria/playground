#!/usr/bin/env python3
"""Unit tests for the downloader's selection and filtering logic."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import pjskCardsDownloader as dl


CHARACTERS = [
    {
        "id": 4,
        "firstNameEnglish": "HINOMORI",
        "givenNameEnglish": "SHIHO",
        "firstName": "日野森",
        "givenName": "志歩",
        "firstNameRuby": "ひのもり",
        "givenNameRuby": "しほ",
        "modelName": "04shiho",
        "unit": "light_sound",
    },
    {
        "id": 8,
        "firstNameEnglish": "HINOMORI",
        "givenNameEnglish": "SHIZUKU",
        "firstName": "日野森",
        "givenName": "雫",
        "modelName": "08shizuku",
        "unit": "idol",
    },
    {
        "id": 12,
        "firstNameEnglish": "AOYAGI",
        "givenNameEnglish": "TOYA",
        "modelName": "12touya",
        "unit": "street",
    },
    {
        "id": 17,
        "firstNameEnglish": "YOISAKI",
        "givenNameEnglish": "KANADE",
        "modelName": "17kanade",
        "unit": "school_refusal",
    },
    {
        "id": 21,
        "firstNameEnglish": "HATSUNE",
        "givenNameEnglish": "MIKU",
        "modelName": "21miku",
        "unit": "piapro",
    },
    {
        "id": 22,
        "firstNameEnglish": "KAGAMINE",
        "givenNameEnglish": "RIN",
        "modelName": "22rin",
        "unit": "piapro",
    },
    {
        "id": 25,
        "givenNameEnglish": "MEIKO",
        "modelName": "25meiko",
        "unit": "piapro",
    },
]

CHARACTER_MAP = dl.build_character_map(CHARACTERS)

CARDS = [
    {
        "id": 1,
        "cardRarityType": "rarity_4",
        "characterId": 4,
        "prefix": "Shiho card",
        "assetbundleName": "res001_no001",
        "releaseAt": 0,
    },
    {
        "id": 2,
        "cardRarityType": "rarity_4",
        "characterId": 21,
        "prefix": "Miku card",
        "assetbundleName": "res021_no001",
        "releaseAt": 0,
    },
    {
        "id": 3,
        "cardRarityType": "rarity_4",
        "characterId": 21,
        "prefix": "Miku card 2",
        "assetbundleName": "res021_no002",
        "releaseAt": 0,
    },
    {
        "id": 4,
        "cardRarityType": "rarity_3",
        "characterId": 21,
        "prefix": "Miku 3star",
        "assetbundleName": "res021_no003",
        "releaseAt": 0,
    },
    {
        "id": 5,
        "cardRarityType": "rarity_4",
        "characterId": 22,
        "prefix": "Rin future card",
        "assetbundleName": "res022_no001",
        "releaseAt": 4_102_444_800_000,  # 2100-01-01
    },
]


class ParseCharactersTests(unittest.TestCase):
    def parse(self, *values):
        return dl.parse_characters(list(values), CHARACTERS, CHARACTER_MAP)

    def test_ids_names_and_full_names(self):
        self.assertEqual(self.parse("4", "miku"), {4, 21})
        self.assertEqual(self.parse("hinomori shiho"), {4})
        self.assertEqual(self.parse("hinomori_shiho"), {4})
        self.assertEqual(self.parse("shiho hinomori"), {4})
        self.assertEqual(self.parse("touya", "toya"), {12})
        self.assertEqual(self.parse("しほ"), {4})

    def test_units_and_all(self):
        self.assertEqual(self.parse("piapro"), {21, 22, 25})
        self.assertEqual(self.parse("virtual_singer"), {21, 22, 25})
        self.assertEqual(self.parse("ln"), {4})
        self.assertEqual(self.parse("n25"), {17})
        self.assertEqual(self.parse("4,mmj"), {4, 8})
        self.assertEqual(self.parse("all", "miku"), {4, 8, 12, 17, 21, 22, 25})

    def test_numeric_id_beats_unit_nickname(self):
        self.assertEqual(self.parse("25"), {25})
        self.assertEqual(self.parse("meiko"), {25})

    def test_unknown_and_ambiguous(self):
        with self.assertRaisesRegex(ValueError, "unknown character"):
            self.parse("nobody")
        with self.assertRaisesRegex(
            ValueError, "ambiguous character.*Hinomori Shiho.*Hinomori Shizuku"
        ):
            self.parse("hinomori")
        with self.assertRaisesRegex(ValueError, "no character specified"):
            self.parse("")


class FilterTests(unittest.TestCase):
    def build(self, limit=0, rarities=None, characters=None, **kwargs):
        return dl.build_tasks(
            CARDS,
            CHARACTER_MAP,
            Path("/out"),
            limit,
            "webp",
            now_ms=1_000_000_000_000,
            wanted_rarities=rarities or {"rarity_4"},
            wanted_characters=characters,
            **kwargs,
        )

    def test_character_and_rarity_filters_with_limit(self):
        tasks = self.build(limit=1, characters={21})
        self.assertEqual(len(tasks), 2)  # one card, normal + after_training
        self.assertTrue(
            all(task.path.parent == Path("/out/Hatsune Miku") for task in tasks)
        )
        self.assertEqual(
            {task.assetbundle_name for task in tasks}, {"res021_no001"}
        )

    def test_spoilers_skipped_within_selected_characters(self):
        tasks = self.build(characters={21, 22})
        self.assertEqual(len(tasks), 4)  # Rin's future-release card is skipped
        self.assertNotIn("Kagamine Rin", {task.path.parent.name for task in tasks})

    def test_no_character_filter_keeps_all_cards(self):
        tasks = self.build(characters=set(CHARACTER_MAP))
        self.assertEqual(len(tasks), 6)

    def test_format_characters(self):
        self.assertEqual(
            dl.format_characters(set(CHARACTER_MAP), CHARACTER_MAP), "all"
        )
        self.assertEqual(
            dl.format_characters({21, 22}, CHARACTER_MAP),
            "Hatsune Miku, Kagamine Rin",
        )
        self.assertEqual(dl.format_characters(set(), CHARACTER_MAP), "none")


class CaptureOutputMixin:
    def capture(self, func, *args, **kwargs):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            result = func(*args, **kwargs)
        return buffer.getvalue(), result


class ListOutputTests(CaptureOutputMixin, unittest.TestCase):
    def test_list_characters(self):
        output, _ = self.capture(dl.print_character_list, CHARACTERS, CHARACTER_MAP)
        self.assertIn("Characters (7)", output)
        self.assertIn("Hatsune Miku", output)
        self.assertIn("piapro", output)
        self.assertIn("shiho", output)
        self.assertIn("しほ", output)

    def test_list_characters_filter(self):
        output, _ = self.capture(
            dl.print_character_list, CHARACTERS, CHARACTER_MAP, {21}
        )
        self.assertIn("Characters (1)", output)
        self.assertIn("Hatsune Miku", output)
        self.assertNotIn("Kagamine Rin", output)

    def test_list_units(self):
        output, _ = self.capture(dl.print_unit_list, CHARACTERS, CHARACTER_MAP)
        self.assertIn("Units (5)", output)
        self.assertIn("light_sound", output)
        self.assertIn("ln", output)
        self.assertIn("Hinomori Shiho", output)


class DryRunTests(CaptureOutputMixin, unittest.TestCase):
    def test_existing_asset_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "card.webp"
            self.assertFalse(dl.is_existing_asset(path))
            path.write_bytes(b"x")
            self.assertTrue(dl.is_existing_asset(path))
            path.write_bytes(b"")
            self.assertFalse(dl.is_existing_asset(path))

    def test_dry_run_reports_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "cards"
            tasks = dl.build_tasks(
                CARDS,
                CHARACTER_MAP,
                out_dir,
                0,
                "webp",
                now_ms=1_000_000_000_000,
                wanted_rarities={"rarity_4"},
                wanted_characters={21},
            )
            self.assertEqual(len(tasks), 4)

            existing = tasks[0].path
            existing.parent.mkdir(parents=True, exist_ok=True)
            existing.write_bytes(b"already here")
            before = sorted(str(p.relative_to(tmp)) for p in Path(tmp).rglob("*"))

            output, stats = self.capture(dl.print_dry_run, tasks, out_dir)
            after = sorted(str(p.relative_to(tmp)) for p in Path(tmp).rglob("*"))

            self.assertEqual(before, after)
            self.assertEqual(stats["downloaded"], 3)
            self.assertEqual(stats["skipped"], 1)
            self.assertIn("[NEW]", output)
            self.assertIn("[EXISTS]", output)
            self.assertIn("would download", output)
            self.assertIn("Directories that would be created", output)


if __name__ == "__main__":
    unittest.main()
