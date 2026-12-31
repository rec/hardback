import re
from pathlib import Path

from ebooklib.epub import EpubBook
from pydantic import BaseModel, Field, field_validator

from .cover import Cover, png_bytes


class Book(BaseModel, frozen=True, extra="forbid"):
    identifier: str = ""
    title: str = ""
    cover: str = ""
    language: str = "en"
    authors: list[str] = Field(default_factory=list)
    thumbnails: dict[str, str] = Field(default_factory=dict)
    thumbnail_pages: bool = False
    cover_matrix: bool = False
    stylesheet: str = ""

    @field_validator("thumbnails")
    @classmethod
    def _normalize_thumbnail_paths(cls, paths: dict[str, str]) -> dict[str, str]:
        normalized: dict[str, str] = {}
        for key, path in paths.items():
            source = str(Path(key))
            if source in normalized and normalized[source] != path:
                raise ValueError(f"Multiple thumbnails specified for {source!r}")
            normalized[source] = path
        return normalized

    def thumbnail(self, source: Path) -> Path | None:
        if (path := self.thumbnails.get(str(source))) is not None:
            return Path(path) if path else None
        if source.suffix.lower() in SUFFIXES:
            return source
        return None

    def apply(self, ebook: EpubBook, sources: list[Path], identifier: str) -> None:
        title = self.title
        if not title and sources:
            title = sources[0].name
            if len(sources) > 1:
                title += ", ..."

        ebook.set_identifier(identifier)
        ebook.set_title(title)
        ebook.set_language(self.language)

        for a in self.authors:
            ebook.add_author(a)

        cover = self.cover
        if self.cover_matrix and not cover:
            paths = [p for s in sources if (p := self.thumbnail(s)) is not None]
            if paths:
                matrix = Cover().render_matrix(paths)
                ebook.set_template(
                    "cover",
                    b'<div style="text-align: center">'
                    b'<img src="" alt="" style="max-width: 100%; max-height: 95vh;" />'
                    b"</div>",
                )
                ebook.set_cover("cover_matrix.png", png_bytes(matrix))
            return

        if not cover:
            cover = next((str(s) for s in sources if s.suffix.lower() in SUFFIXES), "")
        if not cover and not title:
            return

        path = Path(cover)
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", path.stem).strip(".") or "book"
        if cover and not self.title:
            suffix = re.sub(r"[^A-Za-z0-9._-]+", "_", path.suffix)
            ebook.set_cover(f"cover_{stem}{suffix}", path.read_bytes())
        else:
            rendered = Cover(title=title, image=cover).render()
            ebook.set_cover(f"cover_{stem}.png", png_bytes(rendered))


SUFFIXES = ".jpeg", ".jpg", ".png"
