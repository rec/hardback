"""Write a Hardback EPUB from files and JSON or YAML specifications."""

import json
import sys
from pathlib import Path
from typing import Annotated
from zipfile import BadZipFile

import tyro
import yaml
from pydantic import BaseModel, Field
from tyro.conf import Positional, UseAppendAction

from .book.hardback import estimate, write_book
from .data.spec import BookSpec
from .util.files import require_file


class WriteCommand(BaseModel, frozen=True):
    """Archive files as printable QR codes in an EPUB."""

    files: Annotated[list[Path], Positional] = Field(default_factory=list)
    """Source files or specifications (.json, .yaml or .yml)."""

    source: Annotated[list[Path], UseAppendAction] = Field(default_factory=list)
    """Archive this file literally, even if it is JSON or YAML. Repeatable."""

    output: Path | None = None
    """Destination EPUB. Defaults to the first source stem plus .epub."""

    overwrite: bool = False
    """Allow replacement of an existing output, never an input."""

    estimate: bool = False
    """Only count QR symbols and grids. Do not write an EPUB."""


def main(args: list[str] | None = None) -> None:
    command = tyro.cli(WriteCommand, args=args)
    try:
        spec = _load(command)
        if command.estimate:
            symbols, grids = estimate(spec)
            print(
                f"{symbols:,} QR symbols in {grids:,} grids excluding text and covers"
            )
        else:
            print(write_book(spec, overwrite=command.overwrite))
    except (OSError, ValueError, BadZipFile, yaml.YAMLError) as exc:
        sys.exit(str(exc))


def _load(command: WriteCommand) -> BookSpec:
    settings: dict[str, object] = {}
    specs = []
    positional = []
    for path in command.files:
        suffix = path.suffix.lower()
        if suffix not in (".json", ".yml", ".yaml"):
            positional.append(path)
            continue
        require_file(path)
        specs.append(path)
        with path.open(encoding="utf-8") as stream:
            data = json.load(stream) if suffix == ".json" else yaml.safe_load(stream)
        if not isinstance(data, dict) or not data:
            raise ValueError(
                f"{path}: expected a nonempty spec, use --source to archive it"
            )
        for key, value in data.items():
            previous = settings.get(key)
            if (
                key in ("book", "qr")
                and isinstance(previous, dict)
                and isinstance(value, dict)
            ):
                value = {**previous, **value}
            settings[key] = value

    if command.output is not None:
        settings["outfile"] = command.output
    sources = settings.get("sources", [])
    if isinstance(sources, list):
        settings["sources"] = [*sources, *positional, *command.source]
    spec = BookSpec.model_validate(settings)
    if spec.destination.exists() and any(spec.destination.samefile(p) for p in specs):
        raise ValueError(f"Destination is a specification: {spec.destination}")
    return spec


if __name__ == "__main__":
    main()
