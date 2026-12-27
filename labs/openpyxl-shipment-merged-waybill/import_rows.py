"""Prepare an explicitly approved XLSX shipment template; no booking side effects."""
from dataclasses import dataclass
from io import BytesIO
from typing import BinaryIO, Mapping

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

HEADER = ("运单号", "发货明细号", "件数")
MAX_LINES = 1000


@dataclass(frozen=True)
class Line:
    tracking: str
    shipment_line: str
    units: int


def text_id(cell) -> str:
    value = cell.value
    if (cell.data_type != "s" or not isinstance(value, str)
            or not value or value.strip() != value):
        raise ValueError(f"{cell.coordinate}: 编号必须为非空文本，无首尾空白")
    return value


def check_followers(payload: bytes, anchors: Mapping[int, int]) -> None:
    # Normal mode replaces lower cells with MergedCell, losing their original values.
    if not anchors:
        return
    book = load_workbook(BytesIO(payload), read_only=True, data_only=False)
    try:
        sheet = book["发货明细"]
        followers = {row for row, anchor in anchors.items() if row != anchor}
        cells = sheet.iter_rows(min_row=2, max_row=max(anchors), min_col=1, max_col=1)
        for row, (cell,) in enumerate(cells, 2):
            if row in followers:
                if cell.value is not None:
                    raise ValueError(f"A{row}: 合并运单非首格必须为空")
                followers.remove(row)
        if followers:
            raise ValueError("未读完合并运单范围")
    finally:
        book.close()


def prepare_xlsx(source: BinaryIO, expected: Mapping[str, Line]) -> tuple[Line, ...]:
    """Return rows only after the complete sheet matches an independent roster."""
    source.seek(0)
    payload = source.read()
    workbook = load_workbook(BytesIO(payload), read_only=False, data_only=False)
    try:
        ws = workbook["发货明细"]
        if ws.sheet_state != "visible":
            raise ValueError("发货明细必须是可见页")
        if not 2 <= ws.max_row <= MAX_LINES + 1 or ws.max_column != len(HEADER):
            raise ValueError("不是本例批准的三列小表")
        if tuple(cell.value for cell in ws[1]) != HEADER:
            raise ValueError("发货明细表头不匹配")

        # Manual review covers the header and every detail, including merged followers.
        if ws.sheet_format.zeroHeight:
            raise ValueError("发货明细默认隐藏行")
        for row in range(1, ws.max_row + 1):
            dim = ws.row_dimensions.get(row)
            if dim is not None and dim.hidden:
                raise ValueError(f"第 {row} 行隐藏")
        # A group is stored under its first column only.
        for dim in ws.column_dimensions.values():
            if dim.hidden and dim.min <= len(HEADER) and dim.max >= 1:
                span = f"{get_column_letter(dim.min)}:{get_column_letter(dim.max)}"
                raise ValueError(f"发货明细包含隐藏列 {span}")

        # This approval template permits filter arrows, but no saved filter columns.
        # A client may apply the selection later even when all row flags are clear.
        if ws.sheet_properties.filterMode:
            raise ValueError("发货明细仍在筛选模式")
        if ws.auto_filter.filterColumn:
            raise ValueError("请清除工作表筛选条件并复核全部明细")
        for table in ws.tables.values():
            if table.autoFilter is not None and table.autoFilter.filterColumn:
                raise ValueError("请清除表格筛选条件并复核全部明细")

        anchors = {}
        for span in ws.merged_cells.ranges:
            if not (span.min_col == span.max_col == 1
                    and 2 <= span.min_row < span.max_row <= ws.max_row):
                raise ValueError(f"{span.coord}: 仅允许运单列数据区的纵向合并")
            for row in range(span.min_row, span.max_row + 1):
                if row in anchors:
                    raise ValueError(f"{span.coord}: 运单合并范围重叠")
                anchors[row] = span.min_row

        check_followers(payload, anchors)
        for anchor in set(anchors.values()):
            text_id(ws.cell(anchor, 1))

        rows = {}
        for row in range(2, ws.max_row + 1):
            tracking = text_id(ws.cell(anchors.get(row, row), 1))
            line_cell = ws.cell(row, 2)
            line_id = text_id(line_cell)
            units = ws.cell(row, 3).value
            if type(units) is not int or units <= 0:
                raise ValueError(f"C{row}: 件数必须是正整数")
            if line_id in rows:
                raise ValueError(f"{line_cell.coordinate}: 发货明细号重复")
            rows[line_id] = Line(tracking, line_id, units)
        if rows != expected:
            raise ValueError("与已批准出库清单不符；不能登记此工作簿")
        return tuple(rows.values())
    finally:
        workbook.close()
