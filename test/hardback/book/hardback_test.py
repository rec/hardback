import hashlib
import io
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

import yaml
from ebooklib import epub
from PIL import Image
from pyfakefs.fake_filesystem_unittest import TestCase as FakeTestCase

from hardback import main as hb_main
from hardback.book import chunk_writer, css, cursor, hardback, sections
from hardback.data.book import Book
from hardback.data.dataclass import Chapter, Hardback
from hardback.qr import fill as qr_fill
from hardback.qr import write as qr_write
from hardback.qr.qr import QR
from hardback.util import elapsed_bar, hasher

DIR = Path(__file__).parent
DATA_DIR = DIR.parent / "data"


class HardbackrTest(FakeTestCase):
    def setUp(self):
        self.setUpPyfakefs()
        self.fs.add_real_directory(css.CSS_DIR)
        self.fs.add_real_directory(DIR)
        self.fs.add_real_directory(DATA_DIR)

    def test_simple(self):
        desc = Hardback(
            outfile="test.epub",
            book=Book(
                identifier="Identifier",
                title="Title",
                authors=("Tom Ritchford",),
            ),
            sources=[DIR / "data1.txt", DIR / "data2.txt"],
        )

        hb = hardback.Hardback(desc)

        hb.book.toc[:] = [epub.EpubHtml(**c.__dict__) for c in CHAPTERS]
        hb.add_items(*hb.book.toc)
        hb.write()

        with zipfile.ZipFile("test.epub") as zf:
            names = set(zf.namelist())
            self.assertIn("EPUB/cover_book.png", names)
            self.assertIn("EPUB/cover.xhtml", names)
            opf = zf.read("EPUB/content.opf").decode()
            self.assertIn('idref="cover"', opf)
            nav = zf.read("EPUB/nav.xhtml").decode()
            self.assertIn('href="style/nav.css"', nav)

    def test_book_fill_cover_type_and_case_insensitive_suffix(self):
        book_text_only = Book()
        book_text_only.fill([DIR / "data1.txt"])
        self.assertEqual(book_text_only.cover, "")
        self.assertIsInstance(book_text_only.cover, str)
        self.assertEqual(book_text_only.title, "data1.txt")

        book_upper = Book()
        book_upper.fill([DIR / "data1.txt", Path("/tmp/PHOTO.JPG")])
        self.assertEqual(book_upper.cover, "/tmp/PHOTO.JPG")
        self.assertEqual(book_upper.title, "data1.txt, ...")

    def test_cover_renders_title_into_epub(self):
        image_path = DATA_DIR / "laser.png"
        desc = Hardback(
            outfile="with_cover.epub",
            book=Book(title="Rendered Title", cover=str(image_path)),
            sources=[image_path],
            progress_bar=False,
        )
        hb = hardback.Hardback(desc)
        hb.write()

        with zipfile.ZipFile("with_cover.epub") as zf:
            cover_bytes = zf.read("EPUB/cover_laser.png")
            # Must be the rendered cover PNG, not raw unmodified laser.png bytes.
            self.assertNotEqual(cover_bytes, image_path.read_bytes())
            rendered = Image.open(io.BytesIO(cover_bytes))
            self.assertEqual(rendered.size, (1600, 2560))
            # Rendered title ink appears in the upper region above the image.
            top_band = rendered.crop((75, 50, 1525, 600)).convert("L")
            self.assertLess(top_band.getextrema()[0], 200)

    def test_write_passes_options_dict_and_counts_metadata_blocks(self):
        desc = Hardback(
            outfile="options.epub",
            sources=[DIR / "data1.txt"],
            options={"epub3_pages": False},
            progress_bar=False,
        )
        hb = hardback.Hardback(desc)
        self.assertEqual(hb.bar.max, 1 + hb.metadatas[0]["block"]["count"])
        with mock.patch(
            "hardback.book.hardback.epub.write_epub", wraps=epub.write_epub
        ) as mocked:
            hb.write()
        mocked.assert_called_once_with("options.epub", hb.book, {"epub3_pages": False})
        self.assertTrue(Path("options.epub").exists())

    def test_cover_sanitizes_uri_unsafe_filename_chars(self):
        tricky = Path("/tmp/photo #1?100%.png")
        self.fs.create_file(tricky, contents=(DATA_DIR / "laser.png").read_bytes())
        desc = Hardback(
            outfile="uri_safe.epub",
            book=Book(title="URI Safe", cover=str(tricky)),
            sources=[tricky],
            progress_bar=False,
        )
        hb = hardback.Hardback(desc)
        hb.write()
        with zipfile.ZipFile("uri_safe.epub") as zf:
            names = set(zf.namelist())
            self.assertIn("EPUB/cover_photo_1_100_.png", names)
            self.assertIn(
                'src="cover_photo_1_100_.png"', zf.read("EPUB/cover.xhtml").decode()
            )

    def test_source_label_disambiguates_duplicate_basenames(self):
        sources = [
            "/tmp/a/notes.txt",
            "/tmp/b/notes.txt",
            "/tmp/c/unique.txt",
            "/tmp/x/sub/dup.txt",
            "/tmp/y/sub/dup.txt",
        ]
        self.assertEqual(sections.source_label(sources, 0), "a/notes.txt")
        self.assertEqual(sections.source_label(sources, 1), "b/notes.txt")
        self.assertEqual(sections.source_label(sources, 2), "unique.txt")
        self.assertEqual(sections.source_label(sources, 3), "x/sub/dup.txt")
        self.assertEqual(sections.source_label(sources, 4), "y/sub/dup.txt")
        self.assertEqual(
            sections.source_label(["a/dup.txt", "b/dup.txt"], 0), "a/dup.txt"
        )
        self.assertEqual(
            sections.source_label(["/a/notes.txt", "/x/a/notes.txt"], 0), "/a/notes.txt"
        )

    def test_iter_toc_items_handles_lists_headers_and_deduplicates(self):
        c1 = epub.EpubHtml(title="C1", file_name="c1.xhtml", content="<p>1</p>")
        c2 = epub.EpubHtml(title="C2", file_name="c2.xhtml", content="<p>2</p>")
        items = list(hardback._iter_toc_items([[c1, [c2, c1]], c2]))
        self.assertEqual(items, [c1, c2])


