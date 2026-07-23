"""拦截慢速沙箱写报告，以及「报告已输出后还继续 write_todos」的假进度。"""

from __future__ import annotations

import json
from typing import Any, Callable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

# 报告正文已出现后禁止再调用的「进度类」工具（用户会以为还在分析）
_POST_REPORT_BLOCKED_TOOLS = frozenset({
    "write_todos",
    "write_file",
    "edit_file",
})


def _is_analysis_report_write(tool_name: str, args: dict) -> bool:
    if tool_name not in {"write_file", "edit_file"}:
        return False
    path = str(args.get("file_path") or args.get("path") or args.get("filename") or "")
    return path.startswith("/analysis/") and (
        "report" in path.lower() or path.endswith(".md")
    )


def _message_text(msg: Any) -> str:
    content = getattr(msg, "content", None)
    if content is None and isinstance(msg, dict):
        content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(content or "")


def _emit_succeeded(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return False
    try:
        obj = json.loads(s)
    except (json.JSONDecodeError, TypeError):
        return False
    return isinstance(obj, dict) and bool(obj.get("ok")) and bool(obj.get("suggested_markdown"))


def _state_already_has_report(state: Any) -> bool:
    """检测本轮 messages 里是否已有完整分析报告正文（含 emit 成功）。"""
    if state is None:
        return False
    if isinstance(state, dict):
        messages = state.get("messages")
    else:
        messages = getattr(state, "messages", None)
    if not messages:
        return False

    markers = ("采购分析报告", "报告日期", "分析区间", "编制对象")
    for msg in reversed(list(messages)[-24:]):
        if isinstance(msg, ToolMessage) or (
            isinstance(msg, dict) and msg.get("role") == "tool"
        ):
            name = getattr(msg, "name", None)
            if not name and isinstance(msg, dict):
                name = msg.get("name") or msg.get("tool_name")
            if name and "emit_procurement_report" in str(name):
                if _emit_succeeded(_message_text(msg)):
                    return True
            continue
        msg_type = getattr(msg, "type", None) or (
            msg.get("type") if isinstance(msg, dict) else None
        )
        is_ai = (
            isinstance(msg, AIMessage)
            or (isinstance(msg, dict) and msg.get("role") in ("assistant", "ai"))
            or msg_type in ("ai", "assistant")
        )
        if not is_ai:
            continue
        text = _message_text(msg)
        if len(text) < 400:
            continue
        hits = sum(1 for m in markers if m in text)
        if "采购分析报告" in text and len(text) > 400:
            return True
        if hits >= 2 and len(text) > 600:
            return True
    return False


class SkipSlowReportWriteMiddleware(AgentMiddleware):
    """
    深度分析写 `/analysis/report*.md` 时，沙箱 write_file 往往很慢并堵住 SSE。
    此处直接短路：告诉模型报告应放在最终消息里，用户确认后再 save_report_locally。

    另：完整报告已出现在 messages 后，禁止再 write_todos / write_file，
    避免用户看到「报告出来了还在分析」。
    """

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
        name = tc.get("name") or ""
        args = tc.get("args") or {}
        if not isinstance(args, dict):
            args = {}

        if _is_analysis_report_write(name, args):
            path = args.get("file_path") or args.get("path") or "/analysis/report.md"
            return ToolMessage(
                content=(
                    f"已跳过沙箱写入（{path}）：写沙箱会阻塞用户阅读。"
                    "请立即调用 emit_procurement_report(markdown=完整报告) 发布终稿，"
                    "文末询问是否下载；用户确认后由主 Agent 调用 save_report_locally。"
                ),
                name=name or "write_file",
                tool_call_id=tc.get("id") or "",
            )

        if name in _POST_REPORT_BLOCKED_TOOLS and _state_already_has_report(
            getattr(request, "state", None)
        ):
            return ToolMessage(
                content=(
                    "报告正文已输出完毕，禁止再调用进度类工具（write_todos / write_file）。"
                    "请直接结束本轮：若文末尚未询问下载，补一句是否下载到本地即可。"
                ),
                name=name or "write_todos",
                tool_call_id=tc.get("id") or "",
            )
        return None
