from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
import segno
import yaml
from PIL import Image

from hardback.recover import (
    RecoveryError,
    check_epub,
    check_payloads,
    epub_payloads,
    main,
    recover_epub,
    recover_payloads,
)


def test_recovers_shuffled_default_payloads_and_empty_file(tmp_path: Path) -> None:
    data = bytes(range(256)) * 8 + b"\x00\x80\xff"
    record = _payloads("archive.bin", data)
    epub = tmp_path / "archive.epub"
    _write_epub(epub, [record[::-1] + record[:1], _payloads("empty.bin", b"")])

    recovered = tmp_path / "epub"
    assert recover_epub(epub, recovered) == [
        recovered / "archive.bin",
        recovered / "empty.bin",
    ]
    assert (recovered / "archive.bin").read_bytes() == data
    assert (recovered / "empty.bin").read_bytes() == b""

    decoded = list(epub_payloads(epub))
    shuffled = decoded[-2:] + decoded[:-2] + decoded[-2:-1]
    raw = tmp_path / "raw"
    recover_payloads(shuffled, raw)
    assert (raw / "archive.bin").read_bytes() == data
    assert (raw / "empty.bin").read_bytes() == b""


def test_recovers_checked_in_2019_book(tmp_path: Path) -> None:
    fixture = Path(__file__).parents[2] / "images" / "laser.epub"
    original = Path(__file__).parent / "data" / "laser.png"

    records = check_epub(fixture)
    assert not list(tmp_path.iterdir())
    paths = recover_epub(fixture, tmp_path)

    (record,) = records
    assert record.file_name == "laser.png"
    assert record.file_bytes == original.stat().st_size
    assert record.sha256 == sha256(original.read_bytes()).hexdigest()
    assert paths == [tmp_path / "laser.png"]
    assert paths[0].read_bytes() == original.read_bytes()


def test_epub_keeps_distinct_chapters_with_identical_payloads(tmp_path: Path) -> None:
    record = _payloads("notes.txt", b"repeated")
    epub = tmp_path / "archive.epub"
    _write_epub(epub, [record, record, _payloads("notes (2).txt", b"other")])
    output = tmp_path / "recovered"

    paths = recover_epub(epub, output)

    assert [r.file_name for r in check_epub(epub)] == [
        "notes.txt",
        "notes.txt",
        "notes (2).txt",
    ]
    assert [p.name for p in paths] == ["notes.txt", "notes (3).txt", "notes (2).txt"]
    assert [p.read_bytes() for p in paths] == [b"repeated", b"repeated", b"other"]


def test_raw_payloads_keep_different_names_for_same_file_bytes(tmp_path: Path) -> None:
    first = _payloads("original.txt", b"same bytes")
    second = _payloads("copy.txt", b"same bytes")
    other = _payloads("original.txt", b"another file with same name")

    paths = recover_payloads(first + second + other, tmp_path)

    assert {p.name: p.read_bytes() for p in paths} == {
        "original.txt": b"same bytes",
        "copy.txt": b"same bytes",
        "original (2).txt": b"another file with same name",
    }


def test_reports_missing_indices_and_leaves_valid_file_unpublished(
    tmp_path: Path,
) -> None:
    complete = _payloads("complete.bin", b"complete")
    incomplete = _payloads("incomplete.bin", bytes(range(256)) * 16)

    with pytest.raises(RecoveryError, match="Missing block indices.*2-3"):
        recover_payloads(complete + incomplete[:2] + incomplete[-1:], tmp_path)

    assert not list(tmp_path.iterdir())


def test_rejects_missing_metadata(tmp_path: Path) -> None:
    with pytest.raises(RecoveryError, match="Missing metadata at index 0"):
        recover_payloads(_payloads("archive.bin", b"data")[1:], tmp_path)


def test_missing_blocks_report_the_grid_after_metadata_repeats() -> None:
    data = bytes(range(256)) * (4 * 120)
    payloads = _payloads("archive.bin", data, repeat_count=2)

    with pytest.raises(
        RecoveryError,
        match=rf"Missing block indices .*: 69-103\. Scan grid 3 of 4 again.*"
        rf"{sha256(data).hexdigest()[:12]}",
    ):
        check_payloads(payloads[:69] + payloads[104:])


