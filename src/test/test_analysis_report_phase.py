"""两阶段报告输出：先写表，再 emit_procurement_report 成稿。"""

from __future__ import annotations

import json
import unittest

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from agent.middlewares.analysis_report_phase import (
    AnalysisReportPhaseMiddleware,
    report_body_started,
    should_enter_phase_b,
)


class AnalysisReportPhaseTests(unittest.TestCase):
    def test_phase_b_after_two_tables(self):
        msgs = [
            HumanMessage(content="输出一份覆铜板采购分析报告"),
            ToolMessage(content="**关键指标**\n| a | b |", name="write_markdown_table", tool_call_id="1"),
            ToolMessage(content="**供应结构**\n| a | b |", name="write_markdown_table", tool_call_id="2"),
        ]
        self.assertTrue(should_enter_phase_b(msgs))
        mw = AnalysisReportPhaseMiddleware()
        out = mw.before_model({"messages": msgs}, None)
        self.assertIsNotNone(out)
        self.assertIn("emit_procurement_report", out["messages"][0].content)
        self.assertIn("禁止**再调用 write_markdown_table", out["messages"][0].content)

    def test_block_table_after_report_started(self):
        msgs = [
            AIMessage(
                content="# 📊 覆铜板采购分析报告\n> **报告日期**：2026-07-22\n正文开始……"
            )
        ]
        self.assertTrue(report_body_started(msgs))
        mw = AnalysisReportPhaseMiddleware()

        class _Req:
            tool_call = {"name": "write_markdown_table", "id": "x", "args": {}}
            state = {"messages": msgs}

        blocked = mw._maybe_block(_Req())
        self.assertIsNotNone(blocked)
        self.assertIn("emit_procurement_report", blocked.content)

    def test_block_table_after_emit(self):
        payload = {
            "ok": True,
            "suggested_markdown": "# 📊 采购分析报告\n" + ("正文" * 400),
            "message": "done",
        }
        msgs = [
            ToolMessage(
                content=json.dumps(payload, ensure_ascii=False),
                name="emit_procurement_report",
                tool_call_id="e1",
            )
        ]
        mw = AnalysisReportPhaseMiddleware()

        class _Req:
            tool_call = {"name": "write_markdown_table", "id": "x", "args": {}}
            state = {"messages": msgs}

        blocked = mw._maybe_block(_Req())
        self.assertIsNotNone(blocked)
        self.assertIn("已通过 emit_procurement_report", blocked.content)

    def test_allow_tables_in_phase_a(self):
        msgs = [
            HumanMessage(content="输出一份覆铜板采购分析报告"),
            AIMessage(content="先收集数据并写表。"),
        ]
        self.assertFalse(report_body_started(msgs))
        mw = AnalysisReportPhaseMiddleware()

        class _Req:
            tool_call = {"name": "write_markdown_table", "id": "x", "args": {}}
            state = {"messages": msgs}

        self.assertIsNone(mw._maybe_block(_Req()))

    def test_block_extra_table_after_two(self):
        msgs = [
            HumanMessage(content="输出一份覆铜板采购分析报告"),
            ToolMessage(content="t1", name="write_markdown_table", tool_call_id="1"),
            ToolMessage(content="t2", name="write_markdown_table", tool_call_id="2"),
        ]
        mw = AnalysisReportPhaseMiddleware()

        class _Req:
            tool_call = {"name": "write_markdown_table", "id": "x", "args": {}}
            state = {"messages": msgs}

        blocked = mw._maybe_block(_Req())
        self.assertIsNotNone(blocked)
        self.assertIn("关键表格已足够", blocked.content)


if __name__ == "__main__":
    unittest.main()
