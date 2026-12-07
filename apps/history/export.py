"""Excel export of the history tab, in the same column layout as the on-screen table."""

import io
import json
import math

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .catalog import visible_records

MAX_EXPORT_ROWS = 10_000

# (group, header, width, number_format)
COLUMNS = (
    ("", "機型", 18, None),
    ("IC", "Rx IC", 16, None),
    ("IC", "Charger IC", 16, None),
    ("IC", "Rx 效率 (%)", 11, "0.0"),
    ("IC", "Charger 效率 (%)", 13, "0.0"),
    ("電池 / 充電", "容量 (mAh)", 11, "General"),
    ("電池 / 充電", "電壓 (V)", 9, "General"),
    ("電池 / 充電", "C-rate", 8, "General"),
    ("電池 / 充電", "電流 (A)", 9, "0.000"),
    ("電池 / 充電", "功率 (W)", 9, "0.000"),
    ("電池 / 充電", "充電時數", 11, None),
    ("線圈", "Type", 18, None),
    ("線圈", "隔磁片", 14, None),
    ("線圈", "尺寸", 14, None),
    ("線圈", "Ls (μH)", 9, "General"),
    ("線圈", "Q 值", 8, "General"),
    ("線圈", "DCR (mΩ)", 10, "General"),
    ("線圈", "線圈效率 (%)", 12, "0.0"),
    ("量測人員", "名稱", 14, None),
    ("量測人員", "ID", 38, None),
    ("附件", "圖片數", 8, "0"),
    ("附件", "文件", 30, None),
    ("", "最後更新", 17, "yyyy-mm-dd hh:mm"),
)


class ExportError(ValueError):
    pass


def efficiency(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ExportError("效率數值格式錯誤。")
    if not 0 <= value <= 100:
        raise ExportError("效率需介於 0～100。")
    return float(value)


def parse_rows(raw):
    """[{id, rxEff, chEff}, ...] in the order shown on screen; efficiencies come from the page's curve lookup."""
    try:
        rows = json.loads(raw or "")
    except ValueError:
        raise ExportError("匯出資料格式錯誤，請重新整理頁面後再試。")
    if not isinstance(rows, list):
        raise ExportError("匯出資料格式錯誤，請重新整理頁面後再試。")
    if not rows:
        raise ExportError("沒有可匯出的機型。")
    if len(rows) > MAX_EXPORT_ROWS:
        raise ExportError(f"一次最多匯出 {MAX_EXPORT_ROWS} 筆。")
    parsed = []
    for row in rows:
        if not isinstance(row, dict) or isinstance(row.get("id"), bool) or not isinstance(row.get("id"), int):
            raise ExportError("匯出資料格式錯誤，請重新整理頁面後再試。")
        parsed.append((row["id"], efficiency(row.get("rxEff")), efficiency(row.get("chEff"))))
    return parsed


def build_workbook(rows, user):
    """Records the user may not see, or deleted since the page loaded, are skipped."""
    items = {item.pk: item for item in visible_records(user).filter(pk__in=[pk for pk, _, _ in rows])}
    book = Workbook()
    sheet = book.active
    sheet.title = "歷史數據"

    header_fill = PatternFill("solid", fgColor="E2E8F0")
    bold = Font(bold=True)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Two header rows: merged groups on top, like the table on the page.
    col = 1
    while col <= len(COLUMNS):
        group = COLUMNS[col - 1][0]
        end = col
        while group and end < len(COLUMNS) and COLUMNS[end][0] == group:
            end += 1
        if group:
            sheet.cell(1, col, group)
            if end > col:
                sheet.merge_cells(start_row=1, start_column=col, end_row=1, end_column=end)
        else:
            sheet.cell(1, col, COLUMNS[col - 1][1])
            sheet.merge_cells(start_row=1, start_column=col, end_row=2, end_column=col)
        col = end + 1
    for index, (group, header, width, _) in enumerate(COLUMNS, start=1):
        if group:
            sheet.cell(2, index, header)
        sheet.column_dimensions[get_column_letter(index)].width = width
        for row in (1, 2):
            cell = sheet.cell(row, index)
            cell.font, cell.fill, cell.alignment, cell.border = bold, header_fill, center, border

    line = 3
    for pk, rx_eff, ch_eff in rows:
        item = items.get(pk)
        if item is None:
            continue
        attachments = list(item.images.all())
        documents = [file.filename or f"檔案 {file.pk}" for file in attachments if not file.is_image]
        updated = timezone.localtime(item.updated_at).replace(tzinfo=None) if item.updated_at else None
        values = (
            item.model,
            item.rx_ic.model_number if item.rx_ic else None,
            item.charger_ic.model_number if item.charger_ic else None,
            rx_eff, ch_eff,
            item.capacity_mah, item.voltage_v, item.c_rate,
            round(item.current_a, 6), round(item.power_w, 6), item.charge_time or None,
            item.coil_type or None, item.shield or None, item.size or None,
            item.ls_uh, item.q_value, item.dcr_mohm, item.coil_eff_pct,
            item.measured_by.username if item.measured_by else None,
            item.measured_by.public_id if item.measured_by else None,
            sum(1 for file in attachments if file.is_image),
            "\n".join(documents) or None,
            updated,
        )
        for index, value in enumerate(values, start=1):
            cell = sheet.cell(line, index, value)
            cell.border = border
            cell.alignment = Alignment(vertical="top", wrap_text=index == 22)
            number_format = COLUMNS[index - 1][3]
            if number_format and value is not None:
                cell.number_format = number_format
        line += 1
    if line == 3:
        raise ExportError("選取的機型已不存在，請重新整理頁面後再試。")

    sheet.freeze_panes = "B3"
    sheet.auto_filter.ref = f"A2:{get_column_letter(len(COLUMNS))}{line - 1}"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def export_filename():
    return f"歷史數據_{timezone.localtime():%Y%m%d-%H%M}.xlsx"
