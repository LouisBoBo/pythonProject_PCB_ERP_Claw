"""Markdown → PDF（保留表格与图片，中文可排版）。

优先 WeasyPrint；失败时回退 PyMuPDF Story。
远程图片会尽量内嵌为 data URI，避免 PDF 缺图。
"""

from __future__ import annotations

import base64
import mimetypes
import re
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse
from urllib.request import Request, urlopen

_IMG_RE = re.compile(
    r'(<img\b[^>]*\bsrc=["\'])([^"\']+)(["\'][^>]*>)',
    re.I,
)

_CSS = """
@page {
  size: A4;
  margin: 18mm 14mm 18mm 14mm;
}
html, body {
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei",
               "Noto Sans CJK SC", "Source Han Sans SC", "Songti SC",
               "STSong", sans-serif;
  font-size: 10.5pt;
  line-height: 1.55;
  color: #1a1a1a;
}
h1 { font-size: 20pt; margin: 0 0 12pt; border-bottom: 1.5px solid #333; padding-bottom: 6pt; }
h2 { font-size: 14pt; margin: 18pt 0 8pt; color: #111; }
h3 { font-size: 12pt; margin: 14pt 0 6pt; color: #222; }
p, li { margin: 4pt 0; }
blockquote {
  margin: 8pt 0;
  padding: 6pt 10pt;
  border-left: 3px solid #4a7;
  background: #f7faf7;
  color: #333;
}
table {
  border-collapse: collapse;
  width: 100%;
  margin: 8pt 0 12pt;
  font-size: 9pt;
  page-break-inside: auto;
}
thead { display: table-header-group; }
tr { page-break-inside: avoid; page-break-after: auto; }
th, td {
  border: 1px solid #555;
  padding: 4pt 6pt;
  vertical-align: top;
  word-break: break-word;
}
th {
  background: #eef2f6;
  font-weight: 600;
  text-align: left;
}
img {
  max-width: 100%;
  height: auto;
  display: block;
  margin: 10pt auto;
  page-break-inside: avoid;
}
code, pre {
  font-family: "SF Mono", Menlo, Consolas, monospace;
  font-size: 8.5pt;
}
hr { border: none; border-top: 1px solid #ccc; margin: 14pt 0; }
strong { font-weight: 600; }
"""


def _strip_download_cta(md: str) -> str:
    """PDF 正文去掉下载询问（元信息，非报告内容）。"""
    s = md or ""
    m = re.search(r"\n---\s*\n+\s*是否需要将此报告下载", s)
    if m:
        return s[: m.start()].rstrip()
    m = re.search(r"\n是否需要将此报告下载[^\n]*\s*$", s)
    if m:
        return s[: m.start()].rstrip()
    return s.rstrip()


def markdown_to_html(markdown_text: str) -> str:
    """GFM 风格 Markdown → HTML 片段（含表格）。"""
    from markdown_it import MarkdownIt

    md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable(
        ["table", "strikethrough"]
    )
    body = md.render(_strip_download_cta(markdown_text) or "")
    return (
        "<!DOCTYPE html>\n<html lang=\"zh-CN\"><head>"
        '<meta charset="utf-8"/>'
        f"<style>{_CSS}</style>"
        "</head><body>\n"
        f"{body}\n"
        "</body></html>"
    )


def _guess_mime(url: str, data: bytes) -> str:
    mime, _ = mimetypes.guess_type(urlparse(url).path)
    if mime and mime.startswith("image/"):
        return mime
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:2] == b"\xff\xd8":
        return "image/jpeg"
    if data[:4] == b"GIF8":
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


