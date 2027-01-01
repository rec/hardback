from pytest_regressions.file_regression import FileRegressionFixture

from hardback.qr.qr_table import qr_table


def test_empty_input_produces_no_tables() -> None:
    assert list(qr_table([], 1, 1)) == []


def test_partial_table_has_an_empty_cell(
    file_regression: FileRegressionFixture,
) -> None:
    files = (f"x/{i}.png" for i in range(5))
    file_regression.check("\n".join(qr_table(files, 2, 3)) + "\n", extension=".html")


def test_full_tables_continue_in_input_order(
    file_regression: FileRegressionFixture,
) -> None:
    files = (f"x/{i}.png" for i in range(12))
    file_regression.check("\n".join(qr_table(files, 2, 3)) + "\n", extension=".html")
