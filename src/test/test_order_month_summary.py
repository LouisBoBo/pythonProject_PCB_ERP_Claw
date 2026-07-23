"""order_month_summary：订单ID+编号+物料明细。"""

from __future__ import annotations

import unittest

from mcp_server.tools.order_tools import (
    aggregate_order_details,
    apply_order_headers,
    build_month_summary_markdown,
)


def _line(oid, supplier, subtotal, *, part_code, name, spec, qty, remark=None):
    return {
        "orderId": oid,
        "subtotal": subtotal,
        "quantity": qty,
        "remark": remark,
        "partDetail": {
            "partCode": part_code,
            "name": name,
            "specification": spec,
            "supplier": {"name": supplier},
        },
        "createTime": "2026-07-20T10:00:00",
    }


class OrderMonthSummaryTests(unittest.TestCase):
    def test_detail_lines_and_headers(self):
        lines = [
            _line(
                244,
                "立创商城",
                154.83,
                part_code="IC-TP4056",
                name="锂电池充电IC",
                spec="SOP-8",
                qty=397,
            ),
            _line(
                244,
                "立创商城",
                94.92,
                part_code="RC0603",
                name="厚膜电阻10K",
                spec="0603",
                qty=6,
            ),
            _line(
                256,
                "板多多",
                480,
                part_code="FOIL-ED35",
                name="电解铜箔35um",
                spec="ED-35UM",
                qty=10,
            ),
        ]
        agg = aggregate_order_details(lines)
        self.assertEqual(agg["uniqueOrderCount"], 2)
        self.assertEqual(len(agg["detailLines"]), 3)

        agg = apply_order_headers(
            agg,
            {
                244: {"orderNumber": "PO202600244", "status": 2},
                256: {"orderNumber": "PO202600256", "status": 3},
            },
        )
        self.assertEqual(agg["inProgressOrderCount"], 2)
        md = build_month_summary_markdown(
            period_label="2026年7月",
            start="2026-07-01",
            end="2026-07-22",
            dash_order_count=12,
            dash_completed=0,
            agg=agg,
        )
        self.assertIn("| 订单ID | 订单编号 | 物料编号 | 物料名称 | 物料规格 | 物料数量 |", md)
        self.assertIn("| 244 | PO202600244 | IC-TP4056 | 锂电池充电IC | SOP-8 | 397 |", md)
        self.assertIn("| 256 | PO202600256 | FOIL-ED35 | 电解铜箔35um | ED-35UM | 10 |", md)
        self.assertNotIn("| 订单号 |", md)
        # 按供应商在表前，表后只有结论
        supplier_at = md.index("**按供应商")
        table_at = md.index("| 订单ID |")
        conclusion_at = md.index("**结论：")
        self.assertLess(supplier_at, table_at)
        self.assertLess(table_at, conclusion_at)

    def test_status_filters_completed(self):
        lines = [
            _line(1, "立创商城", 10, part_code="A", name="a", spec="s", qty=1),
            _line(2, "板多多", 20, part_code="B", name="b", spec="s", qty=2),
        ]
        agg = aggregate_order_details(lines)
        agg = apply_order_headers(
            agg,
            {
                1: {"orderNumber": "PO1", "status": 4},  # 已入库
                2: {"orderNumber": "PO2", "status": 3},  # 采购中
            },
        )
        self.assertEqual(agg["inProgressOrderCount"], 1)
        self.assertEqual(agg["inProgressOrders"][0]["orderId"], 2)
        self.assertEqual(len(agg["inProgressDetailLines"]), 1)


if __name__ == "__main__":
    unittest.main()