class MainAndCoreRegressionTest(unittest.TestCase):
    def test_main_hierarchical_toc_and_xml_escaping(self):
        from hardback.book import metadata as metadata_mod

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d1 = root / "dir1"
            d2 = root / "dir2"
            d1.mkdir()
            d2.mkdir()
            f1 = d1 / "notes.txt"
            f2 = d2 / "notes.txt"
            f3 = root / "a&b<tag>.txt"
            f1.write_text("hello from dir1", encoding="utf-8")
            f2.write_text("hello from dir2", encoding="utf-8")
            f3.write_text("special xml chars", encoding="utf-8")

            out_epub = root / "archive.epub"
            spec = root / "spec.yml"
            spec.write_text(
                yaml.safe_dump(
                    {
                        "sources": [str(f1)],
                        "outfile": str(out_epub),
                        "qr_image_dir": str(root / "qr_out"),
                        "progress_bar": False,
                        "book": {"title": "Multi Doc Archive"},
                    }
                ),
                encoding="utf-8",
            )

            # Positional sources before and after spec must both be preserved.
            hb_main.main([str(f2), str(spec), str(f3)])

            # Direct unit check on metadata.format escaping.
            formatted = metadata_mod.format(
                **metadata_mod.metadata(
                    Hardback(sources=[str(f3)], qr=QR(block_size=1024)), str(f3)
                )
            )
            self.assertIn("file_name: a&amp;b&lt;tag&gt;.txt", formatted)
            ET.fromstring(formatted)

            with zipfile.ZipFile(out_epub) as zf:
                nav_xml = zf.read("EPUB/nav.xhtml").decode("utf-8")
                self.assertIn('href="style/nav.css"', nav_xml)
                nav_root = ET.fromstring(nav_xml)
                ns = {"x": "http://www.w3.org/1999/xhtml"}
                top_items = nav_root.findall(".//x:nav/x:ol/x:li", ns)
                self.assertEqual(len(top_items), 3)
                labels = [li.find("x:a", ns).text for li in top_items]
                self.assertEqual(
                    labels, ["dir1/notes.txt", "dir2/notes.txt", "a&b<tag>.txt"]
                )
                for li in top_items:
                    sub_labels = [a.text for a in li.findall("x:ol/x:li/x:a", ns)]
                    self.assertEqual(sub_labels, ["Metadata", "QR Codes"])

                # Validate EPUB2 NCX table of contents hierarchy and non-empty targets.
                ncx_root = ET.fromstring(zf.read("EPUB/toc.ncx").decode("utf-8"))
                ncx_ns = {"n": "http://www.daisy.org/z3986/2005/ncx/"}
                nav_points = ncx_root.findall("./n:navMap/n:navPoint", ncx_ns)
                self.assertEqual(len(nav_points), 3)
                self.assertEqual(
                    [np.find("n:navLabel/n:text", ncx_ns).text for np in nav_points],
                    ["dir1/notes.txt", "dir2/notes.txt", "a&b<tag>.txt"],
                )
                for np in nav_points:
                    self.assertTrue(np.find("n:content", ncx_ns).attrib.get("src"))
                    children = np.findall("./n:navPoint", ncx_ns)
                    self.assertEqual(
                        [c.find("n:navLabel/n:text", ncx_ns).text for c in children],
                        ["Metadata", "QR Codes"],
                    )

                # Escaped filename in metadata XHTML must parse as valid XML.
                meta_xml = zf.read("EPUB/metadata_chapter_2.xhtml").decode("utf-8")
                self.assertIn("a&amp;b&lt;tag&gt;.txt", meta_xml)
                ET.fromstring(meta_xml)

                # Spine must include cover, nav, and all 6 content chapters in order.
                opf_root = ET.fromstring(zf.read("EPUB/content.opf").decode("utf-8"))
                opf_ns = {"o": "http://www.idpf.org/2007/opf"}
                spine_ids = [
                    ref.attrib["idref"]
                    for ref in opf_root.findall(".//o:spine/o:itemref", opf_ns)
                ]
                self.assertEqual(spine_ids[:2], ["cover", "nav"])
                self.assertEqual(len(spine_ids), 8)
                self.assertEqual(len(set(spine_ids)), 8)

    def test_main_loads_json_spec_and_handles_empty_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty = root / "empty.txt"
            empty.write_bytes(b"")
            out_epub = root / "empty.epub"
            spec = root / "spec.json"
            spec.write_text(
                json.dumps(
                    {
                        "sources": [str(empty)],
                        "outfile": str(out_epub),
                        "qr_image_dir": str(root / "qr_empty"),
                        "progress_bar": False,
                        "book": {"title": "Empty Backup"},
                    }
                ),
                encoding="utf-8",
            )

            hb_main.main([str(spec)])
            self.assertTrue(out_epub.exists())
            with zipfile.ZipFile(out_epub) as zf:
                names = set(zf.namelist())
                self.assertIn("EPUB/0-0.png", names)
                self.assertIn("EPUB/cover_book.png", names)

            bad_spec = root / "bad.json"
            bad_spec.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                hb_main.main([str(bad_spec), str(empty)])

    def test_chunk_writer_hex_padding_at_power_of_16(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "sixteen.bin"
            # 16 blocks of 256 bytes -> indices 0x00..0x10 (17 QR codes, 2 hex digits).
            src.write_bytes(b"A" * (16 * 256))
            desc = Hardback(
                sources=[str(src)],
                outfile=str(root / "sixteen.epub"),
                qr=QR(block_size=256),
                qr_image_dir=str(root / "qr16"),
                progress_bar=False,
            )
            hb = hardback.Hardback(desc)
            hc = next(iter(cursor.HardbackCursor(hb)))
            written = [Path(p).name for p in chunk_writer.write_chunks(hc)]
            self.assertEqual(len(written), 17)
            self.assertEqual(written[0], "0-00.png")
            self.assertEqual(written[16], "0-10.png")

    def test_hasher_uses_custom_algorithm(self):
        digest = hasher.hash_digest([b"hello"], hasher=hashlib.md5).hexdigest()
        self.assertEqual(digest, hashlib.md5(b"hello").hexdigest())

    def test_qr_write_encodes_custom_index_bytes(self):
        qr = QR(version=1, block_size=4, document_bytes=2, index_bytes=4)
        qr_fill.fill_qr(qr)
        captured = {}

        def fake_make_qr(data, version, error):
            captured["data"] = data
            return mock.Mock()

        with mock.patch("hardback.qr.write.segno.make_qr", side_effect=fake_make_qr):
            buf = io.BytesIO()
            buf.name = "out.png"
            qr_write.write(qr, buf, 5, b"\xaa\xbb\xcc", b"hi")

        self.assertEqual(captured["data"], b"\x00\x00\x00\x05\xaa\xbbhi")

    def test_elapsed_bar_remaining_never_negative(self):
        import datetime

        times = iter(
            [
                datetime.datetime(2026, 1, 1, 0, 0, 0),
                datetime.datetime(2026, 1, 1, 0, 0, 2),
                datetime.datetime(2026, 1, 1, 0, 0, 4),
                datetime.datetime(2026, 1, 1, 0, 0, 6),
            ]
        )
        with mock.patch("hardback.util.elapsed_bar.datetime.datetime") as mock_dt:
            mock_dt.now.side_effect = lambda: next(times)
            bar = elapsed_bar.ElapsedBar(max=2, enable=True)
            bar.next = lambda: None
            bar.next_item("item1")
            self.assertIn("0:00:02 to go", bar.message)
            bar.next_item("item2")
            self.assertIn("0:00:00 to go", bar.message)
            bar.next_item("item3")
            self.assertIn("0:00:00 to go", bar.message)


INTRODUCTION = """
<html><head></head>
<body><h1>Introduction</h1>
<p>Introductary paragraph where I explain what is happening.
</p></body></html>
"""

ABOUT_THIS_BOOK = """
<h1>About this book</h1>
<p>Hello, this is my book.</p>
"""

PROPERTIES = "\
rendition:layout-pre-paginated\
 rendition:orientation-landscape\
 rendition:spread-none"

CHAPTERS = (
    Chapter("Introduction", "introduction.xhtml", INTRODUCTION),
    Chapter("About this book", "about.xhtml", ABOUT_THIS_BOOK),
)
