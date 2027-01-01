from importlib.metadata import Distribution
from sysconfig import get_path


def test_installed_distribution_contains_stylesheets() -> None:
    installed = list(Distribution.discover(name="hardback", path=[get_path("purelib")]))
    assert len(installed) == 1
    files = installed[0].files
    assert files is not None

    installed_files = {p.as_posix(): p for p in files}
    for path in ("hardback/css/default.css", "hardback/css/nav.css"):
        assert installed_files[path].read_text().strip()
    assert all(p.name != "shakespeare.txt" for p in files)
