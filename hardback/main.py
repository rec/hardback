import json
import pathlib

import yaml

from .book import cursor, hardback, sections
from .data import dataclass, serialize

_DATA_SUFFIXES = ".json", ".yml", ".yaml"
NEW_CHAPTERS = False


def _load_spec(path):
    with open(path, encoding="utf-8") as fp:
        data = json.load(fp) if path.suffix.lower() == ".json" else yaml.safe_load(fp)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"Spec file {path} must contain a mapping")
    return data


def main(files):
    desc = dataclass.Hardback()
    cli_sources = []
    for f in files:
        path = pathlib.Path(f)
        if path.suffix.lower() in _DATA_SUFFIXES:
            serialize.unserialize(_load_spec(path), desc)
        else:
            cli_sources.append(str(f))
    desc.sources.extend(cli_sources)

    hb = hardback.Hardback(desc)

    print(yaml.safe_dump(serialize.serialize(hb.desc)))

    for hc in cursor.HardbackCursor(hb):
        if desc.book.thumbnail_pages and (path := desc.book.thumbnail(hc.source)):
            thumb_page = sections.thumbnail(hc, path)
            hb.add_items(thumb_page)
            hb.book.toc.append(thumb_page)
        meta_page = sections.metadata(hc)
        qr_page = sections.qr(hc)
        hb.add_items(meta_page, qr_page)
        hb.book.toc.append(sections.toc_entry(hc, meta_page, qr_page))

    hb.write()


if __name__ == "__main__":
    import sys

    main(sys.argv[1:])
