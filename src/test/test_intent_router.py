"""意图硬分流回归：语义优先，兼容多变口吻。"""

from __future__ import annotations

import unittest

from agent.intent_router import Intent, classify_intent, is_deep_analysis, is_quick_lookup


class IntentRouterTests(unittest.TestCase):
    def test_ccl_report_is_deep(self):
        q = "输出一份覆铜板采购分析报告"
        self.assertEqual(classify_intent(q), Intent.DEEP_ANALYSIS)
        self.assertTrue(is_deep_analysis(q))
        self.assertFalse(is_quick_lookup(q))

    def test_write_report_variants(self):
        for q in (
            "写一份LDO采购分析报告",
            "生成一份半固化片采购报告",
            "出一份比价报告",
            "对比立创和华强电子网的LDO，给出建议",
        ):
            self.assertEqual(classify_intent(q), Intent.DEEP_ANALYSIS, q)

    def test_dashboard_is_quick(self):
        for q in (
            "本月采购仪表盘",
            "看看月度趋势",
            "查一下立创相关供应商",
            "库存预警和MSL",
        ):
            self.assertEqual(classify_intent(q), Intent.QUICK_LOOKUP, q)

    def test_natural_order_count_is_quick(self):
        for q in (
            "本月正在进行的采购订单有多少个？",
            "本月采购订单有多少笔",
            "正在进行的订单几个",
            "这个月待审核订单多少单",
            "帮我看看还有几单没做完",
            "七月份进行中的 PO 数量呢",
            "现在跑着的采购单啥情况",
        ):
            self.assertEqual(classify_intent(q), Intent.QUICK_LOOKUP, q)

    def test_colloquial_supplier_stock(self):
        for q in (
            "立创还有货吗",
            "铜箔库存怎么样了",
            "板多多交期多久",
        ):
            self.assertEqual(classify_intent(q), Intent.QUICK_LOOKUP, q)

    def test_order_intent(self):
        q = "下一单：某物料 1000 个，供应商立创"
        self.assertEqual(classify_intent(q), Intent.ORDER)

    def test_order_query_not_create(self):
        self.assertEqual(
            classify_intent("查一下采购单明细"),
            Intent.QUICK_LOOKUP,
        )

    def test_pure_chat(self):
        for q in ("你好", "在吗", "你能做什么", "谢谢"):
            self.assertEqual(classify_intent(q), Intent.CHAT, q)

    def test_report_beats_dashboard_wording(self):
        q = "根据仪表盘数据输出一份覆铜板采购分析报告"
        self.assertEqual(classify_intent(q), Intent.DEEP_ANALYSIS)


if __name__ == "__main__":
    unittest.main()
