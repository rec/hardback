from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_VERSION = 40
MAX_INDEX_BYTES = 2951  # Version 40-L, with one digest byte and one data byte.
DEFAULT_VERSION = 36
DEFAULT_ERROR_CORRECTION = "H"
DEFAULT_BLOCK_SIZE = 1024
ERROR_CORRECTIONS = "LMQH"


class QR(BaseModel, frozen=True):
    version: int = Field(default=0, ge=0, le=MAX_VERSION)
    error_correction: str = Field(
        default="",
        pattern=r"^[LMQH]?$",
        validation_alias="error",
        serialization_alias="error",
    )
    block_size: int = Field(default=0, ge=0)
    document_bytes: int = Field(default=8, ge=1, le=32)
    index_bytes: int = Field(default=8, ge=1, le=MAX_INDEX_BYTES)

    def resolved(self) -> QR:
        """Return settings with a concrete version, correction level, and size."""
        if self.version and self.error_correction and self.block_size:
            return self
        version, error_correction, block_size = self._encoding()
        return QR(
            version=version,
            error_correction=error_correction,
            block_size=block_size,
            document_bytes=self.document_bytes,
            index_bytes=self.index_bytes,
        )

    @property
    def chunk_size(self) -> int:
        return self.resolved().block_size + self.index_bytes + self.document_bytes

    @property
    def max_chunk_size(self) -> int:
        version, error_correction, _ = self._encoding()
        return _capacity(version, error_correction)

    def validate_source(self, block_count: int, metadata_size: int) -> None:
        self.validate_index(block_count)
        if metadata_size < 0:
            raise ValueError("metadata size must be nonnegative")
        if metadata_size > (block_size := self.resolved().block_size):
            raise ValueError(
                f"metadata needs {metadata_size} bytes, but the QR block size "
                f"is {block_size} bytes"
            )

    def validate_index(self, index: int) -> None:
        if index < 0 or index.bit_length() >= 8 * self.index_bytes:
            raise ValueError(
                f"QR index {index} does not fit in {self.index_bytes} signed bytes"
            )

    @model_validator(mode="after")
    def _validate_encoding(self) -> QR:
        self._encoding()
        return self

    def _encoding(self) -> tuple[int, str, int]:
        version = self.version
        error = self.error_correction
        block_size = self.block_size
        header_size = self.index_bytes + self.document_bytes

        if not (version or error or block_size):
            version = DEFAULT_VERSION
            error = DEFAULT_ERROR_CORRECTION
            block_size = DEFAULT_BLOCK_SIZE

        if not block_size:
            version = version or DEFAULT_VERSION
            error = error or DEFAULT_ERROR_CORRECTION
            capacity = _capacity(version, error)
            block_size = capacity - header_size
            if block_size <= 0:
                raise ValueError(
                    f"QR version {version}-{error} holds {capacity} bytes, "
                    f"but a {header_size}-byte header needs room for data"
                )

        chunk_size = header_size + block_size
        if not version:
            preferred_error = error or DEFAULT_ERROR_CORRECTION
            for candidate in range(1, MAX_VERSION + 1):
                if chunk_size <= _capacity(candidate, preferred_error):
                    return candidate, preferred_error, block_size
            version = MAX_VERSION

        if not error:
            error = next(
                (
                    e
                    for e in reversed(ERROR_CORRECTIONS)
                    if chunk_size <= _capacity(version, e)
                ),
                "L",
            )

        capacity = _capacity(version, error)
        if chunk_size > capacity:
            raise ValueError(
                f"QR payload needs {chunk_size} bytes, "
                f"but version {version}-{error} holds {capacity}"
            )
        return version, error, block_size

    model_config = ConfigDict(extra="forbid", strict=True, validate_by_name=True)


def _capacity(version: int, error_correction: str) -> int:
    return BYTE_CAPACITIES[version - 1][ERROR_CORRECTIONS.index(error_correction)]


# Byte-mode capacities for versions 1 to 40, in L, M, Q, H order.
# https://www.qrcode.com/en/about/version.html
BYTE_CAPACITIES = (
    (17, 14, 11, 7),
    (32, 26, 20, 14),
    (53, 42, 32, 24),
    (78, 62, 46, 34),
    (106, 84, 60, 44),
    (134, 106, 74, 58),
    (154, 122, 86, 64),
    (192, 152, 108, 84),
    (230, 180, 130, 98),
    (271, 213, 151, 119),
    (321, 251, 177, 137),
    (367, 287, 203, 155),
    (425, 331, 241, 177),
    (458, 362, 258, 194),
    (520, 412, 292, 220),
    (586, 450, 322, 250),
    (644, 504, 364, 280),
    (718, 560, 394, 310),
    (792, 624, 442, 338),
    (858, 666, 482, 382),
    (929, 711, 509, 403),
    (1003, 779, 565, 439),
    (1091, 857, 611, 461),
    (1171, 911, 661, 511),
    (1273, 997, 715, 535),
    (1367, 1059, 751, 593),
    (1465, 1125, 805, 625),
    (1528, 1190, 868, 658),
    (1628, 1264, 908, 698),
    (1732, 1370, 982, 742),
    (1840, 1452, 1030, 790),
    (1952, 1538, 1112, 842),
    (2068, 1628, 1168, 898),
    (2188, 1722, 1228, 958),
    (2303, 1809, 1283, 983),
    (2431, 1911, 1351, 1051),
    (2563, 1989, 1423, 1093),
    (2699, 2099, 1499, 1139),
    (2809, 2213, 1579, 1219),
    (2953, 2331, 1663, 1273),
)
