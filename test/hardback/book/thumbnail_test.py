import json
import re
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

import yaml
from PIL import Image

from hardback.data.cover import Cover
from hardback.main import main


def build(tmp_path, sources, book, suffix=".yml"):
    config = tmp_path / ("book" + suffix)
    outfile = tmp_path / "book.epub"
    options = {
        "sources": [str(path) for path in sources],
        "book": book,
        "outfile": str(outfile),
        "qr_image_dir": str(tmp_path / "qr"),
        "progress_bar": False,
    }
    dump = json.dumps if suffix == ".json" else yaml.safe_dump
    config.write_text(dump(options), encoding="utf-8")
    main([str(config), "--overwrite"])
    with ZipFile(outfile) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def spine(files):
    package = ElementTree.fromstring(files["EPUB/content.opf"])
    names = {i.get("id"): i.get("href") for i in package.findall(".//{*}item")}
    return [names[i.get("idref")] for i in package.findall(".//{*}itemref")]


def test_thumbnail_pages_and_cover(tmp_path):
    source = tmp_path / "A & B.txt"
    source.write_bytes(b"document")
    other = tmp_path / "without.txt"
    other.write_bytes(b"no preview")
    preview = tmp_path / "preview.png"
    Image.new("RGBA", (60, 30), (255, 0, 0, 128)).save(preview)
    photo = tmp_path / "photo.png"
    Image.new("RGB", (30, 60), "blue").save(photo)
    sources = [source, other, photo]
    original = build(tmp_path, sources, {})
    assert original["EPUB/cover_photo.png"] == photo.read_bytes()
    assert not any("thumbnail" in name for name in original)

    book = {
        "thumbnails": {str(source): str(preview)},
        "thumbnail_pages": True,
        "cover_matrix": True,
    }
    files = build(tmp_path, sources, book)
    assert spine(files) == [
        "cover.xhtml",
        "nav.xhtml",
        "thumbnail-0.xhtml",
        "metadata_chapter_0.xhtml",
        "qr-codes-0.xhtml",
        "metadata_chapter_1.xhtml",
        "qr-codes-1.xhtml",
        "thumbnail-2.xhtml",
        "metadata_chapter_2.xhtml",
        "qr-codes-2.xhtml",
    ]
    page = ElementTree.fromstring(files["EPUB/thumbnail-0.xhtml"])
    img = page.find(".//{*}img")
    assert img is not None
    assert img.attrib["alt"] == source.name
    assert page.findtext(".//{*}p") == source.name
    with Image.open(BytesIO(files["EPUB/" + img.attrib["src"]])) as thumb:
        assert thumb.size == (60, 30)
        assert thumb.getpixel((0, 0)) == (255, 0, 0, 128)
    with Image.open(BytesIO(files["EPUB/cover_matrix.png"])) as cover:
        assert cover.getpixel((800, 665)) == (255, 127, 127)
        assert cover.getpixel((800, 1895)) == (0, 0, 255)

    def codes(archive):
        return {
            name: data
            for name, data in archive.items()
            if re.match(r"EPUB/(\d+-|qr-codes-|metadata_chapter_)", name)
        }

    assert codes(files) == codes(original)


def test_independent_options_and_explicit_cover(tmp_path):
    photo = tmp_path / "photo.png"
    Image.new("RGB", (10, 10), "red").save(photo)
    preview = tmp_path / "custom.png"
    Image.new("RGB", (10, 10), "blue").save(preview)
    book = {"thumbnails": {str(photo): str(preview)}, "cover_matrix": True}
    files = build(tmp_path, [photo], book, ".json")
    assert not any("thumbnail" in name for name in files)
    with Image.open(BytesIO(files["EPUB/cover_matrix.png"])) as cover:
        assert cover.getpixel((800, 1280)) == (0, 0, 255)

    book.update(cover=str(photo), thumbnail_pages=True)
    files = build(tmp_path, [photo], book)
    assert "EPUB/cover_matrix.png" not in files
    assert files["EPUB/cover_photo.png"] == photo.read_bytes()
    assert "thumbnail-0.xhtml" in spine(files)


def test_matrix_without_images(tmp_path):
    source = tmp_path / "text.txt"
    source.write_bytes(b"no thumbnail")
    files = build(tmp_path, [source], {"cover_matrix": True, "thumbnail_pages": True})
    assert spine(files) == ["nav.xhtml", "metadata_chapter_0.xhtml", "qr-codes-0.xhtml"]


def test_matrix_preserves_aspect_ratio_and_palette_transparency(tmp_path):
    path = tmp_path / "transparent.png"
    palette = Image.new("P", (64, 32))
    palette.putpalette([0, 255, 0, 0, 0, 0])
    palette.paste(1, (16, 0, 48, 32))
    palette.save(path, transparency=0)

    cover = Cover(size=[128, 128], margin=[0, 0]).render_matrix([path])
    assert cover.getpixel((64, 64)) == (0, 0, 0)
    assert cover.getpixel((8, 64)) == (255, 255, 255)
    assert cover.getpixel((64, 24)) == (255, 255, 255)
    assert cover.getpixel((64, 40)) == (0, 0, 0)
