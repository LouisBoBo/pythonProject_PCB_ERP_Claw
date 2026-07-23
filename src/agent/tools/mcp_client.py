"""
MCP 工具客户端。

在 Agent 启动时连接所有 MCP Server，获取全部 MCP 工具，
并按分组筛选后分配给不同的子 Agent。
"""

from typing import List, Tuple

from langchain_mcp_adapters.client import MultiServerMCPClient

from agent.settings import settings

# 工具分组规则（前缀匹配）
ANALYST_TOOL_PREFIXES = ("supplier_", "part_", "inventory_", "stats_", "logistics_")
ORDER_TOOL_PREFIXES = ("order_",)
CHART_TOOL_PREFIXES = ("generate_",)


def default_mcp_server_config() -> dict:
    headers = {}
    if settings.mcp_api_key:
        headers["Authorization"] = f"Bearer {settings.mcp_api_key}"

    erp: dict = {
        "url": settings.mcp_erp_url,
        "transport": "streamable_http",
    }
    analysis: dict = {
        "url": settings.mcp_analysis_url,
        "transport": "streamable_http",
    }
    if headers:
        erp["headers"] = headers
        analysis["headers"] = dict(headers)

    return {"erp-api": erp, "analysis": analysis}


# 兼容旧引用
MCP_SERVER_CONFIG = default_mcp_server_config()


async def load_mcp_tools(
    server_config: dict | None = None,
) -> Tuple[List, List, List, List]:
    """
    连接到所有 MCP Server，加载全部工具并分组。

    单个 Server 失败时：若 ALLOW_DEGRADED_START=true 则跳过该 Server，返回已加载工具。
    """
    if server_config is None:
        server_config = default_mcp_server_config()

    print("[INFO] 正在连接 MCP Server...")
    mcp_client = MultiServerMCPClient(server_config)

    erp_tools: List = []
    analysis_tools: List = []

    try:
        erp_tools = await mcp_client.get_tools(server_name="erp-api")
        print(f"[INFO] 已从 ERP MCP Server 加载 {len(erp_tools)} 个工具")
    except Exception as e:
        print(f"[WARNING] ERP MCP 加载失败: {e}")
        if settings.require_mcp and not settings.allow_degraded_start:
            raise
        print("[WARNING] 以降级模式继续（无 ERP 业务工具）")

    try:
        analysis_tools = await mcp_client.get_tools(server_name="analysis")
        print(
            f"[INFO] 已从魔塔社区 MCP Server 加载 {len(analysis_tools)} 个工具（可视化+其他）"
        )
    except Exception as e:
        print(f"[WARNING] 图表 MCP 加载失败: {e}")
        if not settings.allow_degraded_start:
            raise
        print("[WARNING] 以降级模式继续（无图表工具）")

    all_tools = list(erp_tools) + list(analysis_tools)

    analyst_tools = [
        t for t in erp_tools if t.name.startswith(ANALYST_TOOL_PREFIXES)
    ]
    order_tools = [
        t for t in erp_tools if t.name.startswith(ORDER_TOOL_PREFIXES)
    ]
    chart_tools = [
        t for t in analysis_tools if t.name.startswith(CHART_TOOL_PREFIXES)
    ]

    print(
        f"[INFO] 工具分组完成: "
        f"分析类 {len(analyst_tools)} 个, "
        f"订单类 {len(order_tools)} 个, "
        f"图表类 {len(chart_tools)} 个"
    )

    return all_tools, analyst_tools, order_tools, chart_tools
