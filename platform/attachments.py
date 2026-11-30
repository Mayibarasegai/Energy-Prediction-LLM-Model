"""Extract a bounded plain-text excerpt from an in-memory research attachment."""
import base64
from io import BytesIO
from pathlib import PurePath
import re
import zipfile
from xml.etree import ElementTree

EXTENSIONS = {".pdf", ".docx", ".xlsx", ".csv", ".tsv", ".txt", ".md", ".json"}
MAX_FILE = 8 * 1024**2
EXCERPT = 2300


def _check_archive(data):
    with zipfile.ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 1200 or sum(leaf.file_size for leaf in entries) > 32 * 1024**2:
            raise ValueError("文件解压后的大小超出限制。")


def extract_attachment(payload):
    name = PurePath(str(payload.get("name", "")).replace("\\", "/")).name[:180]
    suffix = PurePath(name).suffix.lower()
    if suffix not in EXTENSIONS:
        raise ValueError("文件格式暂不支持。请上传 PDF、DOCX、XLSX、CSV 或文本文件。")
    data = base64.b64decode(payload["data"], validate=True)
    if not data or len(data) > MAX_FILE:
        raise ValueError("单个文件须在 8 MB 以内。")
    clipped = False
    if suffix in {".docx", ".xlsx"}:
        _check_archive(data)
    if suffix == ".pdf":
        import fitz

        with fitz.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                raise ValueError("请先解锁 PDF。")
            clipped = len(doc) > 8
            text = "\n".join(f"[第 {i + 1} 页]\n{doc[i].get_text()}" for i in range(min(len(doc), 8))
                             if doc[i].get_text().strip())
    elif suffix == ".docx":
        with zipfile.ZipFile(BytesIO(data)) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        text = "\n".join("".join(node.text or "" for node in paragraph.iter(ns + "t"))
                         for paragraph in root.iter(ns + "p"))
    elif suffix == ".xlsx":
        from openpyxl import load_workbook

        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            clipped = len(workbook.worksheets) > 3
            parts = []
            for sheet in workbook.worksheets[:3]:
                parts.append(f"[工作表 {sheet.title}]")
                for index, row in enumerate(sheet.iter_rows(max_row=31, max_col=12, values_only=True)):
                    if index == 30:
                        clipped = clipped or any(value is not None for value in row)
                        break
                    if any(value is not None for value in row):
                        parts.append(" | ".join("" if value is None else str(value)[:250] for value in row))
            text = "\n".join(parts)
        finally:
            workbook.close()
    else:
        candidates = ("utf-16", "utf-8-sig", "gb18030") if data.startswith((b"\xff\xfe", b"\xfe\xff")) else (
            "utf-8-sig", "gb18030")
        for encoding in candidates:
            try:
                text = data.decode(encoding)
                break
            except UnicodeError:
                continue
        else:
            raise ValueError("无法识别文本编码，请另存为 UTF-8。")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text).strip()
    if not text:
        raise ValueError("没有提取到可读文字。扫描件请先转成可搜索 PDF。")
    return {"name": name, "bytes": len(data), "text": text[:EXCERPT], "truncated": clipped or len(text) > EXCERPT}
