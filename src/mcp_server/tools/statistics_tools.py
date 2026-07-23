from typing import Optional

from fastmcp import FastMCP, Context

from mcp_server.http_utils import erp_get, tool_error_dict

GROUP_NAME = "stats"


def register_statistics_tools(mcp: FastMCP):
    """注册统计分析工具（PCB 采购分析）"""

    def _dashboard_markdown(data: dict) -> str:
        mp = data.get("monthPurchase") or {}
        if not isinstance(mp, dict):
            mp = {}
        amt = mp.get("totalAmount", "-")
        try:
            amt_s = f"¥{float(amt):,.2f}" if amt != "-" else "-"
        except (TypeError, ValueError):
            amt_s = str(amt)
        lines = [
            "## 📊采购仪表盘",
            "",
            "| 指标 | 数值 |",
            "|------|------|",
            f"| 物料总数 | {data.get('partCount', '-')} |",
            f"| 供应商数 | {data.get('supplierCount', '-')} |",
            f"| 客户数 | {data.get('customerCount', '-')} |",
            "",
            "### 本月",
            "",
            "| 指标 | 数值 |",
            "|------|------|",
            f"| 本月采购额 | {amt_s} |",
            f"| 本月订单数 | {mp.get('orderCount', '-')} |",
            f"| 已完成订单 | {mp.get('completedCount', '-')} |",
            "",
            "### ⚠️预警",
            "",
            "| 类型 | 数量 |",
            "|------|------|",
            f"| 近效期批次 | {data.get('expiryWarningLots', '-')} |",
            f"| MSL开封超时 | {data.get('mslWarningLots', '-')} |",
            "",
        ]
        return "\n".join(lines)

    def _monthly_markdown(rows: list) -> str:
        lines = [
            "### 📈月度采购趋势",
            "",
            "| 月份 | 采购额 (¥) | 订单数 |",
            "|------|------------|--------|",
        ]
        chart_data = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            month = r.get("month", "-")
            amt = r.get("totalAmount", 0)
            oc = r.get("orderCount", "-")
            try:
                amt_s = f"{float(amt):,.2f}"
                chart_data.append({"time": str(month), "value": float(amt)})
            except (TypeError, ValueError):
                amt_s = str(amt)
            lines.append(f"| {month} | ¥{amt_s} | {oc} |")
        lines.append("")
        lines.append(
            "【展示要求】必须再调用 `generate_visualization(chart_type=\"line\", "
            "chart_config={title:\"月度采购额趋势\", data: [...], axisXTitle:\"月份\", "
            "axisYTitle:\"采购额(¥)\"})` 用折线图展示；禁止「列1/列2」表，禁止把月度数据写进预警区。"
        )
        lines.append("")
        lines.append("chart_data_for_line=" + str(chart_data).replace("'", '"'))
        return "\n".join(lines)

    @mcp.tool(name=f"{GROUP_NAME}_dashboard")
    async def stats_dashboard(ctx: Context) -> dict:
        """
        获取采购仪表盘总览：物料数、供应商数、本月采购额/订单数、效期/MSL 预警数量等。
        无需传参。
        返回含 suggested_markdown：请原样采用其表格结构回复用户（可微调文案，勿改成列1/列2）。
        """
        try:
            data = await erp_get(ctx, "/statistics/dashboard")
            if not isinstance(data, dict):
                data = {"data": data}
            else:
                data = dict(data)
                data["suggested_markdown"] = _dashboard_markdown(data)
            return data
        except Exception as e:
            return tool_error_dict(e)

    @mcp.tool(name=f"{GROUP_NAME}_procurement")
    async def stats_procurement(
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        ctx: Context = None,
    ) -> dict:
        """
        采购分析报表（可按日期范围）。

        Args:
            start_date: 开始日期 YYYY-MM-DD，可选
            end_date: 结束日期 YYYY-MM-DD，可选
        """
        params = {}
        if start_date:
            params["startDate"] = start_date
        if end_date:
            params["endDate"] = end_date
        try:
            data = await erp_get(ctx, "/statistics/procurement", params=params or None)
            return data if isinstance(data, dict) else {"data": data}
        except Exception as e:
            return tool_error_dict(e)

    @mcp.tool(name=f"{GROUP_NAME}_monthly_trend")
    async def stats_monthly_trend(
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        ctx: Context = None,
    ) -> dict:
        """
        月度采购趋势。返回含 suggested_markdown（月份|采购额|订单数）与 chart_data_for_line。
        回复用户时：1）采用 suggested_markdown 表格；2）必须再调 generate_visualization(chart_type=line) 出折线图。

        Args:
            start_date: 开始日期 YYYY-MM-DD（参数名 startDateParam），可选
            end_date: 结束日期 YYYY-MM-DD（参数名 endDateParam），可选
        """
        params = {}
        if start_date:
            params["startDateParam"] = start_date
        if end_date:
            params["endDateParam"] = end_date
        try:
            data = await erp_get(ctx, "/statistics/monthly-trend", params=params or None)
            if isinstance(data, dict):
                rows = data.get("data")
                if isinstance(rows, list):
                    data = dict(data)
                    data["suggested_markdown"] = _monthly_markdown(rows)
                return data
            return {"data": data}
        except Exception as e:
            return tool_error_dict(e)

    @mcp.tool(name=f"{GROUP_NAME}_suppliers")
    async def stats_suppliers(ctx: Context) -> dict:
        """获取供应商维度统计。无需传参。"""
        try:
            data = await erp_get(ctx, "/statistics/suppliers")
            return data if isinstance(data, dict) else {"data": data}
        except Exception as e:
            return tool_error_dict(e)

    @mcp.tool(name=f"{GROUP_NAME}_parts")
    async def stats_parts(ctx: Context) -> dict:
        """获取产品/物料分类统计。无需传参。"""
        try:
            data = await erp_get(ctx, "/statistics/parts")
            return data if isinstance(data, dict) else {"data": data}
        except Exception as e:
            return tool_error_dict(e)

    @mcp.tool(name=f"{GROUP_NAME}_inventory")
    async def stats_inventory(ctx: Context) -> dict:
        """获取库存预警统计。无需传参。"""
        try:
            data = await erp_get(ctx, "/statistics/inventory")
            return data if isinstance(data, dict) else {"data": data}
        except Exception as e:
            return tool_error_dict(e)