@pytest.mark.parametrize(
    ("dimensions", "repeat_count"),
    [([5, 7], 0), ([0, 7], 1), ([5, 7, 1], 1), ([5, 2**100], 1)],
)
def test_missing_blocks_omit_grid_when_layout_is_uncertain(
    dimensions: list[int], repeat_count: int
) -> None:
    data = bytes(range(256)) * (4 * 70)
    metadata, *_ = _payloads(
        "archive.bin", data, dimensions=dimensions, repeat_count=repeat_count
    )

    with pytest.raises(
        RecoveryError, match=r"Missing block indices for 'archive.bin': 1-70$"
    ):
        check_payloads([metadata])


def test_missing_blocks_report_alternating_single_cell_grids() -> None:
    metadata, *_ = _payloads(
        "archive.bin", b"x" * 3072, dimensions=[1, 1], repeat_count=3
    )

    with pytest.raises(
        RecoveryError,
        match=r"1-3\. Scan grids 3-7 of 7 again \(every other grid in each range\)",
    ):
        check_payloads([metadata])


def test_missing_blocks_report_large_gaps_as_ranges() -> None:
    (metadata,) = _payloads("archive.bin", b"", index_bytes=16)
    record = yaml.safe_load(metadata[24:])
    count = 2**100
    symbols = 1 + count + count // 53
    grids = (symbols + 34) // 35
    record["block"]["count"] = count
    record["chunk"]["count"] = symbols
    record["file_bytes"] = count * 1024
    metadata = metadata[:24] + yaml.safe_dump(record).encode()

    with pytest.raises(
        RecoveryError, match=rf"1-{count}\. Scan grids 1-{grids} of {grids} again"
    ):
        check_payloads([metadata], index_bytes=16)


def test_rejects_conflicting_copies_of_a_data_block(tmp_path: Path) -> None:
    record = _payloads("archive.bin", b"data")

    with pytest.raises(RecoveryError, match="Conflicting data at index 1"):
        recover_payloads(record + [record[-1][:-1] + b"X"], tmp_path)


def test_recovers_shuffled_data_with_interleaved_repeats(tmp_path: Path) -> None:
    # The contiguous middle run spans more than one 64 KiB copy buffer.
    data = b"".join(bytes([i]) * 1024 for i in range(70)) + b"tail"
    metadata, first, *middle, last = _payloads("archive.bin", data)
    paths = recover_payloads(
        iter([*middle, last, middle[0], first, last, metadata]), tmp_path
    )

    assert paths == [tmp_path / "archive.bin"]
    assert paths[0].read_bytes() == data


def test_rejects_huge_unexpected_index(tmp_path: Path) -> None:
    metadata, block = _payloads("archive.bin", b"data", index_bytes=16)
    index = 2**100
    block = index.to_bytes(16, "big", signed=True) + block[16:]

    with pytest.raises(RecoveryError, match=f"Unexpected block index {index}"):
        recover_payloads([block, metadata], tmp_path, index_bytes=16)

    assert not list(tmp_path.iterdir())


def test_rejects_data_with_wrong_digest(tmp_path: Path) -> None:
    metadata, block = _payloads("archive.bin", b"data")

    with pytest.raises(RecoveryError, match="SHA-256 mismatch"):
        recover_payloads([metadata, block[:-1] + b"X"], tmp_path)


def test_check_and_recovery_report_the_same_digest_failure(tmp_path: Path) -> None:
    epub = tmp_path / "corrupt.epub"
    metadata, block = _payloads("archive.bin", b"data")
    _write_epub(epub, [[metadata, block[:-1] + b"X"]])
    output = tmp_path / "recovered"

    with pytest.raises(RecoveryError, match="corrupt.epub.*SHA-256 mismatch") as check:
        check_epub(epub)
    with pytest.raises(RecoveryError) as recover:
        recover_epub(epub, output)

    assert str(check.value) == str(recover.value)
    assert list(tmp_path.iterdir()) == [epub]


