"""Read-only browser views and local Explorer copies of stored project files."""

import html
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

from bs4 import BeautifulSoup
from flask import Response, send_file

import storage

TEXT = {
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".css",
    ".yaml",
    ".yml",
    ".xml",
    ".svg",
    ".log",
    ".c",
    ".cpp",
    ".java",
    ".toml",
    ".sql",
}
MEDIA = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
}
OFFICE = {".docx", ".pptx", ".xlsx"}


def text_body(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("gb18030", errors="replace")


def office_text(ext, raw):
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        budget = 8_000_000

        def read_part(name):
            nonlocal budget
            size = archive.getinfo(name).file_size
            if size > budget:
                raise ValueError("文档太大，请下载原件查看")
            budget -= size
            with archive.open(name) as file:
                return ElementTree.fromstring(file.read())

        def parts(pattern):
            names = [n for n in archive.namelist() if re.fullmatch(pattern, n)]
            return sorted(names, key=lambda n: int(re.search(r"(\d+)\.xml$", n)[1]))[
                :60
            ]

        if ext == ".xlsx":
            strings = []
            if "xl/sharedStrings.xml" in archive.namelist():
                strings = [
                    "".join(el.itertext())
                    for el in read_part("xl/sharedStrings.xml").findall("{*}si")
                ]
            rows = []
            for i, name in enumerate(parts(r"xl/worksheets/sheet\d+\.xml"), 1):
                rows.append(f"工作表 {i}")
                for row in read_part(name).iterfind(".//{*}row"):
                    cells = []
                    for cell in row.findall("{*}c"):
                        value = cell.findtext("{*}v", "")
                        if (
                            cell.get("t") == "s"
                            and value.isdigit()
                            and int(value) < len(strings)
                        ):
                            value = strings[int(value)]
                        if cell.get("t") == "inlineStr":
                            value = "".join(
                                t.text or "" for t in cell.iterfind(".//{*}t")
                            )
                        cells.append((cell.get("r") or "") + "  " + value)
                    rows.append("    ".join(cells))
                    if len(rows) >= 1200:
                        return "\n".join(rows) + "\n…"
            return "\n".join(rows)
        names = (
            ["word/document.xml"]
            if ext == ".docx"
            else parts(r"ppt/slides/slide\d+\.xml")
        )
        sections = []
        for i, name in enumerate(names, 1):
            paragraphs = [
                "".join(t.text or "" for t in p.iterfind(".//{*}t"))
                for p in read_part(name).iterfind(".//{*}p")
            ]
            if ext == ".pptx":
                paragraphs.insert(0, f"第 {i} 页")
            sections.append("\n".join(paragraphs))
        return "\n\n".join(sections)


def preview(item):
    name, raw = item["name"], item["body"]
    ext = Path(name).suffix.lower()
    if ext in MEDIA or ext == ".pdf":
        response = send_file(
            BytesIO(raw),
            download_name=name,
            mimetype=MEDIA.get(ext, "application/pdf"),
            conditional=True,
        )
        response.headers["Content-Security-Policy"] = (
            "object-src 'self'; frame-ancestors 'self'"
            if ext == ".pdf"
            else "default-src 'none'; frame-ancestors 'self'"
        )
        return response
    esc = html.escape
    if ext in {".html", ".htm"} and len(raw) <= 1_000_000:
        soup = BeautifulSoup(text_body(raw), "html.parser")
        for tag in soup(
            [
                "script",
                "iframe",
                "frame",
                "frameset",
                "object",
                "embed",
                "base",
                "meta",
                "link",
                "form",
                "svg",
                "math",
                "template",
            ]
        ):
            tag.decompose()
        for tag in soup.find_all(True):
            for attr in list(tag.attrs):
                if attr not in {
                    "class",
                    "id",
                    "style",
                    "title",
                    "alt",
                    "lang",
                    "dir",
                    "width",
                    "height",
                    "colspan",
                    "rowspan",
                }:
                    if not (
                        attr == "src"
                        and tag.name == "img"
                        and re.match(
                            r"data:image/(png|jpeg|gif|webp);base64,",
                            str(tag[attr]),
                            re.I,
                        )
                    ):
                        del tag[attr]
        response = Response(str(soup), mimetype="text/html")
        response.headers["Content-Security-Policy"] = (
            "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
        )
        return response
    if ext in TEXT or ext in {".html", ".htm"}:
        document = text_body(raw[:300000])
        if len(raw) > 300000:
            document += "\n…（节选）"
    elif ext in OFFICE:
        try:
            document = office_text(ext, raw)[:250000] or "未提取到可预览的文字。"
        except (
            ValueError,
            KeyError,
            zipfile.BadZipFile,
            ElementTree.ParseError,
            RuntimeError,
        ):
            document = "无法提取文档内容，请下载原文件查看。"
    else:
        document = "此格式请下载后使用对应应用打开。"
    url = "/api/files/" + item["id"]
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(name)}</title><style>body{{margin:0;background:#f7faf6;color:#23372b;font:15px/1.8 system-ui,sans-serif}}main{{max-width:58rem;margin:auto;padding:clamp(15px,4vw,42px)}}header{{display:flex;align-items:baseline;justify-content:space-between;gap:12px;border-bottom:1px solid #d6e1d7;padding-bottom:10px}}h1{{font:600 16px system-ui;overflow-wrap:anywhere}}a{{color:#486343;white-space:nowrap}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}}</style><main><header><h1>{esc(name)}</h1><a href="{url}" download>下载原件</a></header><pre>{esc(document)}</pre></main></html>"""
    response = Response(page, mimetype="text/html")
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'self'"
    )
    return response


def reveal(item):
    safe = (
        re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", item["name"])
        .strip(" .")[:140]
        .strip(" .")
        or "文件"
    )
    if re.match(r"^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", safe, re.I):
        safe = "_" + safe
    folder = storage.DATA / "产物" / item["workspace"] / item["id"]
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / safe
    if not dest.exists():
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as pending:
            tmp = Path(pending.name)
            try:
                pending.write(item["body"])
            except OSError:
                pending.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            os.link(tmp, dest)
        except FileExistsError:
            pass
        finally:
            tmp.unlink(missing_ok=True)
    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", "/select,", str(dest)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(dest)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])
    return str(dest)
