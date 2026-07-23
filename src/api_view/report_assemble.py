"""深度分析报告组装：优先采用 emit_procurement_report 终稿。

兼容旧路径：碎片化正文 + write_markdown_table + 图表合成一篇完整报告。
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

_DOWNLOAD_ASK = "是否需要将此报告下载到本地？回复「下载」即可。"

_PROGRESS_RE = re.compile(
    r"^(好的|现在|先|继续|正在|数据|三张|两张|所有表格|我来|我将|委派|按照深度|"
    r"先进行|数据已|图表已|读取|补一句)",
)

_DASHBOARD_STUB_RE = re.compile(
    r"^#{0,3}\s*📊?\s*采购仪表盘\b|^###\s*本月\b",
    re.M,
)


def _try_parse_json(text: str) -> Any:
    s = (text or "").strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except (json.JSONDecodeError, TypeError):
        pass
    m = re.search(r"\{[\s\S]*\}", s)
    if m:
        try:
            return json.loads(m.group(0))
        except (json.JSONDecodeError, TypeError):
            return None
    return None


def extract_emitted_report(display_messages: list[dict[str, Any]]) -> str | None:
    """取本轮 emit_procurement_report 的完整 Markdown（优先字段，其次 JSON）。"""
    for dm in display_messages or []:
        if (dm.get("role") or "").lower() != "tool":
            continue
        name = (dm.get("tool_name") or dm.get("name") or "").lower()
        if "emit_procurement_report" not in name:
            continue
        md = dm.get("suggested_markdown")
        if isinstance(md, str) and md.strip():
            return md.strip()
        text = dm.get("text") or dm.get("content") or ""
        obj = _try_parse_json(text) if isinstance(text, str) else None
        if isinstance(obj, dict):
            sm = obj.get("suggested_markdown")
            if isinstance(sm, str) and sm.strip() and obj.get("ok", True) is not False:
                return sm.strip()
    return None


def _is_download_only(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if len(t) > 220:
        return False
    return ("下载" in t or "保存" in t) and "采购分析报告" not in t and not re.search(
        r"^#{1,3}\s", t, re.M
    )


def _is_progress_chatter(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 180:
        return False
    if re.search(r"^#{1,3}\s", t, re.M) or t.startswith(">"):
        return False
    if "|" in t and t.count("|") >= 4:
        return False
    if "采购分析报告" in t:
        return False
    return bool(_PROGRESS_RE.search(t))


def _is_dashboard_stub(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 1200:
        return False
    if "采购分析报告" in t:
        return False
    return bool(_DASHBOARD_STUB_RE.search(t)) and "一、摘要" not in t


def _is_report_turn(messages: list[dict[str, Any]]) -> bool:
    if extract_emitted_report(messages):
        return True
    table_n = 0
    has_title = False
    for dm in messages:
        role = (dm.get("role") or "").lower()
        if role == "tool" and (dm.get("tool_name") or "") == "write_markdown_table":
            table_n += 1
        if role == "assistant":
            c = dm.get("content") or ""
            if "采购分析报告" in c or re.search(r"^#\s*📊", c, re.M):
                has_title = True
    return has_title or table_n >= 3


def _extract_chart_mds(tool_text: str) -> list[str]:
    return re.findall(r"!\[[^\]]*\]\([^)]+\)", tool_text or "")


def _already_has(hay: str, needle: str) -> bool:
    a = re.sub(r"\s+", "", hay or "")
    b = re.sub(r"\s+", "", needle or "")
    if not b or len(b) < 12:
        return False
    return b[:80] in a


def _replace_with_single_report(
    display_messages: list[dict[str, Any]],
    body: str,
) -> list[dict[str, Any]]:
    """保留用户/工具；合并/替换报告相关助手气泡为单一终稿。"""
    report_assistant_idxs: list[int] = []
    download_idxs: list[int] = []
    for i, dm in enumerate(display_messages):
        if dm.get("role") != "assistant":
            continue
        c = (dm.get("content") or "").strip()
        if not c:
            continue
        if _is_download_only(c):
            download_idxs.append(i)
            continue
        if _is_progress_chatter(c) or _is_dashboard_stub(c):
            report_assistant_idxs.append(i)
            continue
        if (
            "采购分析报告" in c
            or re.search(r"^#{1,3}\s", c, re.M)
            or c.startswith(">")
            or c.startswith("**")
            or (c.count("|") >= 4)
            or "关键" in c
            or "建议" in c
            or len(c) > 400
        ):
            report_assistant_idxs.append(i)

    skip = set(report_assistant_idxs) | set(download_idxs)
    out: list[dict[str, Any]] = []
    inserted = False
    report_msg = {
        "id": f"assistant-report-{uuid.uuid4()}",
        "role": "assistant",
        "content": body,
        "source": "main",
    }
    if not skip:
        out = list(display_messages)
        out.append(report_msg)
        return out

    for i, dm in enumerate(display_messages):
        if i in skip:
            if not inserted and i == min(skip):
                out.append(report_msg)
                inserted = True
            continue
        out.append(dm)
    if not inserted:
        out.append(report_msg)
    return out


def assemble_deep_analysis_report(
    display_messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """若本轮是深度分析报告，合成单一完整报告气泡；否则原样返回。"""
    if not display_messages or not _is_report_turn(display_messages):
        return display_messages

    emitted = extract_emitted_report(display_messages)
    if emitted:
        body = emitted
        if "下载" not in body[-350:]:
            body = body.rstrip() + f"\n\n---\n\n{_DOWNLOAD_ASK}\n"
        return _replace_with_single_report(display_messages, body)

    # 已有足够长的单篇报告则只补下载询问，不拆合
    for dm in display_messages:
        if dm.get("role") != "assistant":
            continue
        c = dm.get("content") or ""
        if "采购分析报告" in c and len(c) >= 2500 and c.count("|") >= 20:
            if "下载" not in c[-300:]:
                dm["content"] = c.rstrip() + f"\n\n---\n\n{_DOWNLOAD_ASK}\n"
            return display_messages

    parts: list[str] = []
    report_assistant_idxs: list[int] = []
    download_idxs: list[int] = []

    for i, dm in enumerate(display_messages):
        role = (dm.get("role") or "").lower()
        if role == "assistant":
            c = (dm.get("content") or "").strip()
            if not c:
                continue
            if _is_download_only(c):
                download_idxs.append(i)
                continue
            if _is_progress_chatter(c) or _is_dashboard_stub(c):
                continue
            if (
                "采购分析报告" in c
                or re.search(r"^#{1,3}\s", c, re.M)
                or c.startswith(">")
                or c.startswith("**")
                or (c.count("|") >= 4)
                or "关键" in c
                or "建议" in c
            ):
                if not _already_has("\n".join(parts), c):
                    parts.append(c)
                report_assistant_idxs.append(i)
        elif role == "tool":
            name = (dm.get("tool_name") or "").lower()
            text = (dm.get("text") or "").strip()
            if not text:
                continue
            if name == "write_markdown_table":
                if not _already_has("\n".join(parts), text):
                    parts.append(text)
            elif "generate_visualization" in name or name.startswith("generate_"):
                for img in _extract_chart_mds(text):
                    if not _already_has("\n".join(parts), img):
                        parts.append(img)

    if not parts:
        return display_messages

    body = "\n\n".join(parts).strip()
    body = re.sub(
        r"\n##\s*📊?\s*采购仪表盘[\s\S]{0,800}?(?=\n##\s|\n---\s*\n|\Z)",
        "\n",
        body,
        count=1,
    )
    if "下载" not in body[-350:]:
        body = body.rstrip() + f"\n\n---\n\n{_DOWNLOAD_ASK}\n"

    if len(body) < 250:
        return display_messages

    out: list[dict[str, Any]] = []
    skip = set(report_assistant_idxs) | set(download_idxs)
    inserted = False
    for i, dm in enumerate(display_messages):
        if i in skip:
            if not inserted and i == min(skip):
                out.append(
                    {
                        "id": f"assistant-report-{uuid.uuid4()}",
                        "role": "assistant",
                        "content": body,
                        "source": "main",
                    }
                )
                inserted = True
            continue
        out.append(dm)

    if not inserted:
        out.append(
            {
                "id": f"assistant-report-{uuid.uuid4()}",
                "role": "assistant",
                "content": body,
                "source": "main",
            }
        )

    return out
