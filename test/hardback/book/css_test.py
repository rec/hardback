from importlib.resources import files
from pathlib import Path
from zipfile import ZipFile

import yaml

from hardback.book import css
from hardback.main import main

BUNDLED = files("hardback").joinpath("css", "default.css").read_bytes()


def build(tmp_path: Path, book: dict[str, str]) -> dict[str, bytes]:
    source = tmp_path / "data.txt"
    source.write_bytes(b"document")
    config = tmp_path / "book.yml"
    outfile = tmp_path / "book.epub"
    options = {
        "sources": [str(source)],
        "book": book,
        "outfile": str(outfile),
        "qr_image_dir": str(tmp_path / "qr"),
        "progress_bar": False,
    }
    config.write_text(yaml.safe_dump(options), encoding="utf-8")
    main([str(config)])
    with ZipFile(outfile) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_make_css_reads_bundled_file() -> None:
    item = css.make_css("default")
    assert item.content == BUNDLED
    assert item.file_name == "style/default.css"


def test_make_css_reads_override(tmp_path: Path) -> None:
    path = tmp_path / "custom.css"
    path.write_text("body { color: red; }", encoding="utf-8")
    item = css.make_css("default", path)
    assert item.content == b"body { color: red; }"
    assert item.file_name == "style/default.css"


def test_spec_stylesheet_replaces_default_css(tmp_path: Path) -> None:
    stylesheet = tmp_path / "book.css"
    stylesheet.write_text("body { color: blue; }", encoding="utf-8")
    files = build(tmp_path, {"stylesheet": str(stylesheet)})
    assert files["EPUB/style/default.css"] == b"body { color: blue; }"
    page = files["EPUB/metadata_chapter_0.xhtml"]
    assert b'href="style/default.css"' in page


def test_spec_without_stylesheet_uses_bundled_css(tmp_path: Path) -> None:
    files = build(tmp_path, {})
    assert files["EPUB/style/default.css"] == BUNDLED
