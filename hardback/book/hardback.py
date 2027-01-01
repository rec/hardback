from collections.abc import Iterator
from contextlib import ExitStack, closing, nullcontext
from hashlib import sha256
from itertools import islice
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZipFile

from ebooklib.book import EpubBook
from ebooklib.items import EpubHtml, EpubNav, EpubNcx
from ebooklib.toc import Section
from ebooklib.writer import write_epub
from tqdm import tqdm

from ..data.spec import BookSpec
from ..qr.qr_table import qr_table
from ..util.chunk_sequence import chunk_sequence
from ..util.files import require_file
from ..util.publish import publication
from .chunk_writer import ChunkWriter
from .css import make_css
from .metadata import Metadata, counts
from .sections import source_labels, thumbnail


def write_book(spec: BookSpec, *, overwrite: bool = False) -> Path:
    """Write all sources and return the path of the verified EPUB."""
    target = spec.destination
    _check_inputs(spec, target)
    qr = spec.qr.resolved()
    with publication(target, overwrite=overwrite) as temporary:
        records = [Metadata.from_source(p, qr, spec.dimensions) for p in spec.sources]
        for record in records:
            qr.validate_source(record.block.count, len(record.payload()))
        identifier = (
            spec.book.identifier
            or sha256("".join(m.sha256 for m in records).encode()).hexdigest()
        )
        ebook = EpubBook()
        spec.book.apply(ebook, spec.sources, identifier)
        style = ebook.add_item(make_css("default", spec.book.stylesheet))
        nav = EpubNav()
        nav.add_item(ebook.add_item(make_css("nav")))
        ebook.add_item(EpubNcx())
        ebook.add_item(nav)
        if (cover := ebook.get_item_with_id("cover")) is not None:
            cover.is_linear = True
            ebook.spine.append(cover)
        ebook.spine.append(nav)

        directory = None
        if not spec.remove_image_files:
            spec.qr_image_dir.mkdir(parents=True, exist_ok=True)
            directory = Path(mkdtemp(prefix="hardback-", dir=spec.qr_image_dir))

        total = sum(1 + m.block.count for m in records)
        progress = (
            tqdm(desc="Encoding", total=total) if spec.progress_bar else nullcontext()
        )
        labels = source_labels(spec.sources)
        with progress as bar, ExitStack() as readers:
            writers = []
            for i, (source, record, label) in enumerate(
                zip(spec.sources, records, labels, strict=True)
            ):
                if spec.book.thumbnail_pages and (image := spec.book.thumbnail(source)):
                    preview = thumbnail(ebook, source, image, i)
                    ebook.spine.append(ebook.add_item(preview))
                    ebook.toc.append(preview)
                page = EpubHtml(
                    title="Metadata",
                    file_name=f"metadata_chapter_{i}.xhtml",
                    content=record.html(qr),
                )
                page.add_item(style)
                writer = readers.enter_context(
                    closing(ChunkWriter(source, record, qr, directory, bar))
                )
                writers.append(writer)
                images = writer.add_items(ebook, i)
                cells = chunk_sequence(images, spec.columns, spec.rows)
                codes = EpubHtml(
                    title="QR Codes",
                    file_name=f"qr-codes-{i}.xhtml",
                    content="\n".join(
                        qr_table(
                            cells,
                            spec.columns,
                            spec.rows,
                            captions=_grid_captions(record, i + 1),
                        )
                    ),
                )
                ebook.spine.extend([ebook.add_item(page), ebook.add_item(codes)])
                ebook.toc.append((Section(label, href=page.file_name), (page, codes)))

            options = {**spec.epub_options, "raise_exceptions": True}
            if not write_epub(temporary, ebook, options):
                raise OSError(f"Could not write {target}")
            for writer in writers:
                writer.require_complete()
        _verify(temporary, ebook)
        if overwrite:
            _check_inputs(spec, target)
    return target


def estimate(spec: BookSpec) -> tuple[int, int]:
    """Count printed QR symbols and grids without reading the data."""
    size = spec.qr.resolved().block_size
    cells = spec.rows * spec.columns
    symbols = grids = 0
    for path in spec.sources:
        require_file(path)
        _, printed = counts(path.stat().st_size, size, spec.dimensions)
        symbols += printed
        grids += (printed + cells - 1) // cells
    return symbols, grids


def _grid_captions(record: Metadata, source_number: int) -> Iterator[str]:
    columns, rows = record.dimensions
    capacity = columns * rows
    total = (record.chunk.count + capacity - 1) // capacity
    source = f"Source {source_number}: {record.file_name} ({record.sha256[:12]})"
    indices = chunk_sequence(range(record.block.count + 1), columns, rows)
    for grid in range(1, total + 1):
        data = [i for i in islice(indices, capacity) if i]
        if len(data) > 1:
            blocks = f"Blocks {data[0]}–{data[-1]}"
        elif data:
            blocks = f"Block {data[0]}"
        else:
            blocks = "Metadata only"
        yield f"{source} · Grid {grid} of {total} · {blocks}"


def _check_inputs(spec: BookSpec, target: Path) -> None:
    paths = list(spec.sources)
    if spec.book.stylesheet:
        paths.append(Path(spec.book.stylesheet))
    if spec.book.cover:
        paths.append(Path(spec.book.cover))
    if spec.book.cover_matrix or spec.book.thumbnail_pages:
        paths.extend(p for s in spec.sources if (p := spec.book.thumbnail(s)))
    for path in paths:
        require_file(path)
    if target.exists():
        require_file(target)
        for path in [*paths, *(Path(p) for p in spec.book.thumbnails.values())]:
            if path.exists() and target.samefile(path):
                raise ValueError(f"Destination is also an input: {path}")


def _verify(path: Path, ebook: EpubBook) -> None:
    expected = {"mimetype", "META-INF/container.xml", "EPUB/content.opf"}
    expected.update(f"EPUB/{i.file_name}" for i in ebook.get_items())
    with ZipFile(path) as archive:
        if missing := expected.difference(archive.namelist()):
            raise ValueError(f"Missing EPUB entries: {sorted(missing)}")
        if damaged := archive.testzip():
            raise ValueError(f"Damaged EPUB entry: {damaged}")
