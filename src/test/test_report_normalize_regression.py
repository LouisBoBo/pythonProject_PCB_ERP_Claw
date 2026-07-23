"""报告规范化回归：金标准不可被越修越坏；仪表盘 stub ≠ 分析报告。"""

from __future__ import annotations

import unittest
from pathlib import Path

from api_view.markdown_tables import normalize_markdown
from api_view.report_table_canon import find_table_health_issues, report_tables_healthy


ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "skills" / "procurement" / "procurement-report" / "gold_sample.md"
# 源码树：src/skills/...
GOLD_SRC = Path(__file__).resolve().parents[1] / "skills" / "procurement" / "procurement-report" / "gold_sample.md"


def _load_gold() -> str:
    for p in (GOLD_SRC, GOLD):
        if p.is_file():
            return p.read_text(encoding="utf-8")
    raise FileNotFoundError("gold_sample.md not found")


class ReportNormalizeRegressionTests(unittest.TestCase):
    def test_gold_sample_stays_healthy_and_idempotent(self):
        raw = _load_gold()
        fixed = normalize_markdown(raw)
        again = normalize_markdown(fixed)
        self.assertEqual(fixed, again)
        # 金标准关键章节不得被吃掉
        for needle in (
            "覆铜板与基材采购分析报告",
            "**供应结构**",
            "**风险要点**",
            "结论与行动建议",
        ):
            self.assertIn(needle, fixed, needle)
        # 不得退化成仪表盘 stub
        self.assertNotIn("## 📊采购仪表盘", fixed)
        issues = find_table_health_issues(fixed)
        # 允许金标准本身偶发告警，但不得引入 image_in_table / mashed 类
        banned = {
            "image_in_table",
            "mashed_risk_emojis",
            "incomplete_action_row_spill",
            "mashed_selection_quickcheck",
            "fake_column_headers",
        }
        self.assertFalse(banned & set(issues), issues)

    def test_dashboard_stub_is_not_a_ccl_report(self):
        stub = """## 📊采购仪表盘

### ⚠️预警

| 类型 | 数量 |
| --- | --- |
| 近效期批次 | 11 |
| MSL开封超时 | 0 |

### 📈月度采购趋势

| 月份 | 采购额 (¥) | 订单数 |
| --- | --- | --- |
| 2026-01 | ¥75,818 | 8 |
"""
        fixed = normalize_markdown(stub)
        # stub 可以修好，但绝不能被误判成「已是金标准报告」
        self.assertNotIn("覆铜板与基材采购分析报告", fixed)
        self.assertIn("采购仪表盘", fixed)


if __name__ == "__main__":
    unittest.main()
