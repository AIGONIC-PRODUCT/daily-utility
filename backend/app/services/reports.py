from datetime import datetime, timezone
import html
from io import BytesIO
import re
from xml.sax.saxutils import escape as xml_escape
import zipfile

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import User, WorkerProfile, WorkerServiceCategory

_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean_text(value: object) -> str:
    text = "" if value is None else str(value)
    return _XML_ILLEGAL_RE.sub("", text)


def _format_date(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _col_letter(index: int) -> str:
    """Convert 0-based column index into OOXML spreadsheet column letters (A, B, ..., AA)."""
    result = []
    idx = index + 1
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        result.append(chr(65 + rem))
    return "".join(reversed(result))


def get_user_report_records(db: Session, search: str = "") -> list[dict]:
    """Return non-sensitive report rows strictly for registered customer accounts."""
    users = db.scalars(
        select(User).where(func.lower(func.trim(User.role)) == "customer").order_by(User.created_at.desc())
    ).all()
    needle = search.strip().lower()
    records: list[dict] = []
    for user in users:
        row = {
            "id": user.id,
            "name": user.name,
            "email": user.email or "",
            "mobile": user.mobile,
            "verification_status": "Verified" if user.is_verified else "Pending Verification",
            "account_status": "Active" if user.is_active else "Inactive",
            "is_verified": bool(user.is_verified),
            "is_active": bool(user.is_active),
            "created_at": user.created_at,
        }
        if needle:
            haystack = f"{row['id']} {row['name']} {row['email']} {row['mobile']}".lower()
            if needle not in haystack:
                continue
        records.append(row)
    return records


def get_worker_report_records(db: Session, search: str = "") -> list[dict]:
    """Return non-sensitive report rows strictly for registered worker accounts."""
    pairs = db.execute(
        select(User, WorkerProfile)
        .outerjoin(WorkerProfile, WorkerProfile.user_id == User.id)
        .where(func.lower(func.trim(User.role)) == "worker")
        .order_by(User.created_at.desc())
    ).all()
    worker_ids = [user.id for user, _ in pairs]
    categories_by_worker: dict[str, list[str]] = {}
    if worker_ids:
        for wid, category in db.execute(
            select(WorkerServiceCategory.worker_id, WorkerServiceCategory.category).where(
                WorkerServiceCategory.worker_id.in_(worker_ids)
            )
        ).all():
            categories_by_worker.setdefault(wid, []).append(category)

    needle = search.strip().lower()
    records: list[dict] = []
    for user, profile in pairs:
        cats = categories_by_worker.get(user.id) or ([profile.category] if profile and profile.category else [])
        specialization = ", ".join(dict.fromkeys(cats)) if cats else "Unassigned"
        approval = profile.verification_status if profile else "Pending"
        is_avail = bool(profile.is_available) if profile else False
        row = {
            "id": user.id,
            "name": user.name,
            "email": user.email or "",
            "mobile": user.mobile,
            "service_category": specialization,
            "location": profile.location if profile else "",
            "experience_years": int(profile.experience_years) if profile else 0,
            "verification_status": "Verified" if user.is_verified else "Pending Verification",
            "approval_status": approval,
            "availability_status": "Available" if is_avail else "Offline",
            "account_status": "Active" if user.is_active else "Inactive",
            "is_verified": bool(user.is_verified),
            "is_available": is_avail,
            "is_active": bool(user.is_active),
            "created_at": user.created_at,
        }
        if needle:
            haystack = (
                f"{row['id']} {row['name']} {row['email']} {row['mobile']} {row['service_category']}"
            ).lower()
            if needle not in haystack:
                continue
        records.append(row)
    return records


def build_xlsx_report(
    title: str,
    sheet_name: str,
    headers: list[str],
    rows: list[list[str]],
    generated_at: str,
) -> BytesIO:
    """Build a valid OOXML (.xlsx) workbook with styled header row and fitted column widths."""
    safe_sheet = re.sub(r"[\[\]:*?/\\]", "", sheet_name)[:31] or "Report"
    col_widths = [len(h) for h in headers]
    for row in rows:
        for idx, cell in enumerate(row):
            if idx < len(col_widths):
                col_widths[idx] = max(col_widths[idx], len(_clean_text(cell)))
    col_widths = [min(max(w + 4, 14), 42) for w in col_widths]

    def _cell_xml(row_num: int, col_idx: int, value: object, style_id: int) -> str:
        ref = f"{_col_letter(col_idx)}{row_num}"
        text = xml_escape(_clean_text(value))
        return f'<c r="{ref}" t="inlineStr" s="{style_id}"><is><t>{text}</t></is></c>'

    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths)
    )

    sheet_rows = [
        f'<row r="1" ht="24" customHeight="1">{_cell_xml(1, 0, f"Daily Utility — {title}", 2)}</row>',
        f'<row r="2" ht="18" customHeight="1">{_cell_xml(2, 0, f"Generated: {generated_at} | Total Records: {len(rows)}", 3)}</row>',
        '<row r="3" ht="24" customHeight="1">'
        + "".join(_cell_xml(3, i, h, 1) for i, h in enumerate(headers))
        + "</row>",
    ]
    for r_offset, row in enumerate(rows, start=4):
        cells = "".join(_cell_xml(r_offset, i, row[i] if i < len(row) else "", 0) for i in range(len(headers)))
        sheet_rows.append(f'<row r="{r_offset}">{cells}</row>')

    last_ref = f"{_col_letter(max(len(headers) - 1, 0))}{max(len(rows) + 3, 3)}"
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<dimension ref="A1:{last_ref}"/>'
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="3" topLeftCell="A4" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        f"<cols>{cols_xml}</cols>"
        f"<sheetData>{''.join(sheet_rows)}</sheetData>"
        "</worksheet>"
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="4">'
        '<font><sz val="10"/><color rgb="FF263B3A"/><name val="Calibri"/></font>'
        '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
        '<font><b/><sz val="13"/><color rgb="FF064F4B"/><name val="Calibri"/></font>'
        '<font><i/><sz val="9"/><color rgb="FF4B6361"/><name val="Calibri"/></font>'
        '</fonts>'
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF087F79"/></patternFill></fill>'
        '</fills>'
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border><left style="thin"><color rgb="FFD5E6E4"/></left><right style="thin"><color rgb="FFD5E6E4"/></right><top style="thin"><color rgb="FFD5E6E4"/></top><bottom style="thin"><color rgb="FFD5E6E4"/></bottom></border>'
        '</borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="4">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" applyFont="1"/>'
        '<xf numFmtId="0" fontId="3" fillId="0" borderId="0" applyFont="1"/>'
        '</cellXfs>'
        '</styleSheet>'
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )

    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{xml_escape(safe_sheet)}" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )

    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    buffer.seek(0)
    return buffer


