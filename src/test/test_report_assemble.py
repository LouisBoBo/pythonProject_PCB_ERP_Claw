"""深度分析报告组装回归：碎片化会话必须合成一篇完整报告。"""

from __future__ import annotations

import unittest

from api_view.api.chat import finalize_display_assistant_messages
from api_view.report_assemble import assemble_deep_analysis_report


def _fragmented_report_session() -> list[dict]:
    """模拟边写报告边调写表的坏会话。"""
    return [
        {"id": "u1", "role": "user", "content": "输出一份覆铜板采购分析报告"},
        {
            "id": "a0",
            "role": "assistant",
            "content": "先写表再出报告。",
            "source": "main",
        },
        {
            "id": "t1",
            "role": "tool",
            "tool_name": "write_markdown_table",
            "text": "**关键指标**\n\n| 指标 | 数值 |\n| --- | --- |\n| SKU | 6 |\n",
            "tool_status": "done",
        },
        {
            "id": "a1",
            "role": "assistant",
            "content": (
                "# 📊 覆铜板与基材采购分析报告\n"
                "> **报告日期**：2026-07-22\n"
                "> **分析区间**：2025-02 ~ 2026-07\n"
                "> **编制对象**：江西中软\n\n"
                "## 一、摘要\n\n覆铜板是第二大品类。"
            ),
            "source": "main",
        },
        {
            "id": "t2",
            "role": "tool",
            "tool_name": "write_markdown_table",
            "text": (
                "**物料清单**\n\n"
                "| 物料编码 | 物料名称 |\n| --- | --- |\n| CCL-1 | 覆铜板 FR4 |\n"
            ),
            "tool_status": "done",
        },
        {
            "id": "t3",
            "role": "tool",
            "tool_name": "generate_visualization",
            "text": "![月度趋势](https://example.com/trend.png)",
            "tool_status": "done",
        },
        {
            "id": "a2",
            "role": "assistant",
            "content": "## 七、结论\n\n建议优先处理近效期批次。",
            "source": "main",
        },
        {
            "id": "a3",
            "role": "assistant",
            "content": "报告已完成。是否需要将此报告下载到本地？回复「下载」即可。",
            "source": "main",
        },
    ]


class ReportAssembleTests(unittest.TestCase):
    def test_assemble_fragmented_into_one_report(self):
        msgs = _fragmented_report_session()
        out = finalize_display_assistant_messages(msgs)
        reports = [
            m
            for m in out
            if m.get("role") == "assistant"
            and "采购分析报告" in (m.get("content") or "")
            and len(m.get("content") or "") >= 200
        ]
        self.assertEqual(len(reports), 1, "应合成恰好一篇完整报告")
        body = reports[0]["content"]
        self.assertGreaterEqual(len(body), 250)
        self.assertIn("关键指标", body)
        self.assertIn("物料清单", body)
        self.assertIn("月度趋势", body)
        self.assertIn("下载", body[-400:])
        self.assertEqual(reports[0].get("source"), "main")

    def test_non_report_turn_unchanged(self):
        msgs = [
            {"id": "u1", "role": "user", "content": "你好"},
            {
                "id": "a1",
                "role": "assistant",
                "content": "您好，有什么可以帮您？",
                "source": "main",
            },
        ]
        out = assemble_deep_analysis_report(msgs)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[1]["content"], "您好，有什么可以帮您？")


if __name__ == "__main__":
    unittest.main()
