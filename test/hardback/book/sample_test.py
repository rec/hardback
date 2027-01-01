from hashlib import shake_256
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
import yaml
from PIL import Image

from hardback.main import main
from hardback.recover import check_epub, check_payloads, recover_epub, scan_payloads


def test_downloadable_sample_fills_one_grid_and_scans(tmp_path: Path) -> None:
    sample = Path(__file__).parents[3] / "images" / "sample.epub"
    expected = shake_256(b"Hardback print sample").digest(34 * 1024)
    (restored,) = recover_epub(sample, tmp_path)
    assert restored.read_bytes() == expected

    scan = tmp_path / "page.png"
    with ZipFile(sample) as book, Image.new("L", (2700, 3780), "white") as page:
        assert b"hardback-recover --check" in book.read("EPUB/metadata_chapter_0.xhtml")
        chapter = ElementTree.fromstring(book.read("EPUB/qr-codes-0.xhtml"))
        (grid,) = chapter.findall(".//{*}table")
        assert "Grid 1 of 1" in grid.findtext("{*}caption")
        rows = grid.findall(".//{*}tr")
        assert len(rows) == 7
        for y, row in enumerate(rows):
            images = row.findall(".//{*}img")
            assert len(images) == 5
            for x, image in enumerate(images):
                with Image.open(
                    BytesIO(book.read("EPUB/" + image.attrib["src"]))
                ) as qr:
                    size = qr.width * 3
                    symbol = qr.resize((size, size), Image.Resampling.NEAREST)
                    page.paste(symbol, (x * 540, y * 540))
        page.save(scan)
    assert check_payloads(scan_payloads([scan])) == check_epub(sample)


def test_sample_uses_only_layout_and_qr_settings(tmp_path: Path) -> None:
    config = tmp_path / "private.yml"
    target = tmp_path / "proof.epub"
    original = tmp_path / "private.epub"
    config.write_text(
        yaml.safe_dump(
            {
                "sources": ["private.bin"],
                "outfile": str(original),
                "book": {
                    "title": "private",
                    "cover": "private.jpg",
                    "thumbnail_pages": True,
                },
                "qr": {"block_size": 512, "index_bytes": 2, "document_bytes": 4},
                "dimensions": [2, 3],
                "remove_image_files": False,
                "qr_image_dir": str(tmp_path / "private"),
            }
        )
    )
    main(["--sample", str(config), "--output", str(target)])
    assert set(tmp_path.iterdir()) == {config, target}
    with ZipFile(target) as book:
        assert b"private" not in book.read("EPUB/content.opf")
        assert b"--index-bytes 2 --document-bytes 4" in book.read(
            "EPUB/metadata_chapter_0.xhtml"
        )
    (result,) = check_epub(target, index_bytes=2, document_bytes=4)
    assert result.file_name == "sample.bin"
    assert result.dimensions == [2, 3]
    assert result.file_bytes == 5 * 512


def test_single_cell_sample_cannot_test_data(tmp_path: Path) -> None:
    config = tmp_path / "single.yml"
    config.write_text("dimensions: [1, 1]")
    target = tmp_path / "proof.epub"
    with pytest.raises(SystemExit, match="both metadata and data"):
        main(["--sample", str(config), "--output", str(target)])
    assert not target.exists()


@pytest.mark.parametrize("option", ["--source", "--estimate", "--overwrite"])
def test_sample_rejects_conflicting_options(tmp_path: Path, option: str) -> None:
    target = tmp_path / "proof.epub"
    target.write_bytes(b"keep")
    args = [option, str(target)] if option == "--source" else [option]
    with pytest.raises(SystemExit, match="--sample"):
        main(["--sample", "--output", str(target), *args])
    assert target.read_bytes() == b"keep"
