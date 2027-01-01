from datetime import datetime, timezone
from html import escape
from pathlib import Path, PureWindowsPath

import yaml
from pydantic import BaseModel, Field, field_validator

from ..qr.qr import QR
from ..util.chunk_sequence import guess_metadata_every
from ..util.hasher import hash_file


class Size(BaseModel, frozen=True, extra="forbid"):
    count: int = Field(ge=0)
    size: int = Field(gt=0)


class Metadata(BaseModel, frozen=True, extra="forbid"):
    """Index-zero record in the original Hardback format."""

    file_name: str
    file_bytes: int = Field(ge=0)
    timestamp: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    dimensions: list[int]
    block: Size
    chunk: Size

    @field_validator("file_name")
    @classmethod
    def basename(cls, name: str) -> str:
        if (
            name in {"", ".", ".."}
            or any(c in name for c in "/\\\x00")
            or PureWindowsPath(name).drive
        ):
            raise ValueError(f"Invalid archived filename {name!r}: expected a basename")
        return name

    @classmethod
    def from_source(cls, source: Path, qr: QR, dimensions: list[int]) -> "Metadata":
        stat = source.stat()
        qr = qr.resolved()
        count, symbols = counts(stat.st_size, qr.block_size, dimensions)
        qr.validate_index(count)
        stamp = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
        return cls(
            file_name=source.name,
            file_bytes=stat.st_size,
            timestamp=str(stamp.replace(tzinfo=None)),
            sha256=hash_file(source),
            dimensions=dimensions,
            block=Size(count=count, size=qr.block_size),
            chunk=Size(count=symbols, size=qr.chunk_size),
        )

    def payload(self) -> bytes:
        return yaml.safe_dump(self.model_dump()).encode()

    def html(self, qr: QR) -> str:
        # Keep the header widths visible even if the original spec is lost.
        widths = ""
        if qr.index_bytes != 8 or qr.document_bytes != 8:
            widths = (
                f" --index-bytes {qr.index_bytes} --document-bytes {qr.document_bytes}"
            )
        return (
            "<p>Print the QR grids at the intended scale, keeping the white "
            "borders. Scan them and check the images together. For one scan, run "
            f"<code>hardback-recover --check --scans page.png{widths}</code></p>"
            f"<p>Signed big-endian index ({qr.index_bytes} bytes), "
            f"SHA-256 prefix ({qr.document_bytes} bytes), then payload. "
            "Index 0 contains YAML metadata. Join data blocks in index order "
            "starting at 1. Ignore identical repeats. Check the byte count "
            "and full SHA-256 digest below.</p>"
            f"<pre>{escape(self.payload().decode(), quote=False)}</pre>"
        )


def counts(length: int, block_size: int, dimensions: list[int]) -> tuple[int, int]:
    """Return data blocks and printed symbols including metadata repeats."""
    count = (length + block_size - 1) // block_size
    interval = guess_metadata_every(dimensions[0] * dimensions[1])
    return count, 1 + count + count // interval
