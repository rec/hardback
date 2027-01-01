from io import BytesIO

import segno

from .qr import QR


def png_bytes(qr: QR, index: int, document: bytes, block: bytes) -> bytes:
    """Render the signed index, SHA-256 prefix, and block as a byte-mode QR."""
    qr = qr.resolved()
    qr.validate_index(index)
    if len(document) < qr.document_bytes:
        raise ValueError(f"the QR digest prefix needs {qr.document_bytes} bytes")
    if len(block) > qr.block_size:
        raise ValueError(
            f"block has {len(block)} bytes, but the QR block size is "
            f"{qr.block_size} bytes"
        )
    payload = (
        index.to_bytes(qr.index_bytes, "big", signed=True)
        + document[: qr.document_bytes]
        + block
    )
    code = segno.make_qr(
        payload, version=qr.version, error=qr.error_correction, mode="byte"
    )
    with BytesIO() as output:
        code.save(output, kind="png")
        return output.getvalue()
