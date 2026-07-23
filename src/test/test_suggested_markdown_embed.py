"""强制 suggested_markdown：模型手抄不可靠时用工具原文。"""

from __future__ import annotations

import json
import unittest

from api_view.api.chat import finalize_display_assistant_messages
from api_view.suggested_markdown_embed import (
    collect_suggested_markdowns,
    faithfully_includes,
    force_suggested_markdowns,
)


class SuggestedMarkdownEmbedTests(unittest.TestCase):
    def test_force_replaces_glued_supplier_row(self):
        suggested = (
            "**2026年7月采购订单**\n\n"
            "- **进行中**：**12** 个\n\n"
            "**按供应商（进行中订单）**\n\n"
            "- 立创商城：5 单\n\n"
            "| 订单ID | 订单编号 | 物料编号 | 物料名称 | 物料规格 | 物料数量 | 供应商 | 小计 |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
            "| 250 | PO202600250 | FOIL-X | 铜箔 | ED | 10 | 华强电子网 | ¥480.00 |\n"
        )
        mangled = (
            "| 订单ID | 供应商 | 小计 |\n"
            "| --- | --- | --- |\n"
            "| 250 | 华强电子网 | ¥480.00 按供应商 (进行中订单) - 立创商城: 5单 |\n"
        )
        self.assertFalse(faithfully_includes(mangled, suggested))
        fixed = force_suggested_markdowns(mangled, [suggested])
        self.assertIn("| 订单编号 |", fixed)
        self.assertIn("| 250 | PO202600250 |", fixed)
        self.assertNotIn("¥480.00 按供应商", fixed)
        # 按供应商在表外
        pipe_has = any(
            ln.startswith("|") and "按供应商" in ln for ln in fixed.splitlines()
        )
        self.assertFalse(pipe_has)

    def test_finalize_display_uses_tool_markdown(self):
        suggested = (
            "| 订单ID | 订单编号 | 物料编号 |\n"
            "| --- | --- | --- |\n"
            "| 244 | PO244 | IC-1 |\n"
        )
        tool_payload = json.dumps(
            {"suggested_markdown": suggested, "in_progress": 1},
            ensure_ascii=False,
        )
        display = [
            {
                "id": "t1",
                "role": "tool",
                "tool_name": "order_month_summary",
                "tool_status": "done",
                "text": tool_payload,
            },
            {
                "id": "a1",
                "role": "assistant",
                "content": (
                    "| 订单号 | 供应商 |\n"
                    "| --- | --- |\n"
                    "| 244 | 立创 | ¥1 按供应商 (进行中订单) - 立创: 1单 |\n"
                ),
                "source": "main",
            },
        ]
        out = finalize_display_assistant_messages(display)
        assistants = [dm for dm in out if dm["role"] == "assistant"]
        self.assertEqual(len(assistants), 1)
        body = assistants[0]["content"]
        self.assertIn("| 订单编号 |", body)
        self.assertIn("PO244", body)
        self.assertNotIn("按供应商 (进行中订单)", "".join(
            ln for ln in body.splitlines() if ln.startswith("|")
        ))

    def test_collect_from_tool_messages(self):
        md = "| A | B |\n| --- | --- |\n| 1 | 2 |\n"
        dms = [
            {
                "role": "tool",
                "tool_name": "stats_dashboard",
                "text": json.dumps({"suggested_markdown": md}),
            }
        ]
        self.assertEqual(collect_suggested_markdowns(dms), [md.strip()])

    def test_faithful_keeps_good_copy(self):
        suggested = (
            "| 月份 | 采购额 (¥) | 订单数 |\n"
            "| --- | --- | --- |\n"
            "| 2026-07 | 85175.86 | 12 |\n"
        )
        body = "如下：\n\n" + suggested + "\n完。"
        self.assertTrue(faithfully_includes(body, suggested))
        self.assertEqual(force_suggested_markdowns(body, [suggested]), body)


if __name__ == "__main__":
    unittest.main()
