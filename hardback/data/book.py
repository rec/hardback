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

        if self.cover:
            with open(self.cover, "rb") as fp:
                filename = "cover_" + Path(self.cover).name
                ebook.set_cover(filename, fp.read())
        elif self.cover_matrix:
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

    def fill(self, sources):
        if not self.cover and not self.cover_matrix:
            p = [i for i in sources if Path(i).suffix in SUFFIXES]
            self.cover = p and p[0]

        head = Path(sources[0])
        if not self.title:
            self.title = head.name
            if len(sources) > 1:
                self.title += ", ..."


SUFFIXES = ".jpeg", ".jpg", ".png"
