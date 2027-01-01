from collections.abc import Iterable, Iterator
from html import escape
from itertools import islice


def validate_grid(columns: int, rows: int) -> None:
    if type(columns) is not int or type(rows) is not int or columns < 1 or rows < 1:
        raise ValueError("QR columns and rows must be positive integers")
    if columns * rows > MAX_GRID_CELLS:
        raise ValueError(f"a QR grid can hold at most {MAX_GRID_CELLS} cells")


def qr_table(
    files: Iterable[str],
    columns: int,
    rows: int,
    *,
    captions: Iterable[str] = (),
) -> Iterator[str]:
    validate_grid(columns, rows)
    capacity = columns * rows
    files = iter(files)
    labels = iter(captions)
    width = round(100 / columns, 2)
    table_style = (
        "width:100%; table-layout:fixed; border-collapse:collapse; "
        "page-break-inside:avoid; break-inside:avoid;"
    )
    page_break = ""

    while page := list(islice(files, capacity)):
        lines = [f'<table class="qr-page" style="{table_style}{page_break}">']
        caption = next(labels, None)
        height = (90 if caption is None else 80) / rows
        image_style = (
            f"display:block; width:100%; height:auto; max-height:{height:.3f}vh; "
            "object-fit:contain; margin:auto;"
        )
        if caption is not None:
            lines.append(
                '  <caption style="caption-side:top; font-size:small; '
                "word-wrap:break-word; overflow-wrap:anywhere; "
                'page-break-after:avoid; break-after:avoid;">'
                f"{escape(caption)}</caption>"
            )
        for start in range(0, len(page), columns):
            lines.append('  <tr style="page-break-inside:avoid; break-inside:avoid;">')
            cell_style = "padding:0;" if start else f"padding:0; width:{width}%;"
            for column in range(columns):
                i = start + column
                entry = ""
                if i < len(page):
                    src = escape(page[i], quote=True)
                    entry = f'<img src="{src}" alt="" style="{image_style}"/>'
                lines.append(f'    <td style="{cell_style}">{entry}</td>')
            lines.append("  </tr>")
        lines.append("</table>")
        yield "\n".join(lines)
        page_break = " page-break-before:always; break-before:page;"


MAX_GRID_CELLS = 256
