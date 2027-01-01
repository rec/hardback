import pytest
from pydantic import ValidationError

from hardback.qr.qr import QR
from hardback.qr.qr_table import validate_grid


def test_default_payload_size_without_mutating_the_settings() -> None:
    settings = QR()

    qr = settings.resolved()

    assert qr == QR(version=36, error_correction="H", block_size=1024)
    assert qr.chunk_size == 1040
    assert qr.max_chunk_size == 1051
    assert settings == QR()


def test_error_correction_preserves_the_specification_alias() -> None:
    qr = QR.model_validate({"error": "Q"})
    assert qr.error_correction == "Q"
    assert qr.model_dump(by_alias=True)["error"] == "Q"


@pytest.mark.parametrize(
    ("settings", "version", "error", "block_size"),
    [
        (QR(version=30, error_correction="M", block_size=200), 30, "M", 200),
        (QR(version=25, error_correction="M"), 25, "M", 981),
        (QR(version=25), 25, "H", 519),
        (QR(version=25, block_size=981), 25, "M", 981),
        (QR(block_size=981, error_correction="M"), 25, "M", 981),
        (QR(version=1, block_size=1), 1, "L", 1),
        (QR(block_size=1203), 39, "H", 1203),
        (QR(block_size=1204), 40, "H", 1204),
        (QR(block_size=1257), 40, "H", 1257),
        (QR(block_size=1258), 40, "Q", 1258),
        (QR(block_size=1647), 40, "Q", 1647),
        (QR(block_size=1648), 40, "M", 1648),
        (QR(block_size=2315), 40, "M", 2315),
        (QR(block_size=2316), 40, "L", 2316),
        (QR(block_size=2937), 40, "L", 2937),
        (QR(block_size=2937, error_correction="L"), 40, "L", 2937),
    ],
)
def test_resolving_encoding_settings(
    settings: QR, version: int, error: str, block_size: int
) -> None:
    assert settings.resolved() == QR(
        version=version, error_correction=error, block_size=block_size
    )


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"version": -1}, "version"),
        ({"version": 41}, "version"),
        ({"version": True}, "valid integer"),
        ({"error": "Z"}, "error"),
        ({"error": "H", "error_correction": "L"}, "Extra inputs"),
        ({"block_size": "512"}, "block_size"),
        ({"block_size": -1}, "block_size"),
        ({"block_size": 2938}, "payload needs 2954 bytes"),
        ({"version": 1, "error": "H"}, "16-byte header"),
        (
            {"version": 1, "error": "H", "document_bytes": 6, "index_bytes": 1},
            "7-byte header",
        ),
        ({"version": 1, "block_size": 2}, "payload needs 18 bytes"),
        ({"version": 39, "block_size": 2937}, "version 39-L holds 2809"),
        ({"document_bytes": 0}, "document_bytes"),
        ({"document_bytes": 33}, "document_bytes"),
        ({"index_bytes": 0}, "index_bytes"),
        ({"index_bytes": 2952}, "index_bytes"),
    ],
)
def test_invalid_qr_settings(settings: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        QR.model_validate(settings)


def test_source_preflight_checks_metadata_and_the_largest_signed_index() -> None:
    qr = QR(index_bytes=1)
    qr.validate_source(0, 1024)
    qr.validate_source(127, 1024)

    with pytest.raises(ValueError, match="QR index 128 does not fit"):
        qr.validate_source(128, 1024)
    with pytest.raises(ValueError, match="metadata needs 1025 bytes"):
        qr.validate_source(0, 1025)


@pytest.mark.parametrize("dimensions", [(0, 5), (5, -1), (17, 16)])
def test_grid_validation_rejects_empty_negative_and_oversize_grids(
    dimensions: tuple[int, int],
) -> None:
    with pytest.raises(ValueError, match="QR"):
        validate_grid(*dimensions)
