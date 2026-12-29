import math
from io import BytesIO
from pathlib import Path

from attr import Factory, dataclass
from PIL import Image, ImageDraw, ImageFont, ImageOps

# TODO: this only works for MacOS
DEFAULT_FONT = "/Library/Fonts/Arial.ttf"


@dataclass
class Font:
    name: str = ""
    size: int = 0

    def create(self):
        name = self.name or DEFAULT_FONT
        suffix = Path(name).suffix
        if suffix == ".ttf":
            if not self.size:
                raise ValueError("Size must be set for Truetype fonts")
            return ImageFont.truetype(name, self.size)

        if suffix == ".pil":
            if self.size:
                raise ValueError("Size cannot be set for Bitmap fonts")
            return ImageFont.load(name)

        raise ValueError(f"Do not understand font {name}")


@dataclass
class Cover:
    title: str = ""
    image: str = ""
    font: Font = Factory(Font)
    margin: list[int] = Factory(lambda: [75, 50])
    size: list[int] = Factory(lambda: [1600, 2560])

    def render_matrix(self, paths):
        image = Image.new("RGB", self.size, "white")
        rows = math.ceil(math.sqrt(len(paths)))
        columns = math.ceil(len(paths) / rows)
        left, top = self.margin
        width = (image.width - 2 * left) // columns
        height = (image.height - 2 * top) // rows
        gap = min(width, height) // 16
        for index, path in enumerate(paths):
            row, column = divmod(index, columns)
            count = min(columns, len(paths) - row * columns)
            tile = thumbnail_image(path)
            scale = min((width - gap) / tile.width, (height - gap) / tile.height)
            size = tuple(max(1, round(side * scale)) for side in tile.size)
            tile = tile.resize(size, Image.Resampling.LANCZOS)
            x = (image.width - count * width) // 2 + column * width
            x += (width - tile.width) // 2
            y = top + row * height + (height - tile.height) // 2
            image.paste(tile, (x, y), mask=tile)
        return image

    def render(self):
        image = Image.new("RGB", self.size, "white")
        draw = ImageDraw.Draw(image)
        items = []

        if self.title:
            font = self.font.create()
            left, _, right, bottom = font.getbbox(self.title)
            x = (self.size[0] - (right - left)) // 2

            def run(y):
                draw.text((x, y), text=self.title, font=font, fill="black")

            items.append((run, bottom))

        if self.image:
            with Image.open(self.image) as source:
                ratio = (self.size[0] - 2 * self.margin[0]) / source.width
                new_size = [round(ratio * i) for i in source.size]
                # Expand palette transparency before resampling the image.
                cimage = source.convert("RGBA").resize(new_size, Image.BOX)

            def run(y):
                image.paste(cimage, (self.margin[0], y), mask=cimage)

            items.append((run, new_size[1]))

        if items:
            remains = self.size[1] - sum(height for run, height in items)
            spacing = int(remains / (len(items) + 1))
            y = spacing
            for run, height in items:
                run(y)
                y += height + spacing

        return image


def thumbnail_image(path):
    with Image.open(path) as source:
        # Apply the camera orientation and expand palette alpha before resizing.
        return ImageOps.exif_transpose(source).convert("RGBA")


def png_bytes(image):
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


# See https://blog.reedsy.com/book-cover-dimensions/
