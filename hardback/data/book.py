import io
import re
from pathlib import Path

from attr import Factory, dataclass

from .cover import Cover, png_bytes


@dataclass(slots=True)
class Book:
    identifier: str = ""
    title: str = ""
    cover: str = ""
    language: str = "en"
    authors: list[str] = Factory(list)
    thumbnails: dict[str, str] = Factory(dict)
    thumbnail_pages: bool = False
    cover_matrix: bool = False

    def thumbnail(self, source):
        if str(source) in self.thumbnails:
            return self.thumbnails[str(source)]
        if Path(source).suffix.lower() in SUFFIXES:
            return source

    def apply(self, ebook, sources=()):
        ebook.set_identifier(self.identifier)
        ebook.set_title(self.title)
        ebook.set_language(self.language)

        for a in self.authors:
            ebook.add_author(a)

        if self.cover_matrix and not self.cover:
            paths = [path for source in sources if (path := self.thumbnail(source))]
            if paths:
                matrix = Cover().render_matrix(paths)
                ebook.set_template(
                    "cover",
                    b'<div style="text-align: center">'
                    b'<img src="" alt="" style="max-width: 100%; max-height: 95vh;" />'
                    b"</div>",
                )
                ebook.set_cover("cover_matrix.png", png_bytes(matrix))
        elif self.cover or self.title:
            # fill() derives an unset title from the first source name.
            # With only that automatic title, embed a chosen cover
            # unchanged (upstream thumbnail behaviour); an explicitly
            # set title is rendered onto the cover image (#23).
            auto_title = ""
            if sources:
                auto_title = Path(sources[0]).name
                if len(sources) > 1:
                    auto_title += ", ..."
            if self.cover and self.title == auto_title:
                with open(self.cover, "rb") as fp:
                    ebook.set_cover("cover_" + Path(self.cover).name, fp.read())
            else:
                image_path = str(self.cover) if self.cover else ""
                rendered = Cover(title=self.title, image=image_path).render()
                buffer = io.BytesIO()
                rendered.save(buffer, format="PNG")
                raw_stem = Path(image_path).stem if image_path else "book"
                stem = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_stem).strip(".") or "book"
                ebook.set_cover(f"cover_{stem}.png", buffer.getvalue())

    def fill(self, sources):
        if not self.cover and not self.cover_matrix:
            p = [str(i) for i in sources if Path(i).suffix.lower() in SUFFIXES]
            self.cover = p[0] if p else ""

        head = Path(sources[0])
        if not self.title:
            self.title = head.name
            if len(sources) > 1:
                self.title += ", ..."


SUFFIXES = ".jpeg", ".jpg", ".png"
