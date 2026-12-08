#!/usr/bin/env python3
"""Unit tests for the downloader's selection and filtering logic."""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

import pjskCardsDownloader as dl

try:
    from PIL import Image
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False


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


def image_bytes(color, mode="RGB", size=(16, 16)):
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, format="PNG")
    return buffer.getvalue()


class ThemePathTests(unittest.TestCase):
    def test_theme_link_path(self):
        link = dl.theme_link_path(
            Path("/wallpapers"),
            dl.THEME_DARK,
            "Project Sekai",
            Path("Miku") / "card.webp",
        )
        self.assertEqual(
            link, Path("/wallpapers/Dark/Project Sekai/Miku/card.webp")
        )

    def test_relative_symlink_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "Project Sekai" / "Miku" / "card.webp"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"x")
            link = tmp / "Dark" / "Project Sekai" / "Miku" / "card.webp"

            relative = dl._relative_symlink_target(link, target)

            self.assertFalse(relative.is_absolute())
            self.assertEqual((link.parent / relative).resolve(), target.resolve())

    def test_ensure_theme_links_creates_relative_links_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out_dir = tmp / "Project Sekai"
            real = out_dir / "Miku" / "card.webp"
            real.parent.mkdir(parents=True)
            real.write_bytes(b"x")

            created, kept, conflicts = dl.ensure_theme_links(
                real, out_dir, {dl.THEME_DARK}
            )
            link = tmp / "Dark" / "Project Sekai" / "Miku" / "card.webp"

            self.assertEqual((created, kept, conflicts), (1, 0, 0))
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), real.resolve())
            self.assertFalse(os.readlink(link).startswith("/"))

            created, kept, conflicts = dl.ensure_theme_links(
                real, out_dir, {dl.THEME_DARK}
            )
            self.assertEqual((created, kept, conflicts), (0, 1, 0))

    def test_ensure_theme_links_creates_both_for_borderline(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out_dir = tmp / "Project Sekai"
            real = out_dir / "Miku" / "card.webp"
            real.parent.mkdir(parents=True)
            real.write_bytes(b"x")

            created, kept, conflicts = dl.ensure_theme_links(
                real, out_dir, set(dl.THEME_ORDER)
            )

            self.assertEqual((created, kept, conflicts), (2, 0, 0))
            for theme in dl.THEME_ORDER:
                link = tmp / theme / "Project Sekai" / "Miku" / "card.webp"
                self.assertEqual(link.resolve(), real.resolve())

    def test_ensure_theme_symlink_does_not_overwrite_regular_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "Project Sekai" / "Miku" / "card.webp"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"real")
            link = tmp / "Dark" / "Project Sekai" / "Miku" / "card.webp"
            link.parent.mkdir(parents=True)
            link.write_bytes(b"user data")

            status = dl.ensure_theme_symlink(link, target)

            self.assertEqual(status, "conflict")
            self.assertFalse(link.is_symlink())
            self.assertEqual(link.read_bytes(), b"user data")


@unittest.skipUnless(HAS_PILLOW, "Pillow is required for theme classification")
class ThemeClassificationTests(unittest.TestCase):
    def classify(self, color, mode="RGB"):
        return dl.classify_themes(image_bytes(color, mode=mode))

    def test_black_is_dark(self):
        self.assertEqual(self.classify((0, 0, 0)), {dl.THEME_DARK})

    def test_white_is_light(self):
        self.assertEqual(self.classify((255, 255, 255)), {dl.THEME_LIGHT})

    def test_mid_gray_is_borderline(self):
        self.assertEqual(self.classify((128, 128, 128)), set(dl.THEME_ORDER))

    def test_transparent_image_is_borderline(self):
        self.assertEqual(
            self.classify((0, 0, 0, 0), mode="RGBA"), set(dl.THEME_ORDER)
        )


@unittest.skipUnless(HAS_PILLOW, "Pillow is required for theme classification")
class ThemeProcessTests(unittest.TestCase):
    def test_existing_file_gets_theme_links_without_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out_dir = tmp / "Project Sekai"
            real = out_dir / "Miku" / "card.png"
            real.parent.mkdir(parents=True)
            real.write_bytes(image_bytes((0, 0, 0)))
            task = dl.Task(
                path=real,
                assetbundle_name="res001_no001",
                variant="normal",
                extension="png",
            )

            status, created, kept, conflicts = dl.process_task(task, None, out_dir, tmp)

            self.assertEqual((status, created, kept, conflicts), ("skipped", 1, 0, 0))
            link = tmp / "Dark" / "Project Sekai" / "Miku" / "card.png"
            self.assertEqual(link.resolve(), real.resolve())
            self.assertTrue(real.exists())
            self.assertFalse(real.is_symlink())


@unittest.skipUnless(HAS_PILLOW, "Pillow is required for theme classification")
class ThemeDryRunTests(CaptureOutputMixin, unittest.TestCase):
    def test_dry_run_reports_theme_without_creating_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out_dir = tmp / "Project Sekai"
            tasks = dl.build_tasks(
                CARDS,
                CHARACTER_MAP,
                out_dir,
                0,
                "png",
                now_ms=1_000_000_000_000,
                wanted_rarities={"rarity_4"},
                wanted_characters={21},
            )
            target = tasks[0]
            target.path.parent.mkdir(parents=True)
            target.path.write_bytes(image_bytes((0, 0, 0)))

            output, _ = self.capture(dl.print_dry_run, tasks, out_dir, theme_base=tmp)

            self.assertIn("theme: Dark", output)
            self.assertIn("after download", output)
            self.assertFalse((tmp / "Dark").exists())
            self.assertFalse((tmp / "Light").exists())


if __name__ == "__main__":
    unittest.main()
