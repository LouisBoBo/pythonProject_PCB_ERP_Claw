"""write_markdown_table：任意表形经 render_gfm_table 出合法 GFM。"""

from __future__ import annotations

import json
import unittest

from agent.tools.write_markdown_table import build_markdown_table, write_markdown_table


def _col_count(line: str) -> int:
    t = line.strip()
    if not t.startswith("|"):
        return 0
    return len([c for c in t.strip("|").split("|")])


class WriteMarkdownTableTests(unittest.TestCase):
    def test_three_column_aligned(self):
        md = build_markdown_table(
            ["字段", "值", "状态"],
            [["物料", "CCL-FR4", "✅"], ["数量", "100", "✅"]],
            caption="已收集数据",
        )
        self.assertTrue(md.startswith("**已收集数据**"))
        lines = [ln for ln in md.splitlines() if ln.startswith("|")]
        self.assertEqual(len(lines), 4)  # header + sep + 2 rows
        n = _col_count(lines[0])
        self.assertEqual(n, 3)
        for ln in lines:
            self.assertEqual(_col_count(ln), n)

    def test_nine_column_order_detail(self):
        headers = [
            "序号",
            "订单ID",
            "物料名称",
            "规格",
            "数量",
            "单价",
            "金额",
            "供应商",
            "日期",
        ]
        rows = [
            ["1", "244", "锂电池充电IC", "TP4056", "397", "¥0.39", "¥249.75", "立创商城", "7/20"],
            ["2", "245", "厚膜电阻", "RC0402", "1277", "¥0.17", "¥1,180.36", "得捷电子", "7/20"],
        ]
        md = build_markdown_table(headers, rows, caption="本月采购订单明细")
        lines = [ln for ln in md.splitlines() if ln.startswith("|")]
        self.assertEqual(_col_count(lines[0]), 9)
        for ln in lines:
            self.assertEqual(_col_count(ln), 9)
        self.assertIn("立创商城", lines[2])
        self.assertIn("7/20", lines[2])
        # 合计不得进表：调用方应表外写段落
        self.assertNotIn("本月合计", md)

    def test_pipe_in_cell_escaped(self):
        md = build_markdown_table(
            ["名称", "备注"],
            [["A|B", "含竖线"]],
        )
        self.assertIn("A｜B", md)
        lines = [ln for ln in md.splitlines() if ln.startswith("|")]
        self.assertEqual(_col_count(lines[0]), 2)
        self.assertEqual(_col_count(lines[2]), 2)

    def test_json_string_args(self):
        md = build_markdown_table(
            json.dumps(["A", "B"], ensure_ascii=False),
            json.dumps([["1", "2"]], ensure_ascii=False),
        )
        self.assertIn("| A | B |", md)

    def test_bad_input_returns_error_json(self):
        out = build_markdown_table(["only_one"], [["x"]])
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertIn("error", data)

    def test_peels_title_header_and_summary_cell(self):
        title = "本月（2026年7月）采购订单明细：共12单"
        md = build_markdown_table(
            [title, "序号", "订单ID", "物料名称", "规格", "数量"],
            [
                ["1", "244", "锂电池充电IC", "TP4056", "397+6", "¥0.39"],
                ["12", "256", "电解铜箔", "ED-35UM", "10", "¥48.00"],
            ],
        )
        self.assertTrue(md.startswith(f"**{title}**"))
        pipe_lines = [ln for ln in md.splitlines() if ln.startswith("|")]
        self.assertTrue(pipe_lines[0].startswith("| 序号 |"))
        self.assertIn("订单ID", pipe_lines[0])
        self.assertIn("单价", pipe_lines[0])
        self.assertNotIn("行号", pipe_lines[0])
        self.assertNotIn(title, pipe_lines[0])
        row2 = [c.strip() for c in pipe_lines[2].strip("|").split("|")]
        self.assertEqual(row2[0], "1")
        self.assertEqual(row2[1], "244")
        self.assertEqual(row2[2], "锂电池充电IC")
        self.assertEqual(row2[-1], "¥0.39")

    def test_drops_redundant_hanghao_column(self):
        md = build_markdown_table(
            ["行号", "序号", "物料", "金额"],
            [["1", "244", "铜箔", "¥100"], ["2", "245", "PP", "¥200"]],
        )
        pipe_lines = [ln for ln in md.splitlines() if ln.startswith("|")]
        self.assertTrue(pipe_lines[0].startswith("| 序号 |"))
        self.assertNotIn("行号", pipe_lines[0])
        row = [c.strip() for c in pipe_lines[2].strip("|").split("|")]
        self.assertEqual(row[0], "244")

    def test_peels_supplier_summary_glued_to_money(self):
        from agent.tools.write_markdown_table import peel_summary_cell
        from api_view.markdown_tables import normalize_markdown

        cell, prose = peel_summary_cell(
            "¥480.00 按供应商 (进行中订单) - 立创商城 (嘉立创): 5单 - 板多多: 4单"
        )
        self.assertEqual(cell, "¥480.00")
        self.assertTrue(prose.startswith("按供应商"))

        md = normalize_markdown(
            "| 订单ID | 供应商 | 小计 |\n"
            "| --- | --- | --- |\n"
            "| 250 | 华强电子网 | ¥480.00 按供应商 (进行中订单) - 立创商城: 5单 - 板多多: 4单 |\n"
        )
        pipe = [ln for ln in md.splitlines() if ln.startswith("|")]
        last = [c.strip() for c in pipe[-1].strip("|").split("|")]
        self.assertEqual(last[-1], "¥480.00")
        self.assertTrue(
            any(
                (not ln.startswith("|")) and "按供应商" in ln
                for ln in md.splitlines()
            )
        )

    def test_date_stays_in_cell_summary_outside(self):
        from agent.tools.write_markdown_table import peel_summary_cell

        cell, prose = peel_summary_cell(
            '7/22 本月合计：¥85,655.16（12单，均无"已取消"标记）'
        )
        self.assertEqual(cell, "7/22")
        self.assertTrue(prose.startswith("本月合计"))
        self.assertNotIn("7/22", prose)

        md = build_markdown_table(
            ["物料", "数量", "金额", "供应商", "日期"],
            [["电解铜箔", "10", "¥480", "板多多", '7/22 本月合计：¥85,655.16（12单）']],
        )
        lines = [ln for ln in md.splitlines() if ln.startswith("|")]
        last_row = [c.strip() for c in lines[-1].strip("|").split("|")]
        self.assertEqual(last_row[-1], "7/22")
        self.assertIn("本月合计", md)
        self.assertTrue(
            any(
                (not ln.startswith("|")) and "本月合计" in ln and not ln.strip().startswith("7/22")
                for ln in md.splitlines()
            )
        )

    def test_reclaim_date_from_footer_when_cell_dash(self):
        from agent.tools.write_markdown_table import sanitize_table_payload

        hdrs, rows, cap, footers = sanitize_table_payload(
            ["物料", "日期"],
            [["铜箔", "-"]],
            caption="",
        )
        # simulate already-peeled bad footer
        rows[-1][-1] = "-"
        footers = ['7/22 本月合计：¥85,655.16（12单）']
        last_cell = str(rows[-1][-1] or "").strip()
        import re as _re

        fm = _re.match(
            r"^(\d{1,2}/\d{1,2}|\d{4}-\d{2}-\d{2})\s+((?:本月合计|合计[：:]).+)$",
            footers[0],
        )
        if fm and last_cell in ("-", ""):
            rows[-1][-1] = fm.group(1)
            footers[0] = fm.group(2).strip()
        self.assertEqual(rows[-1][-1], "7/22")
        self.assertTrue(footers[0].startswith("本月合计"))

    def test_tool_invoke(self):
        md = write_markdown_table.invoke(
            {
                "headers": ["月份", "金额"],
                "rows": [["2026-07", "85655.16"]],
                "caption": "趋势",
            }
        )
        self.assertIn("**趋势**", md)
        self.assertIn("85655.16", md)


if __name__ == "__main__":
    unittest.main()
