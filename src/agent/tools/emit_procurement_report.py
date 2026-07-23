"""深度分析终稿工具：一次性发布完整采购分析报告。

阶段A 用 write_markdown_table / generate_visualization 备料；
阶段B 必须且只能调用本工具输出完整 Markdown，避免与助手正文抢输出。
"""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.tools import tool

_DOWNLOAD_ASK = "是否需要将此报告下载到本地？回复「下载」即可。"

_MIN_LEN = 800
_TITLE_RE = re.compile(r"采购分析报告|^#\s*📊", re.M)


def normalize_report_markdown(markdown: str) -> str:
    body = (markdown or "").strip()
    if not body:
        raise ValueError("markdown 不能为空")
    if len(body) < _MIN_LEN:
        raise ValueError(
            f"报告过短（{len(body)} 字，至少 {_MIN_LEN}）：请嵌入阶段A的表格原文与图表链接后重试"
        )
    if not _TITLE_RE.search(body):
        raise ValueError("报告须含标题「采购分析报告」或「# 📊 …」")
    # 文末下载询问
    tail = body[-400:]
    if "下载" not in tail:
        body = body.rstrip() + f"\n\n---\n\n{_DOWNLOAD_ASK}\n"
    return body


def build_emit_payload(markdown: str, *, title: str = "") -> dict[str, Any]:
    body = normalize_report_markdown(markdown)
    display_title = (title or "").strip() or "采购分析报告"
    return {
        "ok": True,
        "tool": "emit_procurement_report",
        "title": display_title,
        "message": f"✅ 《{display_title}》已生成完整正文，见下方报告。",
        "suggested_markdown": body,
        "char_count": len(body),
    }


@tool
def emit_procurement_report(markdown: str, title: str = "采购分析报告") -> str:
    """发布完整采购分析报告（深度分析阶段B唯一成稿出口）。

    **必须在阶段A全部完成之后调用**（数据收集 + generate_visualization 出图
    + 全部 write_markdown_table 写表均已返回）。

    把阶段A工具返回的表格 Markdown 原文与 `![…](url)` 图链嵌进 markdown，
    按 gold_sample 章节一次性传入。本工具返回后禁止再调 write_markdown_table，
    也禁止再用多段短回复拆开报告。

    Args:
        markdown: 完整报告 Markdown 正文（须含标题、元信息、各章、表、图；文末可询问下载）。
        title: 报告短标题，用于工具回执，默认「采购分析报告」。

    Returns:
        JSON：含 suggested_markdown（完整报告）与短 message（工具卡片用）。
    """
    try:
        payload = build_emit_payload(markdown, title=title or "采购分析报告")
        return json.dumps(payload, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return json.dumps(
            {"ok": False, "error": str(exc), "tool": "emit_procurement_report"},
            ensure_ascii=False,
        )
