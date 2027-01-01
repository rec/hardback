import os
import stat
from collections.abc import Generator
from pathlib import Path


def require_file(path: Path) -> None:
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"Expected a regular file: {path}")


def file_blocks(
    filename: Path, block_size: int = 65536
) -> Generator[bytes, None, None]:
    # A FIFO substituted after the initial stat must not block opening.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(filename, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"Expected a regular file: {filename}")
        remaining = info.st_size
        while remaining:
            block = stream.read(min(block_size, remaining))
            if not block:
                raise ValueError(f"Source truncated during backup: {filename}")
            remaining -= len(block)
            yield block
        if stream.read(1):
            raise ValueError(f"Source grew during backup: {filename}")
