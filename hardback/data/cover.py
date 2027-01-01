import math
from io import BytesIO
from pathlib import Path

from attr import Factory, dataclass
from PIL import Image, ImageDraw, ImageFont, ImageOps

DEFAULT_FONT = "/Library/Fonts/Arial.ttf"
DEFAULT_FONT_SIZE = 100
MIN_FONT_SIZE = 12
_FALLBACK_FONTS = (
    DEFAULT_FONT,
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)


def _load_default_font(size):
    for candidate in _FALLBACK_FONTS:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _text_width(font, text):
    if not text:
        return 0
    left, _, right, _ = font.getbbox(text)
    return right - left


def _break_word(word, font, max_width):
    parts = []
    current = ""
    for ch in word:
        candidate = current + ch
        if current and _text_width(font, candidate) > max_width:
            cut = max(current.rfind(sep) for sep in ("_", "-", "/", "."))
            if cut > 0 and _text_width(font, current[cut + 1 :] + ch) <= max_width:
                parts.append(current[: cut + 1])
                current = current[cut + 1 :] + ch
            else:
                parts.append(current)
                current = ch
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts


def _wrap_text(text, font, max_width):
    lines = []
    for paragraph in text.splitlines() or [""]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = ""
        for word in words:
            candidate = f"{current} {word}" if current else word
            if _text_width(font, candidate) <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                    current = ""
                if _text_width(font, word) <= max_width:
                    current = word
                else:
                    pieces = _break_word(word, font, max_width)
                    lines.extend(pieces[:-1])
                    current = pieces[-1]
        if current:
            lines.append(current)
    return lines


@dataclass
class Font:
    name: str = ""
    size: int = 0

    def create(self):
        # No font means PIL's own font, which is available everywhere and
        # needs no size. A named font has to exist on the machine, so a
        # title renders on every platform, not only on macOS.
        if not self.name:
            if self.size < 0:
                raise ValueError("Size cannot be negative")
            if not self.size:
                return ImageFont.load_default()
            return _load_default_font(self.size)

        suffix = Path(self.name).suffix.lower()
        if suffix in (".ttf", ".otf", ".ttc"):
            if self.size <= 0:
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
    for i, (line, (left, _, right, _)) in enumerate(zip(lines, boxes, strict=True)):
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
    font: Font = Factory(lambda: Font(size=DEFAULT_FONT_SIZE))
    margin: list[int] = Factory(lambda: [75, 50])
    size: list[int] = Factory(lambda: [1600, 2560])

    def _layout_title(self, max_width, max_height):
        font = self.font.create()
        if self.title.splitlines() == [self.title]:
            left, _, right, bottom = font.getbbox(self.title)
            width = right - left
            if width <= max_width and bottom <= max_height:
                x = (self.size[0] - width) // 2
                if (
                    x + left >= self.margin[0]
                    and x + right <= self.size[0] - self.margin[0]
                ):
                    return font, [(self.title, x, 0)], bottom

        def measure(active_font):
            lines = _wrap_text(self.title, active_font, max_width)
            _, ref_top, _, ref_bottom = active_font.getbbox("Ag")
            base_height = max(1, ref_bottom - ref_top)
            line_step = base_height + 4
            raw = []
            min_y = None
            max_y = 0
            widest = 0
            for idx, line in enumerate(lines):
                baseline_y = idx * line_step
                if not line:
                    max_y = max(max_y, baseline_y + base_height)
                    continue
                left, top, right, bottom = active_font.getbbox(line)
                width = right - left
                widest = max(widest, width)
                x = (self.size[0] - width) // 2 - left
                raw.append((line, x, baseline_y))
                line_top = baseline_y + top
                line_bottom = baseline_y + bottom
                min_y = line_top if min_y is None else min(min_y, line_top)
                max_y = max(max_y, line_bottom)
            offset_y = -(min_y or 0)
            placed = [(line, x, baseline_y + offset_y) for line, x, baseline_y in raw]
            return placed, max(1, max_y + offset_y), widest

        placed, total_height, widest = measure(font)
        size = self.font.size
        while (
            total_height > max_height or widest > max_width
        ) and size > MIN_FONT_SIZE:
            next_size = max(MIN_FONT_SIZE, int(size * 0.85))
            if next_size == size:
                next_size = size - 1
            size = next_size
            font = Font(name=self.font.name, size=size).create()
            placed, total_height, widest = measure(font)

        return font, placed, total_height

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
        draw = ImageDraw.Draw(image)
        items = []
        max_width = max(1, self.size[0] - 2 * self.margin[0])
        title_height = 0

        if self.title:
            avail_height = self.size[1] - (3 if self.image else 2) * self.margin[1]
            max_title_height = max(
                1,
                min(int(self.size[1] * 0.4), avail_height)
                if self.image
                else avail_height,
            )
            font, placed_lines, title_height = self._layout_title(
                max_width, max_title_height
            )

            def run_title(y):
                for line, x, dy in placed_lines:
                    draw.text((x, y + dy), text=line, font=font, fill="black")

            items.append((run_title, title_height))

        if self.image:
            gap_count = 3 if self.title else 2
            max_image_height = max(
                1, self.size[1] - title_height - gap_count * self.margin[1]
            )
            with Image.open(self.image) as source:
                ratio = min(max_width / source.width, max_image_height / source.height)
                new_size = [max(1, round(ratio * i)) for i in source.size]
                # Expand palette transparency before resampling the image.
                cimage = source.convert("RGBA").resize(new_size, Image.Resampling.BOX)
            img_x = (self.size[0] - new_size[0]) // 2

            def run_image(y, cimage=cimage, img_x=img_x):
                image.paste(cimage, (img_x, y), mask=cimage)

            items.append((run_image, new_size[1]))

        if items:
            remains = self.size[1] - sum(height for _, height in items)
            spacing = max(0, int(remains / (len(items) + 1)))
            y = spacing
            for run, height in items:
                run(y)
                y += height + spacing

        return image


def png_bytes(image):
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def thumbnail_image(path):
    with Image.open(path) as source:
        # Apply the camera orientation and expand palette alpha before resizing.
        return ImageOps.exif_transpose(source).convert("RGBA")


# See https://blog.reedsy.com/book-cover-dimensions/
