from pathlib import Path

from pydantic import BaseModel, Field, StrictInt, field_validator

from ..qr.qr import QR
from ..qr.qr_table import validate_grid
from .book import Book


class BookSpec(BaseModel, frozen=True, extra="forbid", validate_by_name=True):
    """Inputs to write_book. Relative paths start at the working directory."""

    sources: list[Path] = Field(min_length=1)
    book: Book = Book()
    outfile: Path | None = None
    dimensions: list[StrictInt] = Field(
        default_factory=lambda: [5, 7], min_length=2, max_length=2
    )
    qr: QR = QR()
    epub_options: dict[str, object] = Field(default_factory=dict, alias="options")
    progress_bar: bool = True
    remove_image_files: bool = True
    qr_image_dir: Path = Path(".output")

    @field_validator("outfile", mode="before")
    @classmethod
    def empty_output(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("dimensions")
    @classmethod
    def grid(cls, value: list[int]) -> list[int]:
        validate_grid(*value)
        return value

    @property
    def columns(self) -> int:
        return self.dimensions[0]

    @property
    def rows(self) -> int:
        return self.dimensions[1]

    @property
    def destination(self) -> Path:
        return self.outfile or Path(self.sources[0].stem + ".epub")
