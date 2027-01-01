import os
from hashlib import sha256, shake_256
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
import yaml
from PIL import Image
from pytest_regressions.data_regression import DataRegressionFixture

from hardback.book.hardback import estimate, write_book
from hardback.book.sections import source_labels
from hardback.data.book import Book
from hardback.data.spec import BookSpec
from hardback.main import main
from hardback.qr.qr import QR
from hardback.recover import (
    RecoveryError,
    check_payloads,
    epub_payloads,
    recover_epub,
    recover_payloads,
    scan_payloads,
)


def test_missing_scan_points_to_the_printed_grid(tmp_path: Path) -> None:
    source = tmp_path / "noise.bin"
    source.write_bytes(shake_256(b"noise").digest(13 * 1024))
    spec = BookSpec(
        sources=[source], outfile=tmp_path / "noise.epub", dimensions=[2, 2]
    )
    scans = []
    with ZipFile(write_book(spec)) as book:
        chapter = ElementTree.fromstring(book.read("EPUB/qr-codes-0.xhtml"))
        for i, grid in enumerate(chapter.findall(".//{*}table")):
            if i == 2:
                caption = grid.findtext("{*}caption")
                assert "Grid 3 of 4" in caption
                assert "Blocks 7–10" in caption
            page = Image.new("L", (1500, 1500), "white")
            for y, row in enumerate(grid.findall(".//{*}tr")):
                for x, img in enumerate(row.findall(".//{*}img")):
                    with Image.open(
                        BytesIO(book.read("EPUB/" + img.attrib["src"]))
                    ) as qr:
                        symbol = qr.resize((676, 676), Image.Resampling.NEAREST)
                        page.paste(symbol, (x * 750 + 37, y * 750 + 37))
            scan = tmp_path / f"page-{i}.png"
            page.save(scan)
            scans.append(scan)
    assert len(scans) == 4
    missing = scans.pop(2)
    with pytest.raises(RecoveryError, match=r"7-10.*[Gg]rid 3 of 4"):
        check_payloads(scan_payloads(scans))
    scans.append(missing)
    files = recover_payloads(scan_payloads(scans), tmp_path / "restored")
    assert files[0].read_bytes() == source.read_bytes()


def test_binary_recovery_and_metadata(
    tmp_path: Path, data_regression: DataRegressionFixture
) -> None:
    src = tmp_path / "binary.dat"
    data = bytes(range(256)) * 8 + b"\x00\xff"
    src.write_bytes(data)
    os.utime(src, (1609459200, 1609459200))
    spec = BookSpec(sources=[src], dimensions=[1, 2], outfile=tmp_path / "binary.epub")
    assert estimate(spec) == (5, 3)
    path = write_book(spec)
    payloads = list(epub_payloads(path))
    assert len(payloads) == 4
    prefix = sha256(data).digest()[:8]
    assert payloads[0][:16] == bytes(8) + prefix
    data_regression.check(yaml.safe_load(payloads[0][16:]))
    assert payloads[1] == (1).to_bytes(8, "big") + prefix + data[:1024]
    with ZipFile(path) as book:
        chapter = book.read("EPUB/qr-codes-0.xhtml")
        assert chapter.count(b"0-0.png") == 2
        assert chapter.count(b"<table") == 3
        assert b"page-break-before:always" in chapter
        assert b"SHA-256" in book.read("EPUB/metadata_chapter_0.xhtml")
    directory = tmp_path / "recovered"
    result = recover_payloads([payloads[3], payloads[0], *payloads[0:3]], directory)
    assert result == [directory / src.name]
    assert result[0].read_bytes() == data


def test_empty_source_labels_its_metadata_grid_and_numbering_restarts(
    tmp_path: Path,
) -> None:
    empty = tmp_path / "empty&file"
    empty.touch()
    source = tmp_path / "notes.txt"
    source.write_bytes(b"abc")
    spec = BookSpec(
        sources=[empty, source], outfile=tmp_path / "archive.epub", dimensions=[1, 1]
    )
    with ZipFile(write_book(spec)) as book:
        first, second = (
            ElementTree.fromstring(book.read(f"EPUB/qr-codes-{i}.xhtml"))
            for i in range(2)
        )
    assert [c.text for c in first.findall(".//{*}table/{*}caption")] == [
        "Source 1: empty&file (e3b0c44298fc) · Grid 1 of 1 · Metadata only"
    ]
    assert [c.text for c in second.findall(".//{*}table/{*}caption")] == [
        "Source 2: notes.txt (ba7816bf8f01) · Grid 1 of 3 · Metadata only",
        "Source 2: notes.txt (ba7816bf8f01) · Grid 2 of 3 · Metadata only",
        "Source 2: notes.txt (ba7816bf8f01) · Grid 3 of 3 · Block 1",
    ]


