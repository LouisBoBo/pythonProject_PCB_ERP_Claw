from typing import Optional

from fastmcp import FastMCP, Context

from mcp_server.http_utils import as_list, erp_get, tool_error

GROUP_NAME = "inventory"


def register_inventory_tools(mcp: FastMCP):
    """注册库存管理分组工具（含 PCB 批次 / MSL / 近效期）"""

    @mcp.tool(name=f"{GROUP_NAME}_warning")
    async def list_inventory_warnings(ctx: Context) -> list:
        """
        查询安全库存预警列表。
        返回当前库存低于安全库存的物料详情。

        无需传参。
        """
        try:
            data = await erp_get(ctx, "/inventory/warning")
            return as_list(data)
        except Exception as e:
            return tool_error(e)

    @mcp.tool(name=f"{GROUP_NAME}_lots")
    async def list_inventory_lots(part_id: int, ctx: Context) -> list:
        """
        查询指定物料的库存批次明细（lotNo、效期、MSL 开封时间等）。

        Args:
            part_id: 物料 ID（必填）
        """
        try:
            data = await erp_get(ctx, "/inventory/lots", params={"partId": part_id})
            return as_list(data)
        except Exception as e:
            return tool_error(e)

    @mcp.tool(name=f"{GROUP_NAME}_msl_warning")
    async def list_msl_warnings(ctx: Context) -> list:
        """
        查询 MSL（潮敏等级）开封超时预警批次。
        PCB 元器件仓储场景常用，无需传参。
        """
        try:
            data = await erp_get(ctx, "/inventory/msl-warning")
            return as_list(data)
        except Exception as e:
            return tool_error(e)

    @mcp.tool(name=f"{GROUP_NAME}_expiry_warning")
    async def list_expiry_warnings(
        within_days: Optional[int] = 30,
        ctx: Context = None,
    ) -> list:
        """
        查询近效期批次预警。

        Args:
            within_days: 多少天内到期，默认 30
        """
        params = {}
        if within_days is not None:
            params["withinDays"] = within_days
        try:
            data = await erp_get(ctx, "/inventory/expiry-warning", params=params or None)
            return as_list(data)
        except Exception as e:
            return tool_error(e)
