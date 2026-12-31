from importlib.resources import files
from pathlib import Path

from ebooklib.items import EpubItem


def make_css(name: str, path: str | Path = "") -> EpubItem:
    source = Path(path) if path else files("hardback").joinpath("css", f"{name}.css")
    return EpubItem(
        uid=f"style_{name}",
        file_name=f"style/{name}.css",
        media_type="text/css",
        content=source.read_bytes(),
    )
