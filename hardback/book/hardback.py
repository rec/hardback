from pathlib import Path

from ebooklib import epub

from ..qr.fill import fill_qr
from ..util import hasher
from ..util.elapsed_bar import ElapsedBar
from . import metadata
from .css import make_css


def _iter_toc_items(entries, _seen=None):
    if _seen is None:
        _seen = set()
    for entry in entries:
        if isinstance(entry, (tuple, list)):
            section, children = entry
            if isinstance(section, epub.EpubItem) and id(section) not in _seen:
                _seen.add(id(section))
                yield section
            yield from _iter_toc_items(children, _seen)
        elif isinstance(entry, epub.EpubItem) and id(entry) not in _seen:
            _seen.add(id(entry))
            yield entry


class Hardback:
    def __init__(self, desc):
        if not desc.sources:
            raise ValueError("No filename")
        # Must be done first
        desc.book.fill(desc.sources)
        fill_qr(desc.qr)

        head = Path(desc.sources[0])
        desc.outfile = desc.outfile or head.stem + ".epub"

        self.desc = desc
        self.metadatas = [metadata.metadata(desc, s) for s in desc.sources]
        total_blocks = sum(1 + m["block"]["count"] for m in self.metadatas)

        if not desc.book.identifier:
            hashes = (m["sha256"].encode() for m in self.metadatas)
            d = hasher.hash_digest(hashes)
            desc.book.identifier = d.hexdigest()

        self.book = epub.EpubBook()

        desc.book.apply(self.book, desc.sources)
        self.book.default_css = make_css("default")
        self.add_items(self.book.default_css)
        self.bar = ElapsedBar(max=total_blocks, enable=desc.progress_bar)

    def add_items(self, *items):
        for i in items:
            self.book.add_item(i)

    def write(self):
        nav_css = make_css("nav")
        nav = epub.EpubNav()
        nav.add_item(nav_css)
        self.add_items(epub.EpubNcx(), nav, nav_css)
        cover = self.book.get_item_with_id("cover")
        if cover and self.desc.book.cover_matrix and not self.desc.book.cover:
            cover.is_linear = True
        spine = ["cover"] if cover else []
        spine.append("nav")
        spine.extend(_iter_toc_items(self.book.toc))
        self.book.spine = spine
        epub.write_epub(self.desc.outfile, self.book, self.desc.options or None)
