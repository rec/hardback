import math
from io import BytesIO
from pathlib import Path

from attr import Factory, dataclass
from PIL import Image, ImageDraw, ImageFont, ImageOps

@dataclass
class Font:
    name: str = ""
    size: int = 0

    def create(self):
        # No font means PIL's own font, which is available everywhere and
        # needs no size. A named font has to exist on the machine, so a
        # title renders on every platform, not only on macOS.
        if not self.name:
            return ImageFont.load_default()

        suffix = Path(self.name).suffix
        if suffix == ".ttf":
            if not self.size:
                raise ValueError("Size must be set for Truetype fonts")
            return ImageFont.truetype(self.name, self.size)

        if suffix == ".pil":
            if self.size:
                raise ValueError("Size cannot be set for Bitmap fonts")
            return ImageFont.load(self.name)

        raise ValueError(f"Do not understand font {self.name}")


def _wrap_line(text, font, width):
    def fits(line):
        left, _, right, _ = font.getbbox(line)
        return right - left <= width

    if fits(text):
        yield text
        return

    line = ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if fits(candidate):
            line = candidate
            continue
        if line:
            yield line
            if fits(word):
                line = word
                continue

        # Filenames and titles without spaces may exceed a whole line.
        line = ""
        for char in word:
            if line and not fits(line + char):
                yield line
                line = ""
            line += char
    yield line


def _title_layer(title, font, width):
    lines = [
        line
        for paragraph in title.split("\n")
        for line in _wrap_line(paragraph, font, width)
    ]
    boxes = [font.getbbox(line) for line in lines]
    w = max(width, max(right - left for left, _, right, _ in boxes))
    top = min(0, min(box[1] for box in boxes))
    height = max(1, max(box[3] for box in boxes) - top)
    gap = 4
    block_height = len(lines) * height + (len(lines) - 1) * gap
    layer = Image.new("RGBA", (w, block_height))
    draw = ImageDraw.Draw(layer)
    for i, (line, (left, _, right, _)) in enumerate(zip(lines, boxes)):
        x = (w - (right - left)) // 2
        # Preserve the original placement of single lines that already fit.
        if len(lines) > 1 or x + left < 0 or x + right > w:
            x -= left
        draw.text((x, i * (height + gap) - top), line, font=font, fill="black")
    return layer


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
        width = self.size[0] - 2 * self.margin[0]
        if width <= 0 and (self.title or self.image):
            raise ValueError("No cover width left inside the margins")
        items = []

        if self.title:
            items.append(_title_layer(self.title, self.font.create(), width))

        if self.image:
            with Image.open(self.image) as source:
                ratio = width / source.width
                new_size = [round(ratio * i) for i in source.size]
                # Expand palette transparency before resampling the image.
                items.append(source.convert("RGBA").resize(new_size, Image.BOX))

        # Extra title lines must not push the artwork off the bottom.
        total = sum(item.height for item in items)
        if self.title:
            available = self.size[1] - (len(items) + 1) * self.margin[1]
            if available <= 0:
                available = self.size[1]
            scale = min(1, available / total, width / items[0].width)
            if scale < 1:
                for item in items:
                    size = tuple(max(1, int(n * scale)) for n in item.size)
                    item.thumbnail(size, Image.Resampling.LANCZOS)
                total = sum(item.height for item in items)

        spacing = (self.size[1] - total) // (len(items) + 1)
        y = spacing
        for item in items:
            x = (self.size[0] - item.width) // 2
            image.paste(item, (x, y), mask=item)
            y += item.height + spacing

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
