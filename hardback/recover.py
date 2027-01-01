"""Recover original files from Hardback QR payloads."""

import os
import posixpath
import re
import sys
from collections.abc import Generator, Iterable, Iterator
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from itertools import chain, pairwise
from pathlib import Path
from tempfile import TemporaryFile
from typing import IO, BinaryIO
from unicodedata import normalize
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile, ZipInfo

import tyro
import yaml
import zxingcpp
from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from .book.metadata import Metadata
from .util.files import require_file
from .util.publish import publication


class RecoveryError(ValueError):
    """The payloads do not describe a complete, recoverable archive."""


class RecoverCommand(BaseModel, frozen=True):
    """Recover verified files from one EPUB, raw QR payloads, or scan images."""

    output_dir: Path
    """Directory for the recovered files. Created if needed."""

    epub: Path | None = None
    """Hardback EPUB containing the QR images."""

    payloads: list[Path] = Field(default_factory=list)
    """Raw binary files containing one decoded QR payload each."""

    scans: list[Path] = Field(default_factory=list)
    """Scan images containing Hardback QR codes."""

    index_bytes: int = 8
    """Number of bytes in the original signed data block index."""

    document_bytes: int = 8
    """Number of bytes in the original SHA-256 prefix."""


def epub_payloads(epub: Path) -> Iterator[bytes]:
    """Decode the QR images referenced by the book's QR chapters."""
    with closing(_epub_chapters(epub)) as chapters:
        for payloads in chapters:
            yield from payloads


def scan_payloads(scans: Iterable[Path]) -> Iterator[bytes]:
    """Decode the QR codes found in each scan image."""
    for scan in scans:
        require_file(scan)
        with Image.open(scan) as image:
            yield from _decode_image(image, str(scan))


def recover_epub(
    epub: Path, output_dir: Path, *, index_bytes: int = 8, document_bytes: int = 8
) -> list[Path]:
    """Verify and restore the book's files, keeping all its source chapters."""
    _validate_widths(index_bytes, document_bytes)
    with TemporaryFile("w+b") as spool:
        with closing(_epub_chapters(epub)) as chapters:
            files = [
                f
                for chapter in chapters
                for f in _verify_payloads(chapter, index_bytes, document_bytes, spool)
            ]
        return _publish_files(files, output_dir, spool)


def recover_payloads(
    payloads: Iterable[bytes],
    output_dir: Path,
    *,
    index_bytes: int = 8,
    document_bytes: int = 8,
) -> list[Path]:
    """Verify unordered binary QR payloads and restore files by basename."""
    _validate_widths(index_bytes, document_bytes)
    with TemporaryFile("w+b") as spool:
        files = _verify_payloads(payloads, index_bytes, document_bytes, spool)
        return _publish_files(files, output_dir, spool)


def main(args: list[str] | None = None) -> None:
    command = tyro.cli(RecoverCommand, args=args)
    if sum(bool(i) for i in (command.epub, command.payloads, command.scans)) != 1:
        sys.exit("Specify exactly one of --epub, --payloads, and --scans")
    try:
        if command.epub is not None:
            recovered = recover_epub(
                command.epub,
                command.output_dir,
                index_bytes=command.index_bytes,
                document_bytes=command.document_bytes,
            )
        else:
            payloads = (
                scan_payloads(command.scans)
                if command.scans
                else _raw_payloads(command.payloads)
            )
            recovered = recover_payloads(
                payloads,
                command.output_dir,
                index_bytes=command.index_bytes,
                document_bytes=command.document_bytes,
            )
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        sys.exit(str(error))
    for path in recovered:
        print(path)


class _MetadataLoader(yaml.SafeLoader):
    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[object, object]:
        seen: set[str] = set()
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag != _YAML_STRING:
                raise RecoveryError("Metadata mapping keys must be strings")
            if key.value in seen:
                raise RecoveryError(f"Duplicate metadata key {key.value!r}")
            seen.add(key.value)
        return super().construct_mapping(node, deep)


