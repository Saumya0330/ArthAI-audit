"""Renderers (M12 section 6.2): xlsx through openpyxl (write-only mode, so a large evidence sheet is streamed), HTML for review and PDF through WeasyPrint when it is installed.
WeasyPrint needs system libraries; without them the pure-Python xhtml2pdf is used, and ``options.html_only`` still produces HTML instead of PDF."""
from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal
from html import escape

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from app.m12.doc import Doc, Sheet, text_of

# Indian digit grouping for Excel: 12,34,567.80 (a negative number falls to the last section and is shown with the usual grouping)
BACKSLASH = chr(92)
INDIAN_FORMAT = f"[>=10000000]##{BACKSLASH},##{BACKSLASH},##{BACKSLASH},##0.00;[>=100000]##{BACKSLASH},##{BACKSLASH},##0.00;##,##0.00"
ILLEGAL = set("[]:*?/" + BACKSLASH)


class PdfUnavailable(RuntimeError):
    pass


def sheet_title(name: str, used: set[str]) -> str:
    base = "".join(ch for ch in name if ch not in ILLEGAL).strip()[:31] or "Sheet"
    title, n = base, 2
    while title.casefold() in used:
        suffix = f" ({n})"
        title, n = base[: 31 - len(suffix)] + suffix, n + 1
    used.add(title.casefold())
    return title


def to_xlsx(doc: Doc) -> bytes:
    wb = Workbook(write_only=True)
    used: set[str] = set()
    for sheet in doc.sheets:
        ws = wb.create_sheet(sheet_title(sheet.name, used))
        ws.freeze_panes = "A2"
        for i, w in enumerate(sheet.widths or [], start=1):
            ws.column_dimensions[_col(i)].width = w
        ws.oddFooter.center.text = doc.footer + (f" - {doc.draft_note}" if doc.draft_note else "")
        ws.append([_cell(ws, h, header=True) for h in sheet.headers])
        for row in sheet.rows:
            ws.append([_cell(ws, v) for v in row])
        if sheet.headers:
            ws.auto_filter.ref = f"A1:{_col(len(sheet.headers))}{max(1, len(sheet.rows) + 1)}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _col(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ws, v, header: bool = False):
    if isinstance(v, Decimal):
        c = WriteOnlyCell(ws, value=v)
        c.number_format = INDIAN_FORMAT
        return c
    if isinstance(v, (datetime, date)) and not isinstance(v, datetime):
        c = WriteOnlyCell(ws, value=v)
        c.number_format = "yyyy-mm-dd"
        return c
    if header:
        from openpyxl.styles import Font  # noqa: PLC0415

        c = WriteOnlyCell(ws, value=str(v))
        c.font = Font(bold=True)
        return c
    return v


def to_html(doc: Doc) -> str:
    parts = ["<!doctype html><html><head><meta charset='utf-8'><title>" + escape(doc.title) + "</title>",
             "<style>body{font-family:'DejaVu Sans',Arial,sans-serif;font-size:10px}h1{font-size:15px}h2{font-size:12px;margin-top:18px}table{border-collapse:collapse;width:100%}"
             "th,td{border:1px solid #999;padding:2px 4px;vertical-align:top}th{background:#eee}td.n{text-align:right}.draft{color:#b00;font-weight:bold}"
             "@page{size:A4 landscape;margin:12mm;@bottom-center{content:'" + escape(doc.footer).replace("'", "") + "'}}</style></head><body>",
             f"<h1>{escape(doc.title)}</h1>"]
    if doc.draft_note:
        parts.append(f"<p class='draft'>{escape(doc.draft_note)}</p>")
    for s in doc.sheets:
        parts.append(f"<h2>{escape(s.name)}</h2><table><thead><tr>" + "".join(f"<th>{escape(h)}</th>" for h in s.headers) + "</tr></thead><tbody>")
        for r in s.rows:
            parts.append("<tr>" + "".join(f"<td{' class=n' if isinstance(v, Decimal) else ''}>{escape(text_of(v))}</td>" for v in r) + "</tr>")
        parts.append("</tbody></table>")
    parts.append(f"<p>{escape(doc.footer)}</p></body></html>")
    return "".join(parts)


def to_pdf(doc: Doc) -> bytes:
    """WeasyPrint when it is installed (the Docker image); otherwise xhtml2pdf, which is pure Python and works on a Windows development machine."""
    try:
        from weasyprint import HTML  # noqa: PLC0415
    except Exception:  # noqa: BLE001 - not installed, or its system libraries are missing
        return _xhtml2pdf(to_html(doc))
    return HTML(string=to_html(doc)).write_pdf()


def _xhtml2pdf(html: str) -> bytes:
    try:
        from xhtml2pdf import pisa  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        raise PdfUnavailable("No PDF engine is available here (install xhtml2pdf, or WeasyPrint in the Docker image), or request options.html_only") from exc
    out = io.BytesIO()
    if pisa.CreatePDF(html, dest=out, encoding="utf-8").err:
        raise PdfUnavailable("The PDF could not be produced from the document; request options.html_only")
    return out.getvalue()


def sheet_of(name: str, headers: list[str], rows: list[list]) -> Sheet:
    return Sheet(name, headers, rows)
