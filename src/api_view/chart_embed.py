"""通用图表嵌入：把本轮工具产出的图补进最终助手正文。

根因：模型常调用 generate_visualization 却不把 URL 写进报告。
策略与业务场景无关——凡本轮工具结果里有图、正文未引用，一律补上。
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Sequence

# 仅当服务端显式插入此标记时，前端才画 SVG 折线兜底（禁止内容启发式乱插）
AUTO_LINE_CHART_MARKER = "<!-- pcb-auto-line-chart -->"

_IMAGE_CDN = (
    "mdn.alipayobjects.com",
    "img.alicdn.com",
    "gw.alipayobjects.com",
    "zos.alipayobjects.com",
)

_VIZ_TOOL_RE = re.compile(
    r"visualiz|generate_.*chart|chart_generator|_chart$|^generate_visualization$",
    re.I,
)


def is_visualization_tool(name: str | None) -> bool:
    return bool(_VIZ_TOOL_RE.search(str(name or "")))


def extract_image_urls_from_text(text: str) -> list[str]:
    """从任意文本抽出可展示的图片 URL（markdown / 裸 CDN / 扩展名）。"""
    if not text:
        return []
    out: list[str] = []

    def _add(url: str) -> None:
        u = (url or "").strip().rstrip(".,;，。；")
        if not u or u in out:
            return
        out.append(u)

    for m in re.finditer(r"!\[[^\]]*\]\(([^)]+)\)", text):
        _add(m.group(1))
    for m in re.finditer(r"data:image/[^;]+;base64,[A-Za-z0-9+/=]+", text):
        _add(m.group(0))
    for m in re.finditer(
        r"(?:^|[\s\"'(])(https?://[^\s\"'<>\)]+)(?=$|[\s\"')])",
        text,
        flags=re.M,
    ):
        url = m.group(1)
        if any(h in url for h in _IMAGE_CDN) or re.search(
            r"\.(png|jpe?g|gif|webp|svg)(\?|$)", url, re.I
        ):
            _add(url)
    return out


def collect_tool_chart_images(display_messages: Sequence[dict[str, Any]]) -> list[str]:
    """从展示消息里收集可视化工具产出的全部图片 URL（保序去重）。"""
    urls: list[str] = []
    seen: set[str] = set()

    def _push(u: str) -> None:
        if u and u not in seen:
            seen.add(u)
            urls.append(u)

    for dm in display_messages or []:
        if (dm.get("role") or "").lower() != "tool":
            continue
        if not is_visualization_tool(dm.get("tool_name") or dm.get("name")):
            # 仍扫描 images 字段：部分封装会改名
            for img in dm.get("images") or []:
                if isinstance(img, str) and any(h in img for h in _IMAGE_CDN):
                    _push(img)
            continue
        for img in dm.get("images") or []:
            if isinstance(img, str):
                _push(img)
        text = dm.get("text") or dm.get("content") or ""
        if isinstance(text, str):
            for u in extract_image_urls_from_text(text):
                _push(u)
    return urls


def content_references_url(text: str, url: str) -> bool:
    if not text or not url:
        return False
    if url in text:
        return True
    # 忽略 query 差异的宽松匹配
    base = url.split("?", 1)[0]
    return bool(base) and base in text


def dedupe_markdown_images(text: str) -> str:
    """同一图片 URL（忽略 query）在正文中只保留首次出现。

    根因：模型在 emit 报告不同章节重复粘贴同一张 generate_visualization 图。
    不改动非图片内容；仅去掉重复的 ![...](url) 行块。
    """
    if not text or "![" not in text:
        return text or ""
    seen: set[str] = set()
    out_lines: list[str] = []
    # 整行就是一张 markdown 图（允许前后空白）时按行去重；行内混排则用子串替换
    img_line_re = re.compile(r"^\s*(!\[[^\]]*\]\([^)]+\))\s*$")
    img_inline_re = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")

    for line in text.splitlines(keepends=True):
        m = img_line_re.match(line.rstrip("\n\r"))
        if m:
            url_m = img_inline_re.search(m.group(1))
            url = (url_m.group(1) if url_m else "").strip()
            key = url.split("?", 1)[0] if url else ""
            if key and key in seen:
                # 丢掉整行（含其后换行由 keepends 保留的情况：跳过该行）
                continue
            if key:
                seen.add(key)
            out_lines.append(line)
            continue

        def _sub(mm: re.Match) -> str:
            url = (mm.group(1) or "").strip()
            key = url.split("?", 1)[0]
            if key and key in seen:
                return ""
            if key:
                seen.add(key)
            return mm.group(0)

        new_line = img_inline_re.sub(_sub, line)
        out_lines.append(new_line)

    # 清理因去重产生的多余空行（最多压成两个换行）
    joined = "".join(out_lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined


def embed_orphan_chart_images(
    text: str,
    image_urls: Iterable[str],
    *,
    section_title: str = "本轮分析图表",
) -> str:
    """若正文未引用工具图，在文末追加 Markdown 图片块（幂等）。"""
    body = text or ""
    orphans = [
        u
        for u in image_urls
        if u and not content_references_url(body, u)
    ]
    if not orphans:
        return body

    # 已有同名附录则只补缺图，避免重复标题
    lines = [body.rstrip(), ""]
    if f"### {section_title}" not in body and f"## {section_title}" not in body:
        lines.append(f"### {section_title}")
        lines.append("")
    for i, url in enumerate(orphans, 1):
        # 已是 markdown 的不要重复包
        if url.startswith("!["):
            lines.append(url)
        else:
            lines.append(f"![图表{i}]({url})")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def finalize_assistant_content_with_charts(
    content: str,
    display_messages: Sequence[dict[str, Any]],
) -> str:
    """助手正文终审：规范化前/后均可调用；嵌入本轮孤儿图。"""
    charts = collect_tool_chart_images(display_messages)
    return embed_orphan_chart_images(content, charts)