def _validate_widths(index_bytes: int, document_bytes: int) -> None:
    if type(index_bytes) is not int or index_bytes < 1:
        raise RecoveryError("index_bytes must be a positive integer")
    if type(document_bytes) is not int or not 0 <= document_bytes <= 32:
        raise RecoveryError("document_bytes must be an integer from 0 to 32")


def _raw_payloads(paths: Iterable[Path]) -> Iterator[bytes]:
    for path in paths:
        require_file(path)
        with path.open("rb") as stream:
            yield stream.read(_MAX_PAYLOAD_SIZE + 1)


def _verify_payloads(
    payloads: Iterable[bytes], index_bytes: int, document_bytes: int, spool: BinaryIO
) -> list[tuple[str, list[tuple[int, int]]]]:
    header_size = index_bytes + document_bytes
    groups: dict[bytes, tuple[set[bytes], dict[int, tuple[int, int]]]] = {}
    end = spool.seek(0, os.SEEK_END)
    for payload in payloads:
        if not header_size < len(payload) <= _MAX_PAYLOAD_SIZE:
            raise RecoveryError(f"Malformed QR payload with {len(payload)} bytes")
        index = int.from_bytes(payload[:index_bytes], "big", signed=True)
        if index < 0:
            raise RecoveryError(f"Negative QR block index {index}")
        prefix = payload[index_bytes:header_size]
        metadata, blocks = groups.setdefault(prefix, (set(), {}))
        body = payload[header_size:]
        if index == 0:
            metadata.add(body)
        elif index in blocks:
            offset, length = blocks[index]
            spool.seek(offset)
            if length != len(body) or _read_spool(spool, length) != body:
                raise RecoveryError(
                    f"Conflicting data at index {index} for {prefix.hex()}"
                )
            spool.seek(end)
        else:
            # Append in arrival order. The untrusted index is only a dictionary key.
            blocks[index] = (end, len(body))
            end += spool.write(body)

    if not groups:
        raise RecoveryError("No QR payloads to recover")
    return [
        f
        for prefix, (metadata, blocks) in groups.items()
        for f in _verify_group(prefix, metadata, blocks, header_size, spool)
    ]


def _verify_group(
    prefix: bytes,
    metadata: set[bytes],
    blocks: dict[int, tuple[int, int]],
    header_size: int,
    spool: BinaryIO,
) -> Iterator[tuple[str, list[tuple[int, int]]]]:
    prefix_hex = prefix.hex()
    if not metadata:
        raise RecoveryError(f"Missing metadata at index 0 for {prefix_hex}")
    records: list[Metadata] = []
    for body in sorted(metadata):
        try:
            data: object = yaml.load(body.decode("utf-8"), Loader=_MetadataLoader)
            record = Metadata.model_validate(data, strict=True)
        except (UnicodeError, yaml.YAMLError, ValidationError, RecursionError) as error:
            raise RecoveryError(
                f"Invalid metadata for {prefix_hex}: {error}"
            ) from error
        name = record.file_name
        if not record.sha256.startswith(prefix_hex):
            raise RecoveryError(f"Digest prefix disagrees with metadata for {name!r}")
        if record.chunk.size != record.block.size + header_size:
            raise RecoveryError(f"Header size disagrees with metadata for {name!r}")
        if len(body) > record.block.size:
            raise RecoveryError(f"Metadata exceeds block size for {name!r}")
        records.append(record)

    if len({r.sha256 for r in records}) != 1:
        raise RecoveryError(f"Conflicting full digests for prefix {prefix_hex}")

    first = records[0]
    if any((r.file_bytes, r.block) != (first.file_bytes, first.block) for r in records):
        raise RecoveryError(f"Conflicting block layouts for {first.sha256}")

    data_blocks = _verify_blocks(first, blocks, spool)
    for record in records:
        yield record.file_name, data_blocks