def test_cli_book_order_navigation_and_recovery(tmp_path: Path) -> None:
    sources = [tmp_path / p for p in ("a/notes.txt", "b/notes.txt", "a&b.txt")]
    for path in sources:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(path.parent.name.encode())
    output = tmp_path / "archive.epub"
    config = tmp_path / "book.yml"
    config.write_text(
        yaml.safe_dump(
            {
                "sources": [str(sources[0])],
                "outfile": str(output),
                "book": {"title": "Notes", "authors": ["First", "Second"]},
                "progress_bar": False,
            }
        )
    )
    main([str(sources[1]), str(config), str(sources[2])])
    with ZipFile(output) as book:
        nav = ElementTree.fromstring(book.read("EPUB/nav.xhtml"))
        assert nav.find(".//{*}link").get("href") == "style/nav.css"
        labels = ["a/notes.txt", "b/notes.txt", "a&b.txt"]
        entries = nav.findall(".//{*}nav/{*}ol/{*}li")
        assert [e.findtext("{*}a") for e in entries] == labels
        for entry in entries:
            assert [a.text for a in entry.findall("{*}ol/{*}li/{*}a")] == [
                "Metadata",
                "QR Codes",
            ]
        ncx = ElementTree.fromstring(book.read("EPUB/toc.ncx"))
        points = ncx.findall("{*}navMap/{*}navPoint")
        assert [p.findtext("{*}navLabel/{*}text") for p in points] == labels
        assert all(p.find("{*}content").get("src") for p in points)
        assert all(len(p.findall("{*}navPoint")) == 2 for p in points)
        opf = ElementTree.fromstring(book.read("EPUB/content.opf"))
        ids = [e.get("id") for e in opf.iter() if "id" in e.attrib]
        assert len(set(ids)) == len(ids)
        assert len(opf.findall(".//{*}creator")) == 2
        spine = [e.get("idref") for e in opf.findall(".//{*}itemref")]
        assert spine[:2] == ["cover", "nav"]
        assert len(set(spine)) == len(spine) == 8
        assert b"a&amp;b.txt" in book.read("EPUB/metadata_chapter_2.xhtml")
    paths = recover_epub(output, tmp_path / "restored")
    assert [p.name for p in paths] == ["notes.txt", "notes (2).txt", "a&b.txt"]
    assert [p.read_bytes() for p in paths] == [p.read_bytes() for p in sources]


def test_empty_source_and_literal_json(tmp_path: Path) -> None:
    path = tmp_path / "literal.json"
    path.write_bytes(b"{}")
    empty = tmp_path / "empty"
    empty.touch()
    output = tmp_path / "out.epub"
    with pytest.raises(SystemExit, match="--source"):
        main([str(path), str(empty)])
    main([str(empty), "--source", str(path), "--output", str(output)])
    assert [p.read_bytes() for p in recover_epub(output, tmp_path / "out")] == [
        b"",
        b"{}",
    ]


def test_estimate_has_no_side_effects(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "data.bin"
    source.write_bytes(b"doc")
    target = tmp_path / "x.epub"
    main([str(source), "--output", str(target), "--estimate"])
    assert "2 QR symbols" in capsys.readouterr().out
    assert not target.exists()


def test_explicit_and_raw_cover(tmp_path: Path) -> None:
    source = tmp_path / "photo #1%.JPG"
    Image.new("RGB", (4, 4), "red").save(source)
    for title in ("", source.name):
        spec = BookSpec(
            sources=[source], outfile=tmp_path / "photo.epub", book=Book(title=title)
        )
        with ZipFile(write_book(spec, overwrite=True)) as book:
            cover = ElementTree.fromstring(book.read("EPUB/cover.xhtml"))
            name = cover.find(".//{*}img").get("src")
            assert not set(" #%") & set(name)
            image = book.read(f"EPUB/{name}")
            if title:
                with Image.open(BytesIO(image)) as rendered:
                    assert rendered.size == (1600, 2560)
                    assert (
                        rendered.crop((75, 50, 1525, 600)).convert("L").getextrema()[0]
                        < 200
                    )
            else:
                assert image == source.read_bytes()


def test_source_labels_distinguish_nested_directories() -> None:
    paths = [Path(p) for p in ("a/sub/n", "b/sub/n", "other")]
    assert source_labels(paths) == ["a/sub/n", "b/sub/n", "other"]


def test_custom_layout_and_retained_images(tmp_path: Path) -> None:
    src = tmp_path / "data"
    src.write_bytes(b"a" * (16 * 256))
    spec = BookSpec(
        sources=[src],
        outfile=tmp_path / "custom.epub",
        qr=QR(block_size=256, document_bytes=4, index_bytes=2),
        remove_image_files=False,
        qr_image_dir=tmp_path / "images%",
    )
    out = write_book(spec)
    images = list(spec.qr_image_dir.glob("*/*.png"))
    assert len(images) == 17
    assert {p.name for p in images} >= {"0-00.png", "0-10.png"}
    recovered = recover_epub(out, tmp_path / "old", document_bytes=4, index_bytes=2)
    assert recovered[0].read_bytes() == src.read_bytes()


def test_spec_is_reusable_and_cli_agrees(tmp_path: Path) -> None:
    path = tmp_path / "input.txt"
    path.write_bytes(b"hello")
    spec = BookSpec(sources=[path], outfile=tmp_path / "first.epub", progress_bar=False)
    before = spec.model_dump_json(by_alias=True)
    first = write_book(spec)
    assert spec.model_dump_json(by_alias=True) == before
    config = tmp_path / "config.json"
    config.write_text(before)
    other = tmp_path / "other.epub"
    with patch("hardback.book.hardback.tqdm") as bar:
        main([str(config), "--output", str(other)])
        bar.assert_not_called()
    assert list(epub_payloads(first)) == list(epub_payloads(other))


def test_metadata_escape_independent_of_filesystem() -> None:
    from hardback.book.metadata import Metadata

    record = Metadata.model_validate(
        {
            "file_name": "a&b<tag>.txt",
            "timestamp": "",
            "file_bytes": 0,
            "sha256": "0" * 64,
            "dimensions": [1, 1],
            "block": {"count": 0, "size": 1024},
            "chunk": {"count": 1, "size": 1040},
        }
    )
    content = record.html(QR())
    assert "a&amp;b&lt;tag&gt;.txt" in content
    ElementTree.fromstring(f"<body>{content}</body>")
