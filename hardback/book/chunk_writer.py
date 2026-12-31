from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path

from ebooklib.book import EpubBook
from ebooklib.items import EpubImage
from tqdm import tqdm

from ..qr.qr import QR
from ..qr.write import png_bytes
from ..util.files import file_blocks
from .metadata import Metadata


class ChunkWriter:
    """Supply one source's QR images in EPUB item order without caching PNGs."""

    def __init__(
        self,
        source: Path,
        metadata: Metadata,
        qr: QR,
        directory: Path | None,
        bar: tqdm | None,
    ) -> None:
        self.source = source
        self.metadata = metadata
        self.qr = qr
        self.directory = directory
        self.bar = bar
        self._blocks = file_blocks(source, qr.block_size)
        self._document = bytes.fromhex(metadata.sha256)
        self._digest = sha256()
        self._size = 0
        self._next_index = 0

    def add_items(self, ebook: EpubBook, number: int) -> Iterator[str]:
        digits = len(f"{self.metadata.block.count:x}")
        for index in range(self.metadata.block.count + 1):
            name = f"{number}-{index:0{digits}x}.png"
            ebook.add_item(_ChunkImage(f"qr_{number}_{index}", name, self, index))
            yield name

    def render(self, index: int, name: str) -> bytes:
        if index != self._next_index:
            raise ValueError(f"QR images requested out of order: {self.source}")
        if index == 0:
            block = self.metadata.payload()
        else:
            block = next(self._blocks, None)
            if block is None:
                raise ValueError(f"Source truncated during backup: {self.source}")
            self._size += len(block)
            if self._size > self.metadata.file_bytes:
                raise ValueError(f"Source grew during backup: {self.source}")
            self._digest.update(block)
        image = png_bytes(self.qr, index, self._document, block)
        if index == self.metadata.block.count:
            if next(self._blocks, None) is not None:
                raise ValueError(f"Source grew during backup: {self.source}")
            if (
                self._size != self.metadata.file_bytes
                or self._digest.digest() != self._document
            ):
                raise ValueError(f"Source changed during backup: {self.source}")
        if self.directory is not None:
            with (self.directory / name).open("xb") as stream:
                stream.write(image)
        if self.bar is not None:
            self.bar.set_description(f"Encoding {name}", refresh=False)
            self.bar.update(1)
        self._next_index += 1
        return image

    def require_complete(self) -> None:
        if self._next_index != self.metadata.block.count + 1:
            raise ValueError(f"EPUB writer skipped QR images: {self.source}")

    def close(self) -> None:
        self._blocks.close()


class _ChunkImage(EpubImage):
    def __init__(self, uid: str, name: str, writer: ChunkWriter, index: int) -> None:
        super().__init__(uid=uid, file_name=name, media_type="image/png")
        self._writer = writer
        self._index = index

    def get_content(self, default: str | bytes | None = None) -> bytes:
        return self._writer.render(self._index, self.file_name)