def _verify_blocks(
    record: Metadata, blocks: dict[int, tuple[int, int]], spool: BinaryIO
) -> list[tuple[int, int]]:
    count, size = record.block.count, record.block.size
    file_bytes = record.file_bytes
    name = record.file_name
    if count != (file_bytes + size - 1) // size:
        raise RecoveryError(f"Block count disagrees with file size for {name!r}")
    indices = sorted(blocks)
    if indices and indices[-1] > count:
        raise RecoveryError(f"Unexpected block index {indices[-1]} for {name!r}")
    if len(indices) != count:
        missing = [
            str(a + 1) if b == a + 2 else f"{a + 1}-{b - 1}"
            for a, b in pairwise(chain((0,), indices, (count + 1,)))
            if b > a + 1
        ]
        raise RecoveryError(f"Missing block indices for {name!r}: {', '.join(missing)}")

    # Adjacent blocks in an EPUB usually form one continuous span per file.
    spans: list[tuple[int, int]] = []
    for index in indices:
        offset, length = blocks[index]
        expected = min(size, file_bytes - (index - 1) * size)
        if length != expected:
            raise RecoveryError(
                f"Invalid length for block {index} of {name!r}: "
                f"got {length} bytes, expected {expected}"
            )
        if spans and sum(spans[-1]) == offset:
            start, previous_length = spans[-1]
            spans[-1] = (start, previous_length + length)
        else:
            spans.append(blocks[index])
    digest = sha256()
    for data in _read_spans(spool, spans):
        digest.update(data)
    if digest.hexdigest() != record.sha256:
        raise RecoveryError(f"SHA-256 mismatch for {name!r}")
    return spans


def _read_spans(spool: BinaryIO, spans: list[tuple[int, int]]) -> Iterator[bytes]:
    for offset, length in spans:
        spool.seek(offset)
        while length:
            size = min(length, _COPY_BUFFER_SIZE)
            yield _read_spool(spool, size)
            length -= size


def _read_spool(spool: BinaryIO, length: int) -> bytes:
    data = spool.read(length)
    if len(data) != length:
        raise RecoveryError("Recovery temporary file ended prematurely")
    return data


def _publish_files(
    files: list[tuple[str, list[tuple[int, int]]]], output_dir: Path, spool: BinaryIO
) -> list[Path]:
    for name, _ in files:
        _validate_filename(name)
    original_names = {_filename_key(n) for n, _ in files}
    used_names: set[str] = set()
    targets: list[Path] = []
    for name, _ in files:
        original = Path(name)
        number = 1
        key = _filename_key(name)
        while key in used_names or (number > 1 and key in original_names):
            number += 1
            name = f"{original.stem} ({number}){original.suffix}"
            key = _filename_key(name)
        used_names.add(key)
        target = output_dir / name
        if target.is_symlink() or target.exists():
            raise FileExistsError(f"Recovery destination already exists: {target}")
        targets.append(target)

    output_dir.mkdir(parents=True, exist_ok=True)
    for target, (_, spans) in zip(targets, files, strict=True):
        with publication(target) as temporary, temporary.open("wb") as stream:
            stream.writelines(_read_spans(spool, spans))
    return targets


def _validate_filename(name: str) -> None:
    if os.name == "nt" and (
        name.endswith((".", " "))
        or any(c in '<>:"|?*' or ord(c) < 32 for c in name)
        or _WINDOWS_DEVICE.fullmatch(name.partition(".")[0].rstrip())
    ):
        raise RecoveryError(f"Invalid archived filename on Windows: {name!r}")


def _filename_key(name: str) -> str:
    return normalize("NFC", name).casefold()


def _epub_chapters(epub: Path) -> Generator[Iterator[bytes], None, None]:
    require_file(epub)
    try:
        with ZipFile(epub) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise RecoveryError(f"Duplicate ZIP paths in {epub}")
            chapters = _manifest_chapters(archive)
            if not chapters:
                raise RecoveryError(f"No Hardback QR chapters found in {epub}")
            for chapter in chapters:
                with closing(_chapter_payloads(archive, chapter)) as payloads:
                    yield payloads
    except BadZipFile as error:
        raise RecoveryError(f"Invalid EPUB {epub}: {error}") from error


