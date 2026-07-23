"""强制采用工具返回的 suggested_markdown，杜绝模型手抄粘坏表。

根因：仪表盘/订单汇总等工具已给出合法 Markdown，但回复仍依赖模型「照抄」，
常把表外说明粘进末格。策略与业务场景无关——凡本轮工具带 suggested_markdown，
正文未忠实包含则整段替换为工具原文（可保留正文中已有图片）。
"""

from __future__ import annotations

import json
import re
from typing import Any, Sequence

# 产出 suggested_markdown 的工具（名含子串即可）
_SUGGESTED_MD_TOOL_RE = re.compile(
    r"(order_month_summary|stats_dashboard|stats_monthly_trend|emit_procurement_report)",
    re.I,
)

_SEP_ROW = re.compile(r"^\|[\s\-:|]+\|$")


def is_suggested_markdown_tool(name: str | None) -> bool:
    return bool(_SUGGESTED_MD_TOOL_RE.search(str(name or "")))


def _try_parse_json(text: str) -> Any:
    s = (text or "").strip()
    if not s:
        return None
    try:
        return json.loads(s)
    except (json.JSONDecodeError, TypeError):
        pass
    # 偶发前后杂质：取最外层 {...}
    m = re.search(r"\{[\s\S]*\}", s)
    if m:
        try:
            return json.loads(m.group(0))
        except (json.JSONDecodeError, TypeError):
            return None
    return None


def extract_suggested_markdown(payload: Any) -> str | None:
    """从工具结果（dict / JSON 字符串）取出 suggested_markdown。"""
    if payload is None:
        return None
    if isinstance(payload, str):
        obj = _try_parse_json(payload)
        if obj is None:
            return None
        return extract_suggested_markdown(obj)
    if not isinstance(payload, dict):
        return None
    raw = payload.get("suggested_markdown")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    for key in ("data", "result", "output"):
        inner = payload.get(key)
        if isinstance(inner, dict):
            got = extract_suggested_markdown(inner)
            if got:
                return got
    return None


def collect_suggested_markdowns(
    display_messages: Sequence[dict[str, Any]],
) -> list[str]:
    """本轮工具结果中的 suggested_markdown（保序去重）。

    若存在 emit_procurement_report 终稿，只返回该终稿（避免与仪表盘短表拼成杂烩）。
    """
    emitted: list[str] = []
    out: list[str] = []
    seen: set[str] = set()
    for dm in display_messages or []:
        if (dm.get("role") or "").lower() != "tool":
            continue
        name = dm.get("tool_name") or dm.get("name") or ""
        text = dm.get("text") or dm.get("content") or ""
        md = None
        field = dm.get("suggested_markdown")
        if isinstance(field, str) and field.strip():
            md = field.strip()
        elif is_suggested_markdown_tool(name):
            md = extract_suggested_markdown(text)
        elif isinstance(text, str) and "suggested_markdown" in text:
            md = extract_suggested_markdown(text)
        if not md:
            continue
        key = md.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        if "emit_procurement_report" in str(name).lower():
            emitted.append(md)
        else:
            out.append(md)
    return emitted if emitted else out


def _norm_pipe_line(line: str) -> str:
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    return "|".join(cells)


def _table_fingerprints(suggested: str) -> list[str]:
    """表头 + 至多两行数据，用作忠实包含判定。"""
    fps: list[str] = []
    rows = [
        ln.strip()
        for ln in (suggested or "").splitlines()
        if ln.strip().startswith("|")
    ]
    dataish: list[str] = []
    for ln in rows:
        if _SEP_ROW.match(ln):
            continue
        dataish.append(_norm_pipe_line(ln))
    if not dataish:
        # 无表：用首段非空实质文本
        for ln in (suggested or "").splitlines():
            t = ln.strip()
            if t and not t.startswith(">"):
                fps.append(t[:100])
                break
        return fps
    fps.append(dataish[0])  # header
    for row in dataish[1:3]:
        fps.append(row)
    return fps


def faithfully_includes(body: str, suggested: str) -> bool:
    """正文是否已忠实包含工具 Markdown（表头 + 至少一行数据）。"""
    if not suggested or not suggested.strip():
        return True
    if not body:
        return False
    body_norm = "\n".join(
        _norm_pipe_line(ln) if ln.strip().startswith("|") else ln.strip()
        for ln in body.splitlines()
    )
    fps = _table_fingerprints(suggested)
    if not fps:
        return suggested.strip()[:80] in body
    if fps[0] not in body_norm and fps[0] not in body:
        return False
    if len(fps) == 1:
        return True
    return any(fp in body_norm or fp in body for fp in fps[1:])


def _body_has_glued_summary(body: str) -> bool:
    try:
        from api_view.report_table_canon import find_table_health_issues

        return "summary_in_table_cell" in find_table_health_issues(body or "")
    except Exception:
        return False


def _orphan_images_markdown(body: str, already: str) -> str:
    from api_view.chart_embed import extract_image_urls_from_text

    urls = [
        u
        for u in extract_image_urls_from_text(body or "")
        if u and u not in (already or "")
    ]
    if not urls:
        return ""
    lines = ["", "### 本轮分析图表", ""]
    for i, url in enumerate(urls, 1):
        if url.startswith("!["):
            lines.append(url)
        else:
            lines.append(f"![图表{i}]({url})")
        lines.append("")
    return "\n".join(lines).rstrip()


def force_suggested_markdowns(content: str, snippets: Sequence[str]) -> str:
    """正文未忠实包含工具 Markdown 时，用工具原文替换（根因级）。

    若唯一片段已是完整采购分析报告（emit 终稿），直接整篇采用。
    """
    snippets = [s.strip() for s in snippets if s and str(s).strip()]
    if not snippets:
        return content or ""
    if (
        len(snippets) == 1
        and "采购分析报告" in snippets[0]
        and len(snippets[0]) >= 800
    ):
        return snippets[0].rstrip() + "\n"
    body = content or ""
    ok = all(faithfully_includes(body, s) for s in snippets)
    if ok and not _body_has_glued_summary(body):
        return body
    joined = "\n\n".join(snippets).rstrip()
    extra = _orphan_images_markdown(body, joined)
    return (joined + ("\n" + extra if extra else "")).rstrip() + "\n"


def apply_suggested_markdowns_to_display(
    display_messages: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    """就地：把本轮 suggested_markdown 强制写入最合适的助手气泡。"""
    cleaned = list(display_messages or [])
    snippets = collect_suggested_markdowns(cleaned)
    if not snippets:
        return cleaned

    candidates = [
        dm
        for dm in cleaned
        if dm.get("role") == "assistant"
        and isinstance(dm.get("content"), str)
        and dm.get("content").strip()
    ]
    target = None
    for dm in reversed(candidates):
        c = dm["content"]
        if "|" in c or re.search(r"^#{1,3}\s|\*\*", c, re.M):
            target = dm
            break
    if target is None and candidates:
        target = candidates[-1]
    if target is None:
        # 模型没写正文：直接追加一条助手消息
        cleaned.append(
            {
                "id": f"assistant-forced-{id(snippets)}",
                "role": "assistant",
                "content": force_suggested_markdowns("", snippets),
                "source": "main",
            }
        )
        return cleaned

    target["content"] = force_suggested_markdowns(target["content"], snippets)
    return cleaned
