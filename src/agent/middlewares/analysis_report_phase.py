"""深度分析两阶段输出：先写完所有表/图，再 emit_procurement_report 成稿。

禁止边输出「# 📊…报告」边调 write_markdown_table（与助手抢输出）。
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Optional

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

_TABLE_TOOL = "write_markdown_table"
_EMIT_TOOL = "emit_procurement_report"
_CHART_TOOLS = frozenset(
    {
        "generate_visualization",
        "generate_line_chart",
        "generate_pie_chart",
        "generate_bar_chart",
        "generate_column_chart",
    }
)

_PHASE_B_NOTICE = (
    "【报告输出阶段·强制·勿向用户复述】\n"
    "阶段A（写表/出图）已有足够工具结果。从现在起：\n"
    "1. **禁止**再调用 write_markdown_table / generate_visualization；\n"
    "2. **必须且只能**调用 emit_procurement_report(markdown=完整报告)，"
    "把已生成的表原文与 ![图](url) 嵌进 markdown（用户侧会流式看到正文）；\n"
    "3. 关键表齐即可 emit，不必再堆表；禁止用多段助手短回复拆开报告。"
)

_PHASE_A_NOTICE = (
    "【数据分析阶段·强制·勿向用户复述】\n"
    "当前为阶段A：收集数据、出图、用 write_markdown_table 写关键表格。\n"
    "允许对用户说 1～2 句短进度（如「正在整理供应结构表…」）；\n"
    "**禁止**输出「# 📊…采购分析报告」长正文，也禁止调用 emit_procurement_report；\n"
    "关键表（约 2 张）或 1 表+1 图齐后立即进入阶段B emit，不必堆满所有表再写。"
)

def _msgs(state: Any) -> list:
    if state is None:
        return []
    if isinstance(state, dict):
        return list(state.get("messages") or [])
    return list(getattr(state, "messages", None) or [])


def _text(msg: Any) -> str:
    content = getattr(msg, "content", None)
    if content is None and isinstance(msg, dict):
        content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(content or "")


def _is_ai(msg: Any) -> bool:
    if isinstance(msg, AIMessage):
        return True
    if isinstance(msg, dict) and msg.get("role") in ("assistant", "ai"):
        return True
    return getattr(msg, "type", None) in ("ai", "assistant")


def _is_tool(msg: Any) -> bool:
    if isinstance(msg, ToolMessage):
        return True
    if isinstance(msg, dict) and msg.get("role") == "tool":
        return True
    return getattr(msg, "type", None) == "tool"


def _tool_name(msg: Any) -> str:
    name = getattr(msg, "name", None)
    if name:
        return str(name)
    if isinstance(msg, dict):
        return str(msg.get("name") or msg.get("tool_name") or "")
    return ""


def count_table_tools(messages: list) -> int:
    """只统计已返回的写表工具结果（不含未完成的 tool_calls）。"""
    n = 0
    for m in messages:
        if _is_tool(m) and _tool_name(m) == _TABLE_TOOL:
            n += 1
    return n


def count_chart_tools(messages: list) -> int:
    n = 0
    for m in messages:
        if _is_tool(m):
            name = _tool_name(m)
            if name in _CHART_TOOLS or "generate_visualization" in name:
                n += 1
    return n


def _emit_ok(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return False
    try:
        obj = json.loads(s)
    except (json.JSONDecodeError, TypeError):
        m = re.search(r"\{[\s\S]*\}", s)
        if not m:
            return False
        try:
            obj = json.loads(m.group(0))
        except (json.JSONDecodeError, TypeError):
            return False
    return isinstance(obj, dict) and bool(obj.get("ok")) and bool(obj.get("suggested_markdown"))


def emit_report_done(messages: list) -> bool:
    for m in messages:
        if _is_tool(m) and _EMIT_TOOL in _tool_name(m):
            if _emit_ok(_text(m)):
                return True
    return False


def report_body_started(messages: list) -> bool:
    """是否已开始输出报告正文（标题级）或已成功 emit。"""
    if emit_report_done(messages):
        return True
    for m in messages:
        if not _is_ai(m):
            continue
        text = _text(m)
        if "采购分析报告" in text and (
            re.search(r"^#\s*", text, re.M) or "报告日期" in text or len(text) > 400
        ):
            return True
        if re.search(r"^#\s*📊", text, re.M):
            return True
    return False


def report_looks_complete(messages: list) -> bool:
    if emit_report_done(messages):
        return True
    for m in reversed(messages):
        if not _is_ai(m):
            continue
        text = _text(m)
        if "采购分析报告" in text and len(text) >= 2000 and text.count("|") >= 12:
            return True
        break
    return False


def should_enter_phase_b(messages: list) -> bool:
    """表/图已有足够结果，应强制进入 emit 成稿阶段。"""
    if report_looks_complete(messages):
        return False
    tables = count_table_tools(messages)
    charts = count_chart_tools(messages)
    if tables >= 2:
        return True
    if tables >= 1 and charts >= 1:
        return True
    return False


class AnalysisReportPhaseMiddleware(AgentMiddleware):
    """强制深度分析：阶段A写表出图 → 阶段B emit_procurement_report。"""

    def before_model(self, state: Any, runtime: Any) -> Optional[dict]:
        messages = _msgs(state)
        if not messages:
            return None
        if report_looks_complete(messages):
            return None
        if report_body_started(messages) or should_enter_phase_b(messages):
            return {"messages": [SystemMessage(content=_PHASE_B_NOTICE)]}
        blob = " ".join(_text(m) for m in messages[-12:])
        if any(
            k in blob
            for k in (
                "procurement-report",
                "gold_sample",
                "采购分析报告",
                "深度分析",
                "write_markdown_table",
                "emit_procurement_report",
            )
        ):
            return {"messages": [SystemMessage(content=_PHASE_A_NOTICE)]}
        return None

    async def abefore_model(self, state: Any, runtime: Any) -> Optional[dict]:
        return self.before_model(state, runtime)

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        blocked = self._maybe_block(request)
        if blocked is not None:
            return blocked
        return handler(request)

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Any],
    ) -> ToolMessage | Command[Any]:
        blocked = self._maybe_block(request)
        if blocked is not None:
            return blocked
        return await handler(request)

    def _maybe_block(self, request: ToolCallRequest) -> ToolMessage | None:
        tc = request.tool_call or {}
        name = (tc.get("name") or "").strip()
        state = getattr(request, "state", None)
        messages = _msgs(state)

        is_table = name == _TABLE_TOOL
        is_chart = name in _CHART_TOOLS or "generate_visualization" in name
        is_emit = name == _EMIT_TOOL or _EMIT_TOOL in name

        # 已成功 emit 后禁止再写表/出图/重复 emit
        if emit_report_done(messages) and (is_table or is_chart or is_emit):
            return ToolMessage(
                content=(
                    f"已拒绝 {name}：完整报告已通过 emit_procurement_report 发布。"
                    "请直接结束本轮（勿再输出长篇正文）。"
                ),
                name=name or _EMIT_TOOL,
                tool_call_id=tc.get("id") or "",
            )

        if is_emit:
            # 阶段A未收尾：仍允许 emit（模型可能一次写完），不拦
            return None

        if not (is_table or is_chart):
            return None

        if report_body_started(messages) or report_looks_complete(messages):
            return ToolMessage(
                content=(
                    f"已拒绝 {name}：报告正文阶段禁止再调用写表/出图工具。"
                    "请立即调用 emit_procurement_report(markdown=完整报告) 发布终稿。"
                ),
                name=name or _TABLE_TOOL,
                tool_call_id=tc.get("id") or "",
            )

        # 关键表齐（阶段B门槛）后禁止继续堆表
        if should_enter_phase_b(messages) and is_table and count_table_tools(messages) >= 2:
            return ToolMessage(
                content=(
                    "关键表格已足够，不必再堆表。"
                    "请立即调用 emit_procurement_report(markdown=完整报告)，"
                    "嵌入已有表与图（用户侧会流式看到正文），文末询问下载。"
                ),
                name=name or _TABLE_TOOL,
                tool_call_id=tc.get("id") or "",
            )
        return None