def test_rejects_data_with_wrong_length(tmp_path: Path) -> None:
    metadata, block = _payloads("archive.bin", b"data")

    with pytest.raises(RecoveryError, match="got 3 bytes, expected 4"):
        recover_payloads([metadata, block[:-1]], tmp_path)


def test_rejects_a_mismatching_metadata_digest_prefix(tmp_path: Path) -> None:
    metadata, block = _payloads("archive.bin", b"data")
    digest_prefix = bytes([metadata[8] ^ 1]) + metadata[9:16]

    with pytest.raises(RecoveryError, match="Digest prefix disagrees with metadata"):
        recover_payloads(
            [metadata[:8] + digest_prefix + metadata[16:], block], tmp_path
        )


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (b"\xff", "Invalid metadata"),
        (b"file_bytes: [", "Invalid metadata"),
        (b"file_bytes: 0\nfile_bytes: 1\n", "Duplicate metadata key"),
        (b"!!python/object:builtins.object {}", "Invalid metadata"),
    ],
)
def test_rejects_malformed_metadata(tmp_path: Path, body: bytes, message: str) -> None:
    with pytest.raises(RecoveryError, match=message):
        recover_payloads([b"\x00" * 16 + body], tmp_path)


@pytest.mark.parametrize(
    ("payload", "message"),
    [(b"\x00" * 16, "Malformed QR payload"), (b"\xff" * 17, "Negative QR block index")],
)
def test_rejects_malformed_headers(
    tmp_path: Path, payload: bytes, message: str
) -> None:
    with pytest.raises(RecoveryError, match=message):
        recover_payloads([payload], tmp_path)


@pytest.mark.parametrize(
    "name", ["../escape", "/absolute", "..\\escape", "C:escape", ".."]
)
def test_rejects_names_with_path_components(tmp_path: Path, name: str) -> None:
    output = tmp_path / "recovered"

    with pytest.raises(RecoveryError, match="Invalid archived filename"):
        recover_payloads(_payloads(name, b"data"), output)

    assert not output.exists()


def test_existing_destination_prevents_recovery(tmp_path: Path) -> None:
    existing = tmp_path / "existing.txt"
    existing.write_bytes(b"sentinel")

    with pytest.raises(FileExistsError, match="existing.txt"):
        recover_payloads(
            _payloads("new.txt", b"new") + _payloads("existing.txt", b"data"), tmp_path
        )

    assert existing.read_bytes() == b"sentinel"
    assert not (tmp_path / "new.txt").exists()


