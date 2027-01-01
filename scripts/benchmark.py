"""Measure each Hardback operation in a fresh process. See plan/issues.md."""

import sys
from collections.abc import Callable, Iterator
from multiprocessing import get_context
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter

from hardback.book.hardback import write_book
from hardback.book.metadata import Metadata
from hardback.data.spec import BookSpec
from hardback.qr.qr import QR
from hardback.recover import recover_epub, recover_payloads
from hardback.util.files import file_blocks
from hardback.util.hasher import hash_file


def main() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "input.bin"
        _generate(source, 4)
        _measure(_write, source)
        _measure(_read, source)
        _generate(source, 64)
        _measure(_restore, source)


def _generate(path: Path, mib: int) -> None:
    random = Random(42)
    with path.open("wb") as stream:
        for _ in range(mib * 16):
            stream.write(random.randbytes(65536))


def _measure(operation: Callable[[Path], None], source: Path) -> None:
    process = get_context("spawn").Process(target=operation, args=(source,))
    process.start()
    process.join()
    if process.exitcode:
        sys.exit(f"{operation} failed with status {process.exitcode}")


def _write(source: Path) -> None:
    spec = BookSpec(
        sources=[source], outfile=source.with_suffix(".epub"), progress_bar=False
    )
    start = perf_counter()
    write_book(spec)
    _report("Write EPUB", start)


def _read(source: Path) -> None:
    start = perf_counter()
    (result,) = recover_epub(source.with_suffix(".epub"), source.parent / "epub")
    _report("Read EPUB", start)
    if hash_file(result) != hash_file(source):
        raise ValueError("EPUB round trip failed")


def _restore(source: Path) -> None:
    record = Metadata.from_source(source, QR(), [5, 7])
    prefix = bytes.fromhex(record.sha256)[:8]

    def payloads() -> Iterator[bytes]:
        for index, block in enumerate(file_blocks(source, record.block.size), 1):
            yield index.to_bytes(8, "big") + prefix + block
        yield bytes(8) + prefix + record.payload()

    start = perf_counter()
    (result,) = recover_payloads(payloads(), source.parent / "payloads")
    _report("Restore payloads", start)
    if hash_file(result) != record.sha256:
        raise ValueError("Payload round trip failed")


def _report(label: str, start: float) -> None:
    elapsed = perf_counter() - start
    peak = ""
    if sys.platform in {"darwin", "linux"}:
        from resource import RUSAGE_SELF, getrusage

        unit = 1024**2 if sys.platform == "darwin" else 1024
        peak = f", {getrusage(RUSAGE_SELF).ru_maxrss / unit:.1f} MiB peak RSS"
    print(f"{label} took {elapsed:.3f} s{peak}", flush=True)


if __name__ == "__main__":
    main()
