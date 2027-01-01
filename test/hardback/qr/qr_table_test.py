from xml.etree import ElementTree

from pytest_regressions.file_regression import FileRegressionFixture

from hardback.qr.qr_table import qr_table


def test_empty_input_produces_no_tables() -> None:
    assert list(qr_table([], 1, 1)) == []


def test_caption_is_attached_to_the_table_and_leaves_room_above_images() -> None:
    (markup,) = qr_table(["data.png"], 1, 1, captions=["a&b<tag>.txt"])
    table = ElementTree.fromstring(markup)
    assert table[0].tag == "caption"
    assert table[0].text == "a&b<tag>.txt"
    assert "break-inside:avoid" in table.attrib["style"]
    assert "max-height:80.000vh" in table[1][0][0].attrib["style"]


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