def _manifest_chapters(archive: ZipFile) -> list[ZipInfo]:
    """Account for every declared source even when a whole chapter is missing."""
    try:
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        root = container.find(".//{*}rootfile")
        if root is None:
            raise RecoveryError("Missing EPUB rootfile")
        path = root.attrib["full-path"]
        directory = posixpath.dirname(path)
        chapters = []
        with archive.open(path) as stream:
            for elements in _xml_elements(stream):
                if (
                    len(elements) == 3
                    and elements[1].tag.rsplit("}", 1)[-1] == "manifest"
                    and elements[2].tag.rsplit("}", 1)[-1] == "item"
                ):
                    href = unquote(elements[2].attrib["href"])
                    if _QR_CHAPTER.fullmatch(posixpath.basename(href)):
                        name = posixpath.normpath(posixpath.join(directory, href))
                        chapters.append(archive.getinfo(name))
    except (ElementTree.ParseError, KeyError) as error:
        raise RecoveryError(f"Incomplete EPUB manifest or chapter: {error}") from error
    available = {
        n for n in archive.namelist() if _QR_CHAPTER.fullmatch(posixpath.basename(n))
    }
    if available != {c.filename for c in chapters} or len(available) != len(chapters):
        raise RecoveryError("QR chapters disagree with the EPUB manifest")
    return chapters


def _chapter_payloads(
    archive: ZipFile, chapter: ZipInfo
) -> Generator[bytes, None, None]:
    paths: set[str] = set()
    directory = posixpath.dirname(chapter.filename)
    try:
        with archive.open(chapter) as stream:
            for elements in _xml_elements(stream):
                element = elements[-1]
                if element.tag != _XHTML_IMAGE:
                    continue
                source = element.get("src", "")
                if source == "empty.png":
                    # Early books used a blank PNG to fill unused table cells.
                    continue
                path = _chapter_image_path(source, directory, chapter.filename)
                if path in paths:
                    continue
                paths.add(path)
                try:
                    encoded = archive.read(path)
                except KeyError as error:
                    raise RecoveryError(f"Missing QR image {path!r} in EPUB") from error
                with BytesIO(encoded) as buffer, Image.open(buffer) as symbol:
                    yield from _decode_image(symbol, path)
    except ElementTree.ParseError as error:
        raise RecoveryError(
            f"Invalid EPUB chapter {chapter.filename}: {error}"
        ) from error
    except BadZipFile as error:
        raise RecoveryError(f"Invalid EPUB {archive.filename}: {error}") from error


def _xml_elements(stream: IO[bytes]) -> Iterator[tuple[ElementTree.Element, ...]]:
    """Yield the path to each opening tag and release completed subtrees."""
    elements: list[ElementTree.Element] = []
    for event, element in ElementTree.iterparse(stream, ("start", "end")):
        if event == "start":
            elements.append(element)
            yield tuple(elements)
        else:
            elements.pop()
            if elements:
                elements[-1].remove(element)


def _chapter_image_path(source: str, directory: str, chapter: str) -> str:
    url = urlsplit(source)
    reference = unquote(url.path)
    path = posixpath.normpath(posixpath.join(directory, reference))
    if (
        url.scheme
        or url.netloc
        or not reference
        or reference.startswith("/")
        or "\\" in reference
        or path == ".."
        or path.startswith("../")
    ):
        raise RecoveryError(f"Invalid QR image reference {source!r} in {chapter}")
    return path


def _decode_image(image: Image.Image, name: str) -> Iterator[bytes]:
    with image.convert("L") as pixels:
        formats = zxingcpp.BarcodeFormats(zxingcpp.BarcodeFormat.QRCode)
        codes = zxingcpp.read_barcodes(pixels, formats=formats)
    if not codes:
        raise RecoveryError(f"No QR code found in {name}")
    for code in codes:
        yield code.bytes


_MAX_PAYLOAD_SIZE = 2953  # QR version 40, error correction L, byte mode.
_COPY_BUFFER_SIZE = 64 * 1024
_QR_CHAPTER = re.compile(r"(?:qr-codes-[0-9]+|full_chapter_[0-9]+|chapter2)\.xhtml")
_WINDOWS_DEVICE = re.compile(
    r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", re.I
)
_XHTML_IMAGE = "{http://www.w3.org/1999/xhtml}img"
_YAML_STRING = "tag:yaml.org,2002:str"


if __name__ == "__main__":
    main()