def build_pdf_report(
    title: str,
    headers: list[str],
    rows: list[list[str]],
    col_widths_mm: list[float],
    generated_at: str,
) -> BytesIO:
    """Build a landscape multi-page PDF report using wrapped Paragraph table cells."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    class _NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self.setFont("Helvetica", 8)
                self.setFillColor(colors.HexColor("#5B7371"))
                self.drawString(12 * mm, 8 * mm, f"Daily Utility · {title}")
                self.drawRightString(285 * mm, 8 * mm, f"Page {self._pageNumber} of {total_pages}")
                super().showPage()
            super().save()

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f"Daily Utility - {title}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.HexColor("#064F4B"),
        alignment=0,
        spaceAfter=2 * mm,
    )
    meta_style = ParagraphStyle(
        "ReportMeta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        textColor=colors.HexColor("#4B6361"),
        spaceAfter=4 * mm,
    )
    header_cell_style = ParagraphStyle(
        "ReportHeaderCell",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=10.5,
        textColor=colors.white,
        wordWrap="CJK",
    )
    data_cell_style = ParagraphStyle(
        "ReportDataCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#263B3A"),
        wordWrap="CJK",
        splitLongWords=1,
    )

    table_data: list[list[Paragraph]] = [
        [Paragraph(html.escape(h), header_cell_style) for h in headers]
    ]
    if rows:
        for row in rows:
            table_data.append(
                [Paragraph(html.escape(_clean_text(row[i] if i < len(row) else "—") or "—"), data_cell_style) for i in range(len(headers))]
            )
    else:
        empty_row = [Paragraph("No records registered.", data_cell_style)] + [Paragraph("", data_cell_style) for _ in range(len(headers) - 1)]
        table_data.append(empty_row)

    table = Table(
        table_data,
        colWidths=[w * mm for w in col_widths_mm],
        repeatRows=1,
    )
    table_style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#087F79")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBE0DD")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F2FAF8")]),
    ]
    if not rows:
        table_style.append(("SPAN", (0, 1), (-1, 1)))
    table.setStyle(TableStyle(table_style))

    story = [
        Paragraph(f"Daily Utility · {html.escape(title)}", title_style),
        Paragraph(f"Generated: {html.escape(generated_at)}   ·   Total records: {len(rows)}", meta_style),
        Spacer(1, 2 * mm),
        table,
    ]
    doc.build(story, canvasmaker=_NumberedCanvas)
    buffer.seek(0)
    return buffer


def customer_report_table(records: list[dict]) -> tuple[list[str], list[list[str]], list[float]]:
    headers = [
        "User ID",
        "Full Name",
        "Email Address",
        "Mobile Number",
        "Verification Status",
        "Account Status",
        "Registration Date",
    ]
    rows = [
        [
            r["id"],
            r["name"],
            r["email"] or "—",
            r["mobile"],
            r["verification_status"],
            r["account_status"],
            _format_date(r["created_at"]),
        ]
        for r in records
    ]
    col_widths_mm = [48, 38, 62, 34, 32, 24, 35]  # sum = 273mm (landscape A4 printable width)
    return headers, rows, col_widths_mm


def worker_report_table(records: list[dict]) -> tuple[list[str], list[list[str]], list[float]]:
    headers = [
        "Worker ID",
        "Full Name",
        "Email Address",
        "Mobile Number",
        "Service Category",
        "Verification",
        "Admin Approval",
        "Availability",
        "Registration Date",
    ]
    rows = [
        [
            r["id"],
            r["name"],
            r["email"] or "—",
            r["mobile"],
            r["service_category"],
            r["verification_status"],
            r["approval_status"],
            r["availability_status"],
            _format_date(r["created_at"]),
        ]
        for r in records
    ]
    col_widths_mm = [40, 30, 50, 29, 34, 22, 22, 18, 28]  # sum = 273mm
    return headers, rows, col_widths_mm
