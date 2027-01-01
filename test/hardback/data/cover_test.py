import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont, ImageOps

from hardback.data.cover import (
    DEFAULT_FONT,
    MIN_FONT_SIZE,
    Cover,
    Font,
    _break_word,
    _text_width,
    _wrap_text,
)

BASE = Path(__file__).parent
COVER_IMAGE = BASE / "laser.png"
COVER_RESULT = BASE / "cover_result.png"
COVER = Cover(title="Test", image=str(COVER_IMAGE))


def _has_dark_pixels(image: Image.Image, box: tuple[int, int, int, int]) -> bool:
    crop = image.crop(box).convert("L")
    return min(crop.get_flattened_data()) < 200


class CoverTest(unittest.TestCase):
    def test_wrap_title(self):
        font = ImageFont.load_default()
        for title, wrapped in [
            ("Archive 2026", "Archive\n2026"),
            ("WWWWWWWWW", "WWWW\nWWWW\nW"),
            ("Archive\n2026", "Archive\n2026"),
            ("Archive", "Archive"),
        ]:
            with self.subTest(title=title):
                expected = Image.new("RGB", (160, 160))
                ImageDraw.Draw(expected).multiline_text(
                    (0, 0), wrapped, font=font, fill="white", align="center"
                )
                width = max(font.getbbox(s)[2] for s in wrapped.splitlines())
                cover = Cover(title=title, size=[width + 20, 160], margin=[10, 5])
                with patch.object(Font, "create", return_value=font):
                    ink = ImageOps.invert(cover.render())

                left, _, right, _ = ink.getbbox()
                self.assertGreaterEqual(left, 10)
                self.assertLessEqual(right, cover.size[0] - 10)
                # Check every glyph, not just the outer bounds.
                self.assertEqual(
                    ink.crop(ink.getbbox()), expected.crop(expected.getbbox())
                )

    def test_long_title_with_image(self):
        cover = Cover(
            title="Archive " * 12, image="art.png", size=[100, 120], margin=[10, 5]
        )
        art = Image.new("RGB", (80, 80), "red")
        with patch.object(Font, "create", return_value=ImageFont.load_default()):
            with patch.object(Image, "open", return_value=art):
                result = cover.render()

        # The title should stay above the artwork with room for both margins.
        ink = ImageOps.invert(result)
        left, top, right, bottom = ink.getbbox()
        self.assertGreaterEqual(left, 10)
        self.assertGreaterEqual(top, 5)
        self.assertLessEqual(right, 90)
        self.assertLessEqual(bottom, 115)
        self.assertIsNotNone(ink.getchannel("R").getbbox())
        self.assertEqual(result.getpixel((50, bottom - 1)), (255, 0, 0))

    def test_palette_transparency(self):
        # psych.png is black ink at varying opacities. The transparent
        # palette entry is green, but none of that green should be visible.
        path = BASE / "psych.png"
        with Image.open(path) as source:
            alpha = source.convert("RGBA").getchannel("A")
        for size in (alpha.size, (128, 128)):
            with self.subTest(size=size):
                expected = ImageOps.invert(
                    alpha.resize(size, Image.Resampling.BOX)
                ).convert("RGB")
                actual = Cover(image=str(path), margin=[0, 0], size=list(size)).render()
                self.assertEqual(actual.tobytes(), expected.tobytes())

    def test_title_renders_with_the_default_font(self):
        # A cover with no font set still renders its title: the default
        # font works on every platform, not only on macOS (see #23).
        cover = Cover(title="Test", size=[400, 600], margin=[50, 50])
        ink = ImageOps.invert(cover.render())
        self.assertIsNotNone(ink.getbbox())

    def test_title_is_rendered(self):
        title_only = Cover(title="Hardback Archive").render()
        self.assertEqual(title_only.size, (1600, 2560))
        self.assertTrue(_has_dark_pixels(title_only, (75, 50, 1525, 2510)))

        without_title = Cover(image=str(COVER_IMAGE)).render()
        with_title = Cover(title="Laser Backup", image=str(COVER_IMAGE)).render()
        self.assertNotEqual(without_title.tobytes(), with_title.tobytes())
        # Top third should contain rendered title ink on the titled cover.
        self.assertTrue(_has_dark_pixels(with_title, (75, 50, 1525, 650)))

    def test_wrap_and_break_text(self):
        font = Font(size=30).create()
        max_w = (
            max(
                _text_width(font, "alpha_beta_"),
                _text_width(font, "gamma_delta"),
            )
            + 2
        )

        self.assertEqual(
            _break_word("alpha_beta_gamma_delta", font, max_w),
            ["alpha_beta_", "gamma_delta"],
        )
        self.assertEqual(
            _wrap_text("alpha beta gamma delta", font, max_w),
            ["alpha beta", "gamma delta"],
        )
        self.assertEqual(
            _wrap_text("first\n\nsecond", font, 500),
            ["first", "", "second"],
        )
        broken = _break_word("ABCDEFGHIJKLMNOP", font, _text_width(font, "ABCD"))
        self.assertGreaterEqual(len(broken), 4)
        self.assertEqual("".join(broken), "ABCDEFGHIJKLMNOP")
        for piece in broken:
            self.assertLessEqual(_text_width(font, piece), _text_width(font, "ABCD"))

    def test_layout_title_fast_path_and_shrinking(self):
        short = Cover(title="Hi", size=[400, 600], margin=[20, 20], font=Font(size=40))
        font, placed, height = short._layout_title(360, 240)
        self.assertEqual(len(placed), 1)
        text, x, dy = placed[0]
        left, _, right, bottom = font.getbbox("Hi")
        self.assertEqual(text, "Hi")
        self.assertEqual(x, (400 - (right - left)) // 2)
        self.assertEqual(dy, 0)
        self.assertEqual(height, bottom)

        huge = Cover(
            title=" ".join(["ArchiveWord"] * 15),
            size=[400, 300],
            margin=[20, 20],
            font=Font(size=60),
        )
        shrunk_font, shrunk_lines, total_h = huge._layout_title(360, 120)
        self.assertLess(shrunk_font.size, 60)
        self.assertGreaterEqual(shrunk_font.size, MIN_FONT_SIZE)
        self.assertGreater(len(shrunk_lines), 1)
        self.assertGreater(shrunk_lines[1][2], shrunk_lines[0][2])
        self.assertLessEqual(total_h, 120)
        for line, lx, _ in shrunk_lines:
            l_left, _, l_right, _ = shrunk_font.getbbox(line)
            self.assertGreaterEqual(lx + l_left, 20)
            self.assertLessEqual(lx + l_right, 380)

        cr_cover = Cover(
            title="First\rSecond", size=[400, 300], margin=[20, 20], font=Font(size=30)
        )
        _, cr_lines, _ = cr_cover._layout_title(360, 120)
        self.assertEqual([line for line, _, _ in cr_lines], ["First", "Second"])

    def test_long_title_wraps_within_margins(self):
        margin_x, margin_y = 75, 50
        titles = [
            "A Very Long Book Title That Would Otherwise Be Cut Off "
            "On Both Left And Right Sides Of The Cover",
            "2026_12_29_full_system_archive_without_any_spaces_whatsoever_backup_v1.tar.gz",
            "X" * 80,
            " ".join(["LongTitleWord"] * 60),
            "Line One\n\nLine Two",
        ]
        for title in titles:
            with self.subTest(title=title[:30]):
                rendered = Cover(
                    title=title,
                    image=str(COVER_IMAGE),
                    margin=[margin_x, margin_y],
                ).render()
                w, h = rendered.size
                # White side margins show the title was not clipped.
                self.assertFalse(_has_dark_pixels(rendered, (0, 0, margin_x - 1, h)))
                self.assertFalse(
                    _has_dark_pixels(rendered, (w - margin_x + 1, 0, w, h))
                )
                # Title ink must be visible inside the upper safe area.
                self.assertTrue(
                    _has_dark_pixels(rendered, (margin_x, 0, w - margin_x, h // 2))
                )

    def test_tall_image_with_title_stays_in_bounds_without_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            tall_path = Path(tmp) / "tall.png"
            Image.new("RGB", (200, 1000), (0, 0, 255)).save(tall_path)
            rendered = Cover(
                title="Portrait Photo Backup",
                image=str(tall_path),
                size=[400, 600],
                margin=[20, 20],
                font=Font(size=40),
            ).render()
            self.assertEqual(rendered.size, (400, 600))
            px = rendered.load()
            black_ys = [
                y
                for y in range(600)
                for x in range(400)
                if px[x, y][0] < 50 and px[x, y][1] < 50 and px[x, y][2] < 50
            ]
            blue_ys = [
                y
                for y in range(600)
                for x in range(400)
                if px[x, y][2] > 200 and px[x, y][0] < 50
            ]
            self.assertTrue(black_ys, "Expected rendered black title pixels")
            self.assertTrue(blue_ys, "Expected pasted blue portrait image pixels")
            self.assertLess(
                max(black_ys),
                min(blue_ys),
                "Title and portrait image must not overlap vertically",
            )

    def test_font_validation(self):
        self.assertIsNotNone(Font().create())
        with self.assertRaises(ValueError):
            Font(size=-5).create()
        with self.assertRaises(ValueError):
            Font(name="custom.ttf", size=0).create()
        with self.assertRaises(ValueError):
            Font(name="custom.ttf", size=-5).create()
        with self.assertRaises(ValueError):
            Font(name="bitmap.pil", size=12).create()
        with self.assertRaises(OSError):
            Font(name="/nonexistent/missing.pil", size=0).create()
        with self.assertRaises(ValueError):
            Font(name="unsupported.woff2", size=12).create()
        with self.assertRaises(OSError):
            Font(name="/nonexistent/missing.ttf", size=12).create()

    @unittest.skipUnless(
        Path(DEFAULT_FONT).exists(), f"Requires {DEFAULT_FONT} for exact pixel test"
    )
    def test_cover(self):
        actual = COVER.render()
        expected = Image.open(COVER_RESULT)
        self.assertEqual(actual.tobytes(), expected.tobytes())


if __name__ == "__main__":
    COVER.render().save(COVER_RESULT)
