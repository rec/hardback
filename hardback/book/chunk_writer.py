from collections.abc import Iterator
from hashlib import sha256
from itertools import chain
from pathlib import Path

from ebooklib.book import EpubBook
from ebooklib.items import EpubImage
from progress.bar import Bar

from ..qr.qr import QR
from ..qr.write import png_bytes
from ..util.files import file_blocks
from .metadata import Metadata


def write_chunks(
    ebook: EpubBook,
    source: Path,
    number: int,
    metadata: Metadata,
    qr: QR,
    directory: Path | None,
    bar: Bar | None,
) -> Iterator[str]:
    """Encode directly into the book and check the second pass before publication."""
    document = bytes.fromhex(metadata.sha256)
    digits = len(f"{metadata.block.count:x}")
    digest = sha256()
    size = 0
    blocks = file_blocks(source, qr.block_size)
    for index, data in enumerate(chain((metadata.payload(),), blocks)):
        if index:
            size += len(data)
            if size > metadata.file_bytes:
                raise ValueError(f"Source grew during backup: {source}")
            digest.update(data)
        name = f"{number}-{index:0{digits}x}.png"
        image = png_bytes(qr, index, document, data)
        if directory is not None:
            with (directory / name).open("xb") as stream:
                stream.write(image)
        ebook.add_item(
            EpubImage(uid=f"qr_{number}_{index}", file_name=name, content=image)
        )
        if bar is not None:
            bar.message = name
            bar.next()
        yield name
    if size != metadata.file_bytes or digest.digest() != document:
        raise ValueError(f"Source changed during backup: {source}")
