"""出图前时间序列排序：多系列折线不得缠线。"""

from __future__ import annotations

import unittest

from agent.tools.chart_generator import normalize_chart_config_for_render


class ChartNormalizeTests(unittest.TestCase):
    def test_line_sorts_by_time_across_groups(self):
        # 复现用户图：先堆板多多再堆 1688 → 轴尾出现更早月份
        cfg = {
            "title": "覆铜板 FR4 1.6mm 双渠道成交价格趋势",
            "axisXTitle": "年月",
            "axisYTitle": "成交单价 (¥)",
            "data": [
                {"time": "2025-03", "value": 80, "group": "板多多"},
                {"time": "2025-08", "value": 85, "group": "板多多"},
                {"time": "2026-07", "value": 97.63, "group": "板多多"},
                {"time": "2025-06", "value": 79.68, "group": "1688工业品"},
                {"time": "2025-09", "value": 82, "group": "1688工业品"},
                {"time": "2025-12", "value": 87.9, "group": "1688工业品"},
                {"time": "2026-07", "value": 95, "group": "1688工业品"},
            ],
        }
        out = normalize_chart_config_for_render("line", cfg)
        times = [d["time"] for d in out["data"]]
        self.assertEqual(times, sorted(times))
        # 同月两系列相邻
        self.assertEqual(out["data"][0]["time"], "2025-03")
        self.assertEqual(out["data"][-1]["time"], "2026-07")
        self.assertNotEqual(times[-1], "2025-06")

    def test_dual_axes_reorders_series_with_categories(self):
        cfg = {
            "categories": ["2026-01", "2025-06", "2025-12"],
            "series": [
                {"type": "column", "data": [1, 2, 3]},
                {"type": "line", "data": [10, 20, 30]},
            ],
        }
        out = normalize_chart_config_for_render("dual_axes", cfg)
        self.assertEqual(out["categories"], ["2025-06", "2025-12", "2026-01"])
        self.assertEqual(out["series"][0]["data"], [2, 3, 1])
        self.assertEqual(out["series"][1]["data"], [20, 30, 10])

    def test_pie_untouched(self):
        cfg = {"data": [{"category": "A", "value": 1}, {"category": "B", "value": 2}]}
        out = normalize_chart_config_for_render("pie", cfg)
        self.assertEqual(out["data"], cfg["data"])


if __name__ == "__main__":
    unittest.main()
