"""
子 Agent 中间件配置。

提供标准中间件的工厂函数，在创建 Agent 时注入。
"""

from deepagents.middleware.summarization import (
    create_summarization_tool_middleware,
)
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ToolCallLimitMiddleware,
)

from agent.middlewares.ensure_tool_call_pairs import EnsureToolCallPairsMiddleware
from agent.middlewares.skip_slow_report_write import SkipSlowReportWriteMiddleware
from agent.middlewares.analysis_report_phase import AnalysisReportPhaseMiddleware


def create_analyst_middleware(model, backend) -> list:
    """
    为 procurement-analyst 子 Agent 创建中间件列表。

    包含:
    - AnalysisReportPhaseMiddleware: 先写完表/图，再 emit_procurement_report 成稿
    - SkipSlowReportWriteMiddleware: 跳过慢速沙箱写报告，避免卡住前端
    - SummarizationToolMiddleware: 阶段完成后主动压缩上下文
    - ModelCallLimitMiddleware: 防止无限循环（最多 50 次模型调用）
    - ToolCallLimitMiddleware: 防止工具调用爆炸（最多 200 次）
    - EnsureToolCallPairsMiddleware: 摘要后补齐悬空 tool_calls（避免 LLM 400）
    """
    return [
        AnalysisReportPhaseMiddleware(),
        SkipSlowReportWriteMiddleware(),
        create_summarization_tool_middleware(model, backend),
        ModelCallLimitMiddleware(run_limit=50),
        ToolCallLimitMiddleware(run_limit=200),
        EnsureToolCallPairsMiddleware(),
    ]


def create_order_middleware() -> list:
    """
    为 procurement-order 子 Agent 创建中间件列表。

    订单操作通常是简单 API 调用，不需要摘要工具，
    只需调用限制防止异常循环。

    Returns:
        中间件实例列表
    """
    return [
        ModelCallLimitMiddleware(run_limit=20),
        ToolCallLimitMiddleware(run_limit=50),
        EnsureToolCallPairsMiddleware(),
    ]