def _fetch_image_data_uri(url: str, timeout: float = 12.0) -> Optional[str]:
    if url.startswith("data:"):
        return url
    if url.startswith("file://"):
        path = Path(url[7:])
        if path.is_file():
            data = path.read_bytes()
            mime = _guess_mime(str(path), data)
            b64 = base64.b64encode(data).decode("ascii")
            return f"data:{mime};base64,{b64}"
        return None
    if not (url.startswith("http://") or url.startswith("https://")):
        # 相对路径：相对 cwd 尝试
        path = Path(url)
        if path.is_file():
            data = path.read_bytes()
            mime = _guess_mime(str(path), data)
            b64 = base64.b64encode(data).decode("ascii")
            return f"data:{mime};base64,{b64}"
        return None
    try:
        req = Request(
            url,
            headers={"User-Agent": "PCB-ERP-ReportPDF/1.0"},
            method="GET",
        )
        with urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            if not data or len(data) > 15 * 1024 * 1024:
                return None
            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
            mime = ctype if ctype.startswith("image/") else _guess_mime(url, data)
            b64 = base64.b64encode(data).decode("ascii")
            return f"data:{mime};base64,{b64}"
    except Exception:
        return None


def embed_images_in_html(html: str) -> str:
    """把 <img src> 尽量换成 data URI，保证 PDF 内嵌图表。"""

    def _repl(m: re.Match[str]) -> str:
        prefix, src, suffix = m.group(1), m.group(2), m.group(3)
        uri = _fetch_image_data_uri(src.strip())
        if not uri:
            # 保留原 URL，WeasyPrint 仍可能自行拉取
            return m.group(0)
        return f"{prefix}{uri}{suffix}"

    return _IMG_RE.sub(_repl, html)


def _write_pdf_weasyprint(html: str, pdf_path: Path) -> None:
    from weasyprint import HTML

    HTML(string=html, base_url=str(Path.cwd())).write_pdf(str(pdf_path))


def _write_pdf_pymupdf(html: str, pdf_path: Path) -> None:
    """WeasyPrint 不可用时的回退（表格支持弱于 WeasyPrint，但保底出 PDF）。"""
    import fitz  # PyMuPDF

    # Story API（较新版本）
    if hasattr(fitz, "Story"):
        story = fitz.Story(html)
        writer = fitz.DocumentWriter(str(pdf_path))
        mediabox = fitz.paper_rect("a4")
        where = mediabox + (36, 36, -36, -36)
        more = True
        while more:
            device = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(device)
            writer.end_page()
        writer.close()
        return

    # 更老的回退：纯文本页（尽量不走到这里）
    doc = fitz.open()
    page = doc.new_page()
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text).strip()
    page.insert_text((40, 50), text[:5000], fontsize=10)
    doc.save(str(pdf_path))
    doc.close()


def markdown_to_pdf(
    markdown_text: str,
    pdf_path: str | Path,
    *,
    embed_images: bool = True,
) -> Path:
    """
    将 Markdown 报告写成 PDF。

    - 表格：GFM pipe table → HTML <table>
    - 图片：默认内嵌 data URI（失败则保留原链接由引擎拉取）
    - 中文：系统 CJK 字体栈
    """
    out = Path(pdf_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    html = markdown_to_html(markdown_text)
    if embed_images:
        html = embed_images_in_html(html)

    errors: list[str] = []
    try:
        _write_pdf_weasyprint(html, out)
        if out.is_file() and out.stat().st_size > 0:
            return out
        errors.append("weasyprint produced empty file")
    except Exception as e:
        errors.append(f"weasyprint: {e}")

    try:
        _write_pdf_pymupdf(html, out)
        if out.is_file() and out.stat().st_size > 0:
            return out
        errors.append("pymupdf produced empty file")
    except Exception as e:
        errors.append(f"pymupdf: {e}")

    raise RuntimeError("Markdown→PDF 失败: " + " | ".join(errors))


def markdown_file_to_pdf(md_path: str | Path, pdf_path: str | Path | None = None) -> Path:
    """从 .md 文件生成同目录 .pdf（或指定路径）。"""
    src = Path(md_path)
    text = src.read_text(encoding="utf-8")
    dest = Path(pdf_path) if pdf_path else src.with_suffix(".pdf")
    return markdown_to_pdf(text, dest)
