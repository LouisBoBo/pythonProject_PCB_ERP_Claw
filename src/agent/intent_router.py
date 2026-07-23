"""用户意图硬分流（单一真相源）——按**语义**判断，不要求用户会说「查一下」。

原则：
1. 用户口吻多变；只要语义是查/改 ERP 业务数据，就必须走工具，禁止当闲聊。
2. 深度报告类（分析/报告/比价…）仍优先于仪表盘，避免覆铜板报告被打成 stub。
3. 拿不准时：有业务域信号 → 快速查询（调工具）；仅纯寒暄 → 闲聊。
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Iterable, Optional


class Intent(str, Enum):
    DEEP_ANALYSIS = "deep_analysis"
    QUICK_LOOKUP = "quick_lookup"
    ORDER = "order"
    CHAT = "chat"


# 深度分析：写报告 / 比价评估（优先于快速查询）
_DEEP_KEYWORDS = (
    "分析报告",
    "采购分析",
    "深度分析",
    "综合评估",
    "替代方案",
    "输出一份",
    "生成一份",
    "写一份",
    "出一份",
    "出个报告",
    "做一份报告",
    "对比报告",
    "比价报告",
    "分析",
    "对比",
    "报告",
    "比价",
    "评估",
    "建议",
    "推荐",
    "行情",
    "策略",
)

# 纯寒暄 / 能力说明（且无业务域时才算闲聊）
_CHAT_ONLY = (
    "你好",
    "在吗",
    "嗨",
    "hello",
    "hi",
    "你能做什么",
    "你有哪些功能",
    "你是谁",
    "谢谢",
    "多谢",
    "辛苦了",
)

# 业务域信号：实体 / 状态 / 指标 / 渠道 / 品类（语义指纹，非口令）
_BUSINESS_DOMAIN = (
    # 单据与动作对象
    "采购订单",
    "订单",
    "采购单",
    "订单明细",
    "PO",
    "po",
    # 主数据
    "供应商",
    "物料",
    "料号",
    "MPN",
    "mpn",
    "库存",
    "替代料",
    "物流",
    "交期",
    "单价",
    "金额",
    "采购额",
    # 看板
    "仪表盘",
    "月度趋势",
    "采购统计",
    "统计",
    "预警",
    "近效期",
    "MSL",
    "msl",
    "MOQ",
    "moq",
    # 状态（口语）
    "待审核",
    "已审核",
    "采购中",
    "已入库",
    "已取消",
    "进行中",
    "正在进行",
    "未完成",
    "没做完",
    "还没完",
    "在途",
    "部分到货",
    # 时间窗口语
    "本月",
    "这个月",
    "上月",
    "本周",
    "这周",
    "今天",
    "七月",
    "七月份",
    # 常见渠道/品类（用户常直接说名字）
    "立创",
    "华强",
    "得捷",
    "Digi-Key",
    "digikey",
    "贸泽",
    "Mouser",
    "板多多",
    "覆铜板",
    "铜箔",
    "半固化",
    "阻焊",
    "PCB",
    "pcb",
    "LDO",
    "电阻",
    "电容",
)

# 询问/索取信息的语义（可与业务域组合，也可单独加强问句）
_INFO_SEEKING = (
    "有多少",
    "多少个",
    "多少笔",
    "多少单",
    "几个",
    "几笔",
    "几单",
    "几张",
    "是多少",
    "哪些",
    "怎么样",
    "怎样了",
    "如何",
    "什么状态",
    "什么情况",
    "还有没有",
    "有没有",
    "还剩",
    "帮我看",
    "帮我查",
    "麻烦看",
    "看下",
    "看一下",
    "查一下",
    "查查",
    "查询",
    "搜索",
    "列出",
    "说说",
    "告诉我",
    "给我",
    "汇总",
    "统计下",
    "数一下",
)

# 下单动作（正则，避免「查一下采购单」假命中「下采购单」）
_ORDER_ACTION_RE = re.compile(
    r"(下一单|(?<![一查看列搜])下单|创建订单|修改订单|更新订单|取消订单|"
    r"(?<!一)下采购单|下个采购单|帮我下|来一单)"
)


def _as_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                parts.append(str(part.get("text", "")))
            else:
                parts.append(str(part))
        return " ".join(parts).strip()
    return str(content).strip()


def latest_user_text(messages: Optional[Iterable[Any]]) -> str:
    """从对话消息里取最后一条用户文本。"""
    if not messages:
        return ""
    last = ""
    for msg in messages:
        msg_type = getattr(msg, "type", None)
        if msg_type == "human":
            last = _as_text(getattr(msg, "content", ""))
        elif isinstance(msg, dict) and msg.get("role") in ("user", "human"):
            last = _as_text(msg.get("content", ""))
    return last


def _has_business_domain(text: str) -> bool:
    t = text or ""
    if any(k in t for k in _BUSINESS_DOMAIN):
        return True
    # 订单号 / 金额等弱信号
    if re.search(r"\bPO\s*\d+", t, re.I):
        return True
    if re.search(r"¥\s*[\d,]+", t) or re.search(r"\d+\s*单", t):
        return True
    return False


def _is_info_seeking(text: str) -> bool:
    t = text or ""
    if any(k in t for k in _INFO_SEEKING):
        return True
    if "？" in t or "?" in t:
        return True
    return False


def _is_pure_social(text: str) -> bool:
    """短寒暄/致谢/问能力，且几乎不含业务域。"""
    t = (text or "").strip()
    if not t:
        return True
    compact = t.lower().replace(" ", "")
    if _has_business_domain(t):
        return False
    if any(p.replace(" ", "").lower() in compact for p in _CHAT_ONLY):
        # 允许「你好」单独；若很长且像提问则不算纯闲聊
        return len(t) <= 40
    return False


def _is_order_action(text: str) -> bool:
    """创建/修改类下单；排除查询句。"""
    if _ORDER_ACTION_RE.search(text or ""):
        return True
    if "采购单" in text and any(
        k in text for k in ("创建", "修改", "更新", "下一单", "来一单", "帮我下")
    ):
        return True
    return False


def _wants_deep_analysis(text: str) -> bool:
    """深度分析语义；「建议下一单」等已由下单动作优先拦截。"""
    return any(k in text for k in _DEEP_KEYWORDS)


def classify_intent(user_message: str) -> Intent:
    """语义分流：下单动作 > 深度分析 > 业务查询 > 纯闲聊。

    默认偏向「能查就查」：只要话里有采购业务域，即视为快速查询。
    """
    text = (user_message or "").strip()
    if not text:
        return Intent.CHAT

    if _is_order_action(text):
        return Intent.ORDER

    if _wants_deep_analysis(text):
        return Intent.DEEP_ANALYSIS

    # 业务域 → 快速查询（不要求用户会说「查一下」）
    if _has_business_domain(text):
        return Intent.QUICK_LOOKUP

    # 索取信息的问句（即使实体词没命中词表，也优先尝试查）
    if _is_info_seeking(text) and len(text) >= 4 and not _is_pure_social(text):
        return Intent.QUICK_LOOKUP

    if _is_pure_social(text):
        return Intent.CHAT

    # 拿不准：短句偏闲聊，稍长问句偏查询
    if len(text) <= 8:
        return Intent.CHAT
    return Intent.QUICK_LOOKUP


def is_quick_lookup(user_message: str) -> bool:
    return classify_intent(user_message) == Intent.QUICK_LOOKUP


def is_deep_analysis(user_message: str) -> bool:
    return classify_intent(user_message) == Intent.DEEP_ANALYSIS


def routing_notice(user_message: str) -> str:
    """注入给主 Agent 的本轮强制裁定（勿向用户复述）。"""
    intent = classify_intent(user_message)
    preview = (user_message or "").strip().replace("\n", " ")
    if len(preview) > 80:
        preview = preview[:80] + "…"

    semantic_hint = (
        "【语义原则·强制】用户不会按固定口令说话。"
        "理解其真实意图：问数量/状态/明细/库存/供应商 = 查数据；"
        "要报告/比价/策略 = 深度分析；要创建/改单 = 下单。"
        "禁止要求用户改口令，禁止说「没有接口请自己去系统筛」。"
    )

    if intent == Intent.DEEP_ANALYSIS:
        return (
            "【本轮分流裁定·强制·勿向用户复述】\n"
            f"intent={intent.value}\n"
            f"用户原话摘要：{preview or '(空)'}\n"
            f"{semantic_hint}\n"
            "动作：必须立即 task 委派 procurement-analyst，description 含【任务模式】深度分析。\n"
            "禁止：主 Agent 自己调 stats_dashboard 当最终答复；禁止仪表盘 stub 代替完整报告。"
        )
    if intent == Intent.ORDER:
        return (
            "【本轮分流裁定·强制·勿向用户复述】\n"
            f"intent={intent.value}\n"
            f"用户原话摘要：{preview or '(空)'}\n"
            f"{semantic_hint}\n"
            "动作：委派 procurement-order；禁止当成分析报告。"
        )
    if intent == Intent.QUICK_LOOKUP:
        return (
            "【本轮分流裁定·强制·勿向用户复述】\n"
            f"intent={intent.value}\n"
            f"用户原话摘要：{preview or '(空)'}\n"
            f"{semantic_hint}\n"
            "动作：立刻调用 ERP 工具作答，禁止 task 委派，禁止读偏好。\n"
            "问订单数量/进行中/本月有多少单 → **只调 order_month_summary**，原样贴 suggested_markdown；\n"
            "禁止用 order_search_details 心算笔数或改供应商。\n"
            "供应商/物料/库存/MSL/替代料 → 对应 query；仪表盘/趋势 → stats_* + 折线图。"
        )
    return (
        "【本轮分流裁定·强制·勿向用户复述】\n"
        f"intent={intent.value}\n"
        f"用户原话摘要：{preview or '(空)'}\n"
        f"{semantic_hint}\n"
        "动作：可直接寒暄回复；若你判断语义其实是查 ERP，仍必须改调工具，不要教用户改说法。"
    )
