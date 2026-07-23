from fastmcp import FastMCP, Context

from mcp_server.http_utils import as_list, erp_get, tool_error

GROUP_NAME = "logistics"


def register_logistics_tools(mcp: FastMCP):
    """注册物流查询工具（分析/交期场景，只读）"""

    @mcp.tool(name=f"{GROUP_NAME}_by_order")
    async def logistics_by_order(order_id: int, ctx: Context) -> list:
        """
        根据采购订单 ID 查询物流信息（承运商、运单号、发货/到货时间、状态）。

        Args:
            order_id: 采购订单 ID（必填）
        """
        try:
            data = await erp_get(ctx, f"/logistics/order/{order_id}")
            return as_list(data)
        except Exception as e:
            return tool_error(e)
