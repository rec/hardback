"""Print the SHA-256 digest of each regular file."""

from hashlib import sha256
from pathlib import Path
from typing import Annotated

import tyro
from pydantic import BaseModel
from tyro.conf import Positional

from .files import file_blocks, require_file


class HashCommand(BaseModel, frozen=True):
    files: Annotated[list[Path], Positional]


def hash_file(path: Path) -> str:
    require_file(path)
    digest = sha256()
    for block in file_blocks(path):
        digest.update(block)
    return digest.hexdigest()


if __name__ == "__main__":
    for path in tyro.cli(HashCommand).files:
        print(hash_file(path))
