"""Recover original files from Hardback QR payloads."""

import os
import posixpath
import re
import sys
from collections.abc import Iterable, Iterator
from hashlib import sha256
from io import BytesIO
from itertools import chain, pairwise
from pathlib import Path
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
    for payloads in _epub_chapters(epub):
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
    files = [
        f
        for chapter in _epub_chapters(epub)
        for f in _verify_payloads(chapter, index_bytes, document_bytes)
    ]
    return _publish_files(files, output_dir)


def recover_payloads(
    payloads: Iterable[bytes],
    output_dir: Path,
    *,
    index_bytes: int = 8,
    document_bytes: int = 8,
) -> list[Path]:
    """Verify unordered binary QR payloads and restore files by basename."""
    _validate_widths(index_bytes, document_bytes)
    files = _verify_payloads(payloads, index_bytes, document_bytes)
    return _publish_files(files, output_dir)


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
    payloads: Iterable[bytes], index_bytes: int, document_bytes: int
) -> list[tuple[str, list[bytes]]]:
    header_size = index_bytes + document_bytes
    groups: dict[bytes, tuple[set[bytes], dict[int, bytes]]] = {}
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
        elif blocks.setdefault(index, body) != body:
            raise RecoveryError(f"Conflicting data at index {index} for {prefix.hex()}")

    if not groups:
        raise RecoveryError("No QR payloads to recover")
    return [
        f
        for prefix, (metadata, blocks) in groups.items()
        for f in _verify_group(prefix, metadata, blocks, header_size)
    ]


def _verify_group(
    prefix: bytes, metadata: set[bytes], blocks: dict[int, bytes], header_size: int
) -> Iterator[tuple[str, list[bytes]]]:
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

    data_blocks = _verify_blocks(first, blocks)
    for record in records:
        yield record.file_name, data_blocks


def _verify_blocks(record: Metadata, blocks: dict[int, bytes]) -> list[bytes]:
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

    digest = sha256()
    data: list[bytes] = []
    for index in indices:
        block = blocks[index]
        expected = min(size, file_bytes - (index - 1) * size)
        if len(block) != expected:
            raise RecoveryError(
                f"Invalid length for block {index} of {name!r}: "
                f"got {len(block)} bytes, expected {expected}"
            )
        digest.update(block)
        data.append(block)
    if digest.hexdigest() != record.sha256:
        raise RecoveryError(f"SHA-256 mismatch for {name!r}")
    return data


def _publish_files(
    files: list[tuple[str, list[bytes]]], output_dir: Path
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
    for target, (_, blocks) in zip(targets, files, strict=True):
        with publication(target) as temporary, temporary.open("wb") as stream:
            stream.writelines(blocks)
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


def _epub_chapters(epub: Path) -> Iterator[list[bytes]]:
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
                yield _chapter_payloads(archive, chapter)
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
        package = ElementTree.fromstring(archive.read(path))
        directory = posixpath.dirname(path)
        chapters = []
        for item in package.findall("{*}manifest/{*}item"):
            href = unquote(item.attrib["href"])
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


def _chapter_payloads(archive: ZipFile, chapter: ZipInfo) -> list[bytes]:
    try:
        root = ElementTree.fromstring(archive.read(chapter))
    except ElementTree.ParseError as error:
        raise RecoveryError(
            f"Invalid EPUB chapter {chapter.filename}: {error}"
        ) from error
    paths: set[str] = set()
    payloads: list[bytes] = []
    for image in root.iter(_XHTML_IMAGE):
        source = image.get("src", "")
        if source == "empty.png":
            # Early Hardback EPUBs used a blank PNG to fill unused table cells.
            continue
        url = urlsplit(source)
        reference = unquote(url.path)
        directory = posixpath.dirname(chapter.filename)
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
            raise RecoveryError(
                f"Invalid QR image reference {source!r} in {chapter.filename}"
            )
        if path in paths:
            continue
        paths.add(path)
        try:
            encoded = archive.read(path)
        except KeyError as error:
            raise RecoveryError(f"Missing QR image {path!r} in EPUB") from error
        with BytesIO(encoded) as buffer, Image.open(buffer) as symbol:
            payloads.extend(_decode_image(symbol, path))
    return payloads


def _decode_image(image: Image.Image, name: str) -> Iterator[bytes]:
    with image.convert("L") as pixels:
        formats = zxingcpp.BarcodeFormats(zxingcpp.BarcodeFormat.QRCode)
        codes = zxingcpp.read_barcodes(pixels, formats=formats)
    if not codes:
        raise RecoveryError(f"No QR code found in {name}")
    for code in codes:
        yield code.bytes


_MAX_PAYLOAD_SIZE = 2953  # QR version 40, error correction L, byte mode.
_QR_CHAPTER = re.compile(r"(?:qr-codes-[0-9]+|full_chapter_[0-9]+|chapter2)\.xhtml")
_WINDOWS_DEVICE = re.compile(
    r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", re.I
)
_XHTML_IMAGE = "{http://www.w3.org/1999/xhtml}img"
_YAML_STRING = "tag:yaml.org,2002:str"


if __name__ == "__main__":
    main()
