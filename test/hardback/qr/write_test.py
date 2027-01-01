from io import BytesIO

import pytest
import zxingcpp
from PIL import Image

from hardback.qr.qr import QR
from hardback.qr.write import png_bytes


def test_rendered_qr_preserves_the_index_digest_prefix_and_unpadded_block() -> None:
    qr = QR(version=3, error_correction="M", index_bytes=2, document_bytes=4)
    document = bytes(range(32))
    png = png_bytes(qr, 128, document, b"\x00\xff\x81")

    with Image.open(BytesIO(png)) as image:
        assert image.format == "PNG"
        assert image.size == (37, 37)
        symbol = zxingcpp.read_barcode(image, formats=zxingcpp.BarcodeFormat.QRCode)
    assert symbol is not None
    assert symbol.bytes == b"\x00\x80\x00\x01\x02\x03\x00\xff\x81"


@pytest.mark.parametrize(
    ("index", "document", "block", "message"),
    [
        (-1, b"01234567", b"x", "QR index -1 does not fit"),
        (128, b"01234567", b"x", "QR index 128 does not fit"),
        (1, b"0123456", b"x", "digest prefix needs 8 bytes"),
        (1, b"01234567", b"xx", "block has 2 bytes"),
    ],
)
def test_invalid_payload_refused_before_rendering(
    index: int, document: bytes, block: bytes, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        png_bytes(QR(block_size=1, index_bytes=1), index, document, block)
