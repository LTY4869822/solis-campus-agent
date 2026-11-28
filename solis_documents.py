"""Render editable campus documents and extract text from student attachments."""

import csv
import io
import re
from pathlib import PurePath


def make_office(name, content):
    ext = PurePath(name).suffix.lower()
    output = io.BytesIO()
    if ext == ".docx":
        from docx import Document

        doc = Document()
        for line in content.splitlines():
            heading = re.match(r"^(#{1,3})\s+(.+)$", line)
            if heading:
                doc.add_heading(heading[2], level=len(heading[1]))
            elif line.startswith("- "):
                doc.add_paragraph(line[2:], style="List Bullet")
            else:
                doc.add_paragraph(line)
        doc.save(output)
    elif ext == ".xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter

        book = Workbook()
        sheet = book.active
        sheet.title = "数据"
        widths = {}
        for r, values in enumerate(csv.reader(io.StringIO(content), strict=True), 1):
            if len(values) > 100 or r > 5000:
                raise ValueError("工作表限 100 列及 5000 行")
            for c, value in enumerate(values, 1):
                cell = sheet.cell(r, c)
                if r > 1 and re.fullmatch(r"-?(?:0|[1-9]\d{0,11})(?:\.\d{1,6})?",value):
                    cell.value = float(value) if "." in value else int(value)
                else:
                    cell.value = value
                    cell.data_type = "s"
                if r == 1:
                    cell.font = Font(color="FFFFFF",bold=True)
                    cell.fill = PatternFill("solid", fgColor="315D48")
                widths[c] = max(widths.get(c, 8), min(50, len(value)*1.6+3))
        for c, width in widths.items():
            sheet.column_dimensions[get_column_letter(c)].width = width
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        book.save(output)
    else:
        return None
    return output.getvalue()


def extract(name, raw):
    ext = PurePath(name).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        pdf = PdfReader(io.BytesIO(raw))
        if pdf.is_encrypted or len(pdf.pages) > 50:
            raise ValueError("请选择未加密且不超过 50 页的文字版 PDF")
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    elif ext == ".docx":
        from workspace_files import office_text

        text = office_text(ext, raw)
    else:
        raise ValueError("附件格式不支持")
    if not text.strip():
        raise ValueError("附件没有可提取的文字，扫描件需要先做文字识别")
    if len(text.encode("utf-8"))>512*1024:
        raise ValueError("附件正文超过 512 KB，请拆分后再提交")
    return text
