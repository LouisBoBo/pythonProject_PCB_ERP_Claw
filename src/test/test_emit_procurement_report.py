"""emit_procurement_report：阶段B唯一成稿出口。"""

from __future__ import annotations

import json
import unittest

from agent.tools.emit_procurement_report import (
    build_emit_payload,
    emit_procurement_report,
    normalize_report_markdown,
)
from api_view.api.chat import finalize_display_assistant_messages, sanitize_tool_result_for_ui
from api_view.report_assemble import assemble_deep_analysis_report, extract_emitted_report


def _long_report() -> str:
    # 满足 ≥800 字 + 标题
    body = (
        "# 📊 覆铜板采购分析报告\n\n"
        "> **报告日期**：2026-07-22\n"
        "> **分析区间**：2025-02 ~ 2026-07\n\n"
        "## 一、摘要\n\n"
        + ("覆铜板是第二大品类，需关注近效期与主供集中度。" * 40)
        + "\n\n## 二、供应结构\n\n"
        "| 供应商 | 金额 |\n| --- | --- |\n| 板多多 | 294298 |\n\n"
        "## 七、结论\n\n建议优先处理近效期批次。\n"
    )
    return body


class EmitProcurementReportTests(unittest.TestCase):
    def test_normalize_rejects_short(self):
        with self.assertRaises(ValueError):
            normalize_report_markdown("# 📊 采购分析报告\n太短")

    def test_build_payload_ok(self):
        payload = build_emit_payload(_long_report(), title="覆铜板报告")
        self.assertTrue(payload["ok"])
        self.assertIn("suggested_markdown", payload)
        self.assertIn("采购分析报告", payload["suggested_markdown"])
        self.assertIn("下载", payload["suggested_markdown"][-200:])

    def test_tool_invoke(self):
        raw = emit_procurement_report.invoke(
            {"markdown": _long_report(), "title": "覆铜板报告"}
        )
        obj = json.loads(raw)
        self.assertTrue(obj["ok"])
        self.assertGreaterEqual(obj["char_count"], 800)

    def test_sanitize_keeps_suggested_markdown(self):
        raw = emit_procurement_report.invoke({"markdown": _long_report()})
        sanitized = sanitize_tool_result_for_ui(
            "emit_procurement_report", {"text": raw, "images": []}
        )
        self.assertNotIn("# 📊", sanitized["text"])
        self.assertIn("已生成", sanitized["text"])
        self.assertIn("采购分析报告", sanitized["suggested_markdown"])

    def test_assemble_prefers_emit(self):
        report = _long_report()
        payload = build_emit_payload(report)
        msgs = [
            {"id": "u1", "role": "user", "content": "输出一份覆铜板采购分析报告"},
            {
                "id": "a0",
                "role": "assistant",
                "content": "碎片短文，不应作为终稿。",
                "source": "main",
            },
            {
                "id": "t1",
                "role": "tool",
                "tool_name": "write_markdown_table",
                "text": "| a | b |\n| --- | --- |\n| 1 | 2 |\n",
                "tool_status": "done",
            },
            {
                "id": "t2",
                "role": "tool",
                "tool_name": "emit_procurement_report",
                "text": payload["message"],
                "suggested_markdown": payload["suggested_markdown"],
                "tool_status": "done",
            },
            {
                "id": "a1",
                "role": "assistant",
                "content": "报告已完成。是否需要下载？",
                "source": "main",
            },
        ]
        self.assertIsNotNone(extract_emitted_report(msgs))
        out = finalize_display_assistant_messages(msgs)
        reports = [
            m
            for m in out
            if m.get("role") == "assistant"
            and "采购分析报告" in (m.get("content") or "")
            and len(m.get("content") or "") >= 800
        ]
        self.assertEqual(len(reports), 1)
        self.assertIn("近效期", reports[0]["content"])
        self.assertNotIn("碎片短文", reports[0]["content"])

    def test_assemble_emit_only_without_assistant_body(self):
        payload = build_emit_payload(_long_report())
        msgs = [
            {"id": "u1", "role": "user", "content": "输出报告"},
            {
                "id": "t2",
                "role": "tool",
                "tool_name": "emit_procurement_report",
                "text": payload["message"],
                "suggested_markdown": payload["suggested_markdown"],
                "tool_status": "done",
            },
        ]
        out = assemble_deep_analysis_report(msgs)
        assistants = [m for m in out if m.get("role") == "assistant"]
        self.assertEqual(len(assistants), 1)
        self.assertIn("采购分析报告", assistants[0]["content"])


if __name__ == "__main__":
    unittest.main()
