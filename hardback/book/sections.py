from collections import Counter
from html import escape
from pathlib import Path

from ebooklib.book import EpubBook
from ebooklib.items import EpubHtml, EpubImage

from ..data.cover import Cover, png_bytes, thumbnail_image


def source_labels(sources: list[Path]) -> list[str]:
    """Choose the shortest unique path suffix for each source."""
    counts = Counter(p.parts[-i:] for p in sources for i in range(1, len(p.parts) + 1))
    labels = []
    for path in sources:
        for i in range(1, len(path.parts) + 1):
            suffix = path.parts[-i:]
            if counts[suffix] == 1:
                labels.append(Path(*suffix).as_posix())
                break
        else:
            labels.append(path.as_posix())
    return labels


def thumbnail(ebook: EpubBook, source: Path, path: Path, index: int) -> EpubHtml:
    caption = escape(source.name)
    filename = f"thumbnail-{index}.png"
    image = thumbnail_image(path)
    width, height = Cover().size
    image.thumbnail((width, height))
    ebook.add_item(
        EpubImage(file_name=filename, media_type="image/png", content=png_bytes(image))
    )
    return EpubHtml(
        title=f"Thumbnail {source.name}",
        file_name=f"thumbnail-{index}.xhtml",
        content=(
            '<div style="text-align: center; page-break-inside: avoid; height: 90vh; '
            "display: flex; flex-direction: column; align-items: center; "
            'justify-content: center;">'
            f'<img src="{filename}" alt="{caption}" style="max-width: 100%; '
            'max-height: 72vh; min-height: 0; object-fit: contain;" />'
            '<p style="margin: 1em 0 0; max-width: 100%; flex-shrink: 0; '
            'overflow-wrap: anywhere; word-break: break-word;">'
            f"{caption}</p></div>"
        ),
    )
