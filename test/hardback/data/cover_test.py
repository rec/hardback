import unittest
from pathlib import Path

from PIL import Image, ImageOps

from hardback.data.cover import Cover, Font
from test.hardback import skip_tests

BASE = Path(__file__).parent
COVER_IMAGE = BASE / "laser.png"
COVER_RESULT = BASE / "cover_result.png"
COVER = Cover(title="Test", image=str(COVER_IMAGE), font=Font(size=100))


class CoverTest(unittest.TestCase):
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

    @skip_tests.travis
    def test_cover(self):
        actual = COVER.render()
        expected = Image.open(COVER_RESULT)
        self.assertEqual(actual.tobytes(), expected.tobytes())


if __name__ == "__main__":
    COVER.render().save(COVER_RESULT)
