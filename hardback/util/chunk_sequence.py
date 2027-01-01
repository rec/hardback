import math
from collections.abc import Iterable, Iterator


def chunk_sequence(items: Iterable[str], columns: int, rows: int) -> Iterator[str]:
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


def guess_metadata_every(page_size: int) -> int:
    if page_size <= 0:
        raise ValueError("Grid must contain at least one cell")
    sizes = range(page_size, 2 * page_size)
    return min(
        sizes, key=lambda i: (math.gcd(page_size, i + 1), abs(1.5 * page_size - i), -i)
    )
