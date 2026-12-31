from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch
from zipfile import BadZipFile, ZipFile

import pytest
from ebooklib.book import EpubBook
from ebooklib.writer import write_epub

from hardback.book import chunk_writer
from hardback.book.hardback import write_book
from hardback.book.metadata import Metadata
from hardback.data.book import Book
from hardback.data.spec import BookSpec
from hardback.main import main
from hardback.qr.qr import QR
from hardback.qr.write import png_bytes
from hardback.recover import recover_epub
from hardback.util.files import file_blocks


@pytest.fixture
def spec(tmp_path: Path) -> BookSpec:
    source = tmp_path / "source.bin"
    source.write_bytes(b"first")
    return BookSpec(sources=[source], outfile=tmp_path / "archive.epub")


def test_input_epub_is_never_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    source = Path("notes.epub")
    source.write_bytes(b"original")
    with pytest.raises(ValueError, match="input"):
        write_book(BookSpec(sources=[source]), overwrite=True)
    assert source.read_bytes() == b"original"


def test_replacement_does_not_follow_input_aliases(spec: BookSpec) -> None:
    spec.destination.hardlink_to(spec.sources[0])
    with pytest.raises(ValueError, match="input"):
        write_book(spec, overwrite=True)
    assert spec.sources[0].read_bytes() == b"first"


@pytest.mark.parametrize("role", ["cover", "stylesheet", "thumbnail", "second source"])
def test_other_inputs_survive_even_with_overwrite(spec: BookSpec, role: str) -> None:
    target = spec.destination
    target.write_bytes(b"keep")
    sources = list(spec.sources)
    if role == "cover":
        book = Book(cover=str(target))
    elif role == "stylesheet":
        book = Book(stylesheet=str(target))
    elif role == "thumbnail":
        book = Book(thumbnails={str(sources[0]): str(target)})
    else:
        sources.append(target)
        book = Book()
    with pytest.raises(ValueError, match="input"):
        write_book(BookSpec(sources=sources, outfile=target, book=book), overwrite=True)
    assert target.read_bytes() == b"keep"


def test_cli_refuses_to_replace_its_spec(spec: BookSpec) -> None:
    config = spec.destination.with_suffix(".json")
    original = spec.model_dump_json()
    config.write_text(original)
    with pytest.raises(SystemExit, match="specification"):
        main([str(config), "--output", str(config), "--overwrite"])
    assert config.read_text() == original


def test_cli_fails_for_missing_parent(spec: BookSpec) -> None:
    with pytest.raises(SystemExit) as error:
        main([str(spec.sources[0]), "--output", str(spec.destination / "out.epub")])
    assert error.value.code


def test_non_regular_sources_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="regular file"):
        write_book(BookSpec(sources=[tmp_path]))


def test_existing_book_needs_consent(spec: BookSpec) -> None:
    target = spec.destination
    target.write_bytes(b"good")
    with pytest.raises(FileExistsError):
        write_book(spec)
    assert target.read_bytes() == b"good"
    assert write_book(spec, overwrite=True) == target
    assert recover_epub(target, target.parent / "restored")[0].read_bytes() == b"first"


@pytest.mark.parametrize("failure", ["disk full", "suppressed", "corrupt", "missing"])
def test_failed_writes_preserve_previous_book(spec: BookSpec, failure: str) -> None:
    target = spec.destination
    target.write_bytes(b"good")

    def fail(path: Path, ebook: EpubBook, options: dict[str, object]) -> bool:
        assert options["raise_exceptions"] is True
        path.write_bytes(b"partial")
        if failure == "disk full":
            raise OSError("disk full")
        if failure == "missing":
            with ZipFile(path, "w") as archive:
                archive.writestr("mimetype", "application/epub+zip")
        return failure != "suppressed"

    old = set(target.parent.iterdir())
    with patch("hardback.book.hardback.write_epub", side_effect=fail):
        with pytest.raises((OSError, BadZipFile, ValueError)):
            write_book(spec, overwrite=True)
    assert target.read_bytes() == b"good"
    assert set(target.parent.iterdir()) == old


@pytest.mark.parametrize("replacement", [b"other", b"x", b"first+"])
def test_source_changed_after_hashing(spec: BookSpec, replacement: bytes) -> None:
    original = Metadata.from_source

    def change(path: Path, qr: QR, dimensions: list[int]) -> Metadata:
        record = original(path, qr, dimensions)
        path.write_bytes(replacement)
        return record

    with patch.object(Metadata, "from_source", side_effect=change):
        with pytest.raises(ValueError, match="during backup"):
            write_book(spec)
    assert not spec.destination.exists()


