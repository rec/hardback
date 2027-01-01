from pathlib import Path

import pytest
from pydantic import ValidationError

from hardback.data.spec import BookSpec


def test_legacy_spec_round_trip() -> None:
    data = {
        "sources": ["a.txt"],
        "book": {"authors": ["Tom"], "cover": "photo.png"},
        "progress_bar": "false",
        "options": {"epub3_pages": False},
        "qr": {"error": "Q"},
        "outfile": "",
    }
    spec = BookSpec.model_validate(data)
    assert spec.progress_bar is False
    assert spec.epub_options == data["options"]
    assert spec.qr.error_correction == "Q"
    assert spec.destination == Path("a.epub")
    assert BookSpec.model_validate_json(spec.model_dump_json(by_alias=True)) == spec


@pytest.mark.parametrize(
    ("bad", "location"),
    [
        ({"sources": "abc"}, "sources"),
        ({"book": {"typo": 1}}, "book.typo"),
        ({"qr": {"version": 41}}, "qr.version"),
        ({"dimensions": [0, 3]}, "dimensions"),
        ({"dimensions": [-1, -3]}, "dimensions"),
        ({"dimensions": [1]}, "dimensions"),
        ({"dimensions": [1, True]}, "dimensions"),
        ({"dimensions": [17, 17]}, "dimensions"),
    ],
)
def test_invalid_fields_are_identified(bad: dict[str, object], location: str) -> None:
    with pytest.raises(ValidationError, match=location):
        BookSpec.model_validate({"sources": ["file"], **bad})
