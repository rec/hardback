from importlib.resources import files

from ebooklib.items import EpubItem


def make_css(name: str) -> EpubItem:
    return EpubItem(
        uid=f"style_{name}",
        file_name=f"style/{name}.css",
        media_type="text/css",
        content=files("hardback").joinpath("css").joinpath(f"{name}.css").read_bytes(),
    )
