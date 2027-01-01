from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


@contextmanager
def publication(
    target: Path, *, overwrite: bool = False
) -> Generator[Path, None, None]:
    """Publish a complete file. Concurrent creators cannot replace one another."""
    if not overwrite and (target.exists() or target.is_symlink()):
        raise FileExistsError(f"Destination already exists: {target}")
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        yield temporary
        if overwrite:
            temporary.replace(target)
        else:
            # Linking a complete file fails atomically if the name is taken.
            target.hardlink_to(temporary)
    finally:
        temporary.unlink(missing_ok=True)
