from typing import Optional

from fastmcp import FastMCP, Context

from mcp_server.http_utils import as_list, erp_get, tool_error

GROUP_NAME = "part"


def register_parts_tools(mcp: FastMCP):
    """注册物料（电子元器件/原材料）分组工具"""

    @mcp.tool(name=f"{GROUP_NAME}_query")
    async def query_parts(
        current: Optional[int] = 1,
        size: Optional[int] = 10,
        name: Optional[str] = None,
        category: Optional[str] = None,
        supplier_id: Optional[int] = None,
        ctx: Context = None,
    ) -> list:
        """
        分页查询 PCB/电子元器件与原材料物料列表。
        支持按名称模糊查询、按分类筛选、按供应商ID筛选。
        返回字段常含：partCode、mpn、manufacturer、packageType、msl、moq、leadTimeDays、rohs 等。

        Args:
            current: 当前页码，从1开始，默认1
            size: 每页大小，默认10
            name: 物料名称（模糊查询），可选。如：电阻、半固化片、STM32
            category: 分类（被动元件/主动元件/连接器与开关/PCB光板/覆铜板与基材/铜箔与辅材/锡膏助焊剂/药水与化学品），可选
            supplier_id: 供应商ID，可选
        """
        params = {}
        if current is not None:
            params["current"] = current
        if size is not None:
            params["size"] = size
        if name is not None:
            params["name"] = name
        if category is not None:
            params["category"] = category
        if supplier_id is not None:
            params["supplierId"] = supplier_id

        try:
            data = await erp_get(ctx, "/parts/page", params=params)
            if isinstance(data, dict):
                return as_list(data.get("records"))
            return as_list(data)
        except Exception as e:
            return tool_error(e)

    @mcp.tool(name=f"{GROUP_NAME}_search")
    async def search_parts(name: str, ctx: Context) -> list:
        """
        按名称搜索物料（元器件/光板/原材料）。
        与 part_query 不同，此接口直接搜索，name 为必填。
        可用中文品名或型号关键字；回复时优先展示 MPN、封装、MSL、MOQ、交期。

        Args:
            name: 物料名称或关键字（模糊查询），必填
        """
        try:
            data = await erp_get(ctx, "/parts/search", params={"name": name})
            return as_list(data)
        except Exception as e:
            return tool_error(e)

    @mcp.tool(name=f"{GROUP_NAME}_by_supplier")
    async def list_parts_by_supplier(supplier_id: int, ctx: Context) -> list:
        """
        根据供应商 ID 查询该供应商下的物料列表。

        Args:
            supplier_id: 供应商 ID（路径参数，必填）
        """
        try:
            data = await erp_get(ctx, f"/parts/supplier/{supplier_id}")
            return as_list(data)
        except Exception as e:
            return tool_error(e)

    @mcp.tool(name=f"{GROUP_NAME}_alternates")
    async def list_part_alternates(part_id: int, ctx: Context) -> list:
        """
        查询指定物料的替代料列表（含替代料详情）。
        用于缺料、涨价或交期风险时的替代方案分析。

        Args:
            part_id: 物料 ID（路径参数，必填）
        """
        try:
            data = await erp_get(ctx, f"/parts/{part_id}/alternates")
            return as_list(data)
        except Exception as e:
            return tool_error(e)
