import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont, ImageOps

from hardback.data.cover import Cover, Font
from test.hardback import skip_tests

BASE = Path(__file__).parent
COVER_IMAGE = BASE / "laser.png"
COVER_RESULT = BASE / "cover_result.png"
COVER = Cover(title="Test", image=str(COVER_IMAGE))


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
                expected = ImageOps.invert(alpha.resize(size, Image.BOX)).convert("RGB")
                actual = Cover(image=str(path), margin=[0, 0], size=list(size)).render()
                self.assertEqual(actual.tobytes(), expected.tobytes())

    def test_title_renders_with_the_default_font(self):
        # A cover with no font set still renders its title: the default
        # font works on every platform, not only on macOS (see #23).
        cover = Cover(title="Test", size=[400, 600], margin=[50, 50])
        ink = ImageOps.invert(cover.render())
        self.assertIsNotNone(ink.getbbox())

    @skip_tests.travis
    def test_cover(self):
        actual = COVER.render()
        expected = Image.open(COVER_RESULT)
        self.assertEqual(actual.tobytes(), expected.tobytes())


if __name__ == "__main__":
    COVER.render().save(COVER_RESULT)
