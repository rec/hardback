import math
from collections.abc import Iterable, Iterator
from typing import TypeVar

T = TypeVar("T")


def chunk_sequence(items: Iterable[T], columns: int, rows: int) -> Iterator[T]:
    """Repeat the metadata image at different positions in successive grids."""
    interval = guess_metadata_every(columns * rows)
    images = iter(items)
    if (metadata := next(images, None)) is None:
        return
    yield metadata
    for i, item in enumerate(images, start=1):
        if i % interval == 0:
            yield metadata
        yield item


def grid_number(index: int, columns: int, rows: int) -> int:
    """Return the one-based grid number of a positive data block index."""
    if index < 1:
        raise ValueError("Data block index must be positive")
    capacity = columns * rows
    interval = guess_metadata_every(capacity)
    # Index zero already accounts for the first metadata cell.
    position = index + index // interval
    return position // capacity + 1


def guess_metadata_every(page_size: int) -> int:
    if page_size <= 0:
        raise ValueError("Grid must contain at least one cell")
    sizes = range(page_size, 2 * page_size)
    return min(
        sizes, key=lambda i: (math.gcd(page_size, i + 1), abs(1.5 * page_size - i), -i)
    )