def test_empty_source_growth_is_rejected(spec: BookSpec) -> None:
    source = spec.sources[0]
    source.write_bytes(b"")

    def grow(path: Path, ebook: EpubBook, options: dict[str, object]) -> bool:
        source.write_bytes(b"new")
        return write_epub(path, ebook, options)

    with patch("hardback.book.hardback.write_epub", side_effect=grow):
        with pytest.raises(ValueError, match="grew during backup"):
            write_book(spec)
    assert not spec.destination.exists()


def test_qr_images_render_only_during_epub_write(spec: BookSpec) -> None:
    with patch.object(chunk_writer, "png_bytes", wraps=png_bytes) as render:

        def write(path: Path, ebook: EpubBook, options: dict[str, object]) -> bool:
            render.assert_not_called()
            return write_epub(path, ebook, options)

        with patch("hardback.book.hardback.write_epub", side_effect=write):
            write_book(spec)
        assert render.call_count == 2


def test_writer_must_request_qr_images(spec: BookSpec) -> None:
    with patch("hardback.book.hardback.write_epub", return_value=True):
        with pytest.raises(ValueError, match="skipped QR images"):
            write_book(spec)
    assert not spec.destination.exists()


def test_source_reader_closes_on_render_failure(spec: BookSpec) -> None:
    spec.sources[0].write_bytes(b"a" * 2048)
    closed = False

    def read_blocks(source: Path, block_size: int) -> Generator[bytes, None, None]:
        nonlocal closed
        try:
            yield from file_blocks(source, block_size)
        finally:
            closed = True

    def fail(qr: QR, index: int, document: bytes, block: bytes) -> bytes:
        if index == 1:
            raise ValueError("broken")
        return png_bytes(qr, index, document, block)

    with (
        patch.object(chunk_writer, "file_blocks", side_effect=read_blocks),
        patch.object(chunk_writer, "png_bytes", side_effect=fail),
    ):
        with pytest.raises(ValueError, match="broken"):
            write_book(spec)
    assert closed
    assert not spec.destination.exists()


def test_concurrent_publication_cannot_clobber_a_winner(spec: BookSpec) -> None:

    def competing_writer(
        path: Path, ebook: EpubBook, options: dict[str, object]
    ) -> bool:
        result = write_epub(path, ebook, options)
        spec.destination.write_bytes(b"winner")
        return result

    with patch("hardback.book.hardback.write_epub", side_effect=competing_writer):
        with pytest.raises(FileExistsError):
            write_book(spec)
    assert spec.destination.read_bytes() == b"winner"


def test_interleaved_writers_isolate_images(spec: BookSpec, tmp_path: Path) -> None:
    sentinel = tmp_path / "0-0.png"
    sentinel.write_bytes(b"keep")
    other = tmp_path / "second.bin"
    other.write_bytes(b"second")
    first = BookSpec(
        sources=spec.sources,
        outfile=spec.destination,
        qr_image_dir=tmp_path,
        remove_image_files=False,
    )
    second = BookSpec(
        sources=[other],
        outfile=tmp_path / "second.epub",
        qr_image_dir=tmp_path,
        remove_image_files=False,
    )

    def interleave(qr: QR, index: int, document: bytes, block: bytes) -> bytes:
        if index == 1 and not second.destination.exists():
            with patch("hardback.book.chunk_writer.png_bytes", png_bytes):
                write_book(second)
        return png_bytes(qr, index, document, block)

    with patch("hardback.book.chunk_writer.png_bytes", side_effect=interleave):
        write_book(first)
    assert sentinel.read_bytes() == b"keep"
    assert len(list(tmp_path.glob("hardback-*/0-0.png"))) == 2
    for job in (first, second):
        result = recover_epub(job.destination, tmp_path / "recovered")
        assert result[0].read_bytes() == job.sources[0].read_bytes()


def test_progress_labels_and_counts_rendered_images(
    spec: BookSpec, capsys: pytest.CaptureFixture[str]
) -> None:
    write_book(spec)
    output = capsys.readouterr().err
    assert "Encoding 0-1.png" in output
    assert "2/2" in output
    assert output.endswith("\n")


def test_progress_finishes_on_encoding_error(spec: BookSpec) -> None:
    with (
        patch("hardback.book.hardback.tqdm") as bar,
        patch("hardback.book.chunk_writer.png_bytes", side_effect=ValueError("broken")),
    ):
        with pytest.raises(ValueError, match="broken"):
            write_book(spec)
    bar.return_value.__exit__.assert_called_once()
    assert not spec.destination.exists()


def test_metadata_must_fit_before_any_images_are_written(spec: BookSpec) -> None:
    tiny = BookSpec(sources=spec.sources, outfile=spec.destination, qr=QR(block_size=8))
    with pytest.raises(ValueError, match="metadata needs"):
        write_book(tiny)
    assert not tiny.destination.exists()