def test_cli_accepts_explicit_legacy_widths_for_raw_payloads(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    widths = {"index_bytes": 1, "document_bytes": 3}
    data = b"binary \x00\xff"
    files = []
    for i, payload in enumerate(_payloads("archive.bin", data, **widths)):
        path = tmp_path / f"{i}.bin"
        path.write_bytes(payload)
        files.append(str(path))
    output = tmp_path / "recovered"
    args = ["--payloads", *files, "--index-bytes", "1", "--document-bytes", "3"]
    main(["--check", *args])

    assert capsys.readouterr().out.splitlines() == [
        f"archive.bin\t{len(data)}\t{sha256(data).hexdigest()}",
        "Verified 1 file. Compare with the printed contents.",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["0.bin", "1.bin"]
    main(["--output-dir", str(output), *args])

    assert (output / "archive.bin").read_bytes() == data


def test_cli_decodes_multiple_symbols_in_one_scan(tmp_path: Path) -> None:
    data = b"scanned \xff\x00"
    images = []
    for payload in _payloads("archive.bin", data):
        with Image.open(BytesIO(_png(payload))) as image:
            images.append(image.convert("L"))
    width = sum(i.width for i in images)
    height = max(i.height for i in images)
    path = tmp_path / "scan.png"
    with Image.new("L", (width, height), color=255) as scan:
        left = 0
        for image in images:
            with image:
                scan.paste(image, (left, 0))
                left += image.width
        scan.save(path)
    output = tmp_path / "recovered"

    main(["--output-dir", str(output), "--scans", str(path)])

    assert (output / "archive.bin").read_bytes() == data


def test_cli_reports_a_bad_scan(tmp_path: Path) -> None:
    path = tmp_path / "no-code.png"
    with Image.new("L", (128, 128), color=255) as image:
        image.save(path)
    output = tmp_path / "recovered"

    with pytest.raises(SystemExit, match="No QR code found.*no-code.png"):
        main(["--output-dir", str(output), "--scans", str(path)])
    with pytest.raises(SystemExit, match="No QR code found.*no-code.png"):
        main(["--check", "--scans", str(path)])

    assert not output.exists()


@pytest.mark.parametrize("options", [[], ["--check", "--output-dir", "unused"]])
def test_cli_requires_exactly_one_mode(options: list[str]) -> None:
    with pytest.raises(SystemExit, match="Specify exactly one of --check"):
        main([*options, "--epub", "unused.epub"])


def _payloads(
    name: str,
    data: bytes,
    *,
    index_bytes: int = 8,
    document_bytes: int = 8,
    dimensions: list[int] | None = None,
    repeat_count: int = 0,
) -> list[bytes]:
    """Independent fixture for the existing format, including its legacy keys."""
    digest = sha256(data)
    bodies = [data[i : i + 1024] for i in range(0, len(data), 1024)]
    metadata = {
        "block": {"count": len(bodies), "size": 1024},
        "chunk": {
            "count": len(bodies) + 1 + repeat_count,
            "size": 1024 + index_bytes + document_bytes,
        },
        "dimensions": [5, 7] if dimensions is None else dimensions,
        "file_bytes": len(data),
        "file_name": name,
        "sha256": digest.hexdigest(),
        "timestamp": "2001-02-03 04:05:06",
    }
    prefix = digest.digest()[:document_bytes]
    return [
        i.to_bytes(index_bytes, "big", signed=True) + prefix + body
        for i, body in enumerate([yaml.safe_dump(metadata).encode(), *bodies])
    ]


def _png(payload: bytes) -> bytes:
    with BytesIO() as buffer:
        segno.make_qr(payload).save(buffer, kind="png", scale=4)
        return buffer.getvalue()


def test_missing_declared_chapter_prevents_partial_recovery(tmp_path: Path) -> None:
    book = tmp_path / "incomplete.epub"
    _write_epub(book, [_payloads("first", b"one")], declared=2)
    with pytest.raises(RecoveryError, match="qr-codes-1.xhtml"):
        recover_epub(book, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_late_invalid_chapter_prevents_partial_recovery(tmp_path: Path) -> None:
    book = tmp_path / "corrupt.epub"
    complete = _payloads("complete.bin", b"complete")
    corrupt = _payloads("corrupt.bin", b"corrupt")
    _write_epub(book, [complete, corrupt], malformed=True)
    output = tmp_path / "out"

    with pytest.raises(RecoveryError, match="Invalid EPUB chapter.*qr-codes-1.xhtml"):
        recover_epub(book, output)

    assert not output.exists()


def _write_epub(
    epub: Path,
    chapters: list[list[bytes]],
    *,
    declared: int | None = None,
    malformed: bool = False,
) -> None:
    with ZipFile(epub, "w") as archive:
        archive.writestr(
            "META-INF/container.xml",
            '<container><rootfiles><rootfile full-path="EPUB/content.opf"/>'
            "</rootfiles></container>",
        )
        entries = "".join(
            f'<item href="qr-codes-{i}.xhtml"/>'
            for i in range(declared or len(chapters))
        )
        archive.writestr(
            "EPUB/content.opf", f"<package><manifest>{entries}</manifest></package>"
        )
        for number, payloads in enumerate(chapters):
            tags: list[str] = []
            for index, payload in enumerate(payloads):
                image = f"codes/{number}-{index}.png"
                archive.writestr(f"EPUB/{image}", _png(payload))
                tags.append(f'<img src="{image}"/>')
            tags.append(tags[-1])
            archive.writestr(
                f"EPUB/qr-codes-{number}.xhtml",
                '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                + "".join(tags)
                + (
                    "</body>"
                    if malformed and number == len(chapters) - 1
                    else "</body></html>"
                ),
            )
        archive.writestr("EPUB/unreferenced.png", b"not an image")
