from html import escape
from pathlib import Path

from ebooklib import epub

from ..data.cover import Cover, png_bytes, thumbnail_image
from ..qr import qr_table
from ..util import chunk_sequence
from .chunk_writer import write_chunks
from .metadata import format as metadata_format


def source_label(sources, index):
    paths = [Path(s) for s in sources]
    target = paths[index]
    if sum(p.name == target.name for p in paths) == 1:
        return target.name

    parts = target.parts
    for depth in range(2, len(parts) + 1):
        suffix = parts[-depth:]
        if sum(p.parts[-depth:] == suffix for p in paths) == 1:
            return Path(*suffix).as_posix()
    return target.as_posix()


def thumbnail(hc, path):
    name = Path(hc.source).name
    caption = escape(name)
    filename = f"thumbnail-{hc.index}.png"
    image = thumbnail_image(path)
    image.thumbnail(Cover().size)
    hc.hardback.add_items(
        epub.EpubImage(
            file_name=filename, media_type="image/png", content=png_bytes(image)
        )
    )
    return epub.EpubHtml(
        title=f"Thumbnail {name}",
        file_name=f"thumbnail-{hc.index}.xhtml",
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


def chapter(hc):
    name = source_label(hc.hardback.desc.sources, hc.index)
    return epub.EpubHtml(
        title=f"Metadata {name}",
        file_name=f"full_chapter_{hc.index}.xhtml",
        content=metadata_html(hc) + qr_html(hc),
    )


def qr(hc):
    return epub.EpubHtml(
        title="QR Codes",
        file_name=f"qr-codes-{hc.index}.xhtml",
        content=qr_html(hc),
    )


def metadata(hc):
    item = epub.EpubHtml(
        title="Metadata",
        file_name=f"metadata_chapter_{hc.index}.xhtml",
        content=metadata_html(hc),
    )
    item.add_item(hc.hardback.book.default_css)
    return item


def toc_entry(hc, meta_item, qr_item):
    label = source_label(hc.hardback.desc.sources, hc.index)
    return (epub.Section(label, href=meta_item.file_name), (meta_item, qr_item))


def qr_html(hc):
    def qr_code_images():
        chunks = write_chunks(hc)
        for f in chunks:
            f = Path(f)
            add_image_item(f)
            hc.hardback.desc.remove_image_files and f.unlink()
            hc.hardback.bar.next_item(f.name)
            yield f.name

    def add_image_item(path):
        result = path.read_bytes()
        item = epub.EpubItem(file_name=path.name, content=result)
        hc.hardback.book.add_item(item)

    c, r = hc.hardback.desc.dimensions
    images = qr_code_images()
    chunks = chunk_sequence.chunk_sequence(images, c, r)
    return "\n".join(qr_table.qr_table(chunks, c, r))


def metadata_html(hc):
    return metadata_format(index=hc.index, **hc.metadata)
