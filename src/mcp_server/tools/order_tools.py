import random
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

from fastmcp import FastMCP, Context

from mcp_server.http_utils import erp_get, tool_error_dict

GROUP_NAME = "order"

_STATUS_LABEL = {
    1: "待审核",
    2: "已审核",
    3: "采购中",
    4: "已入库",
    5: "已取消",
}


def _generate_order_number() -> str:
    """生成订单编号：PO + 年月日(8位) + 3位随机数字"""
    today = datetime.now().strftime("%Y%m%d")
    suffix = str(random.randint(0, 999)).zfill(3)
    return f"PO{today}{suffix}"


def _prepare_request(data: dict) -> dict:
    """填充默认值并序列化请求体：Decimal→float，date→ISO字符串"""
    if not data.get("orderNumber"):
        data["orderNumber"] = _generate_order_number()

    if not data.get("orderTime"):
        now = datetime.now()
        data["orderTime"] = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}"

    return _serialize_request(data)


def _serialize_request(data: dict) -> dict:
    """递归处理：Decimal → float，date/datetime → ISO 字符串"""
    for key, value in data.items():
        if isinstance(value, Decimal):
            data[key] = float(value)
        elif hasattr(value, "isoformat"):
            data[key] = value.isoformat()
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    _serialize_request(item)
        elif isinstance(value, dict):
            _serialize_request(value)
    return data


def _month_bounds(today: Optional[date] = None) -> tuple[str, str, str]:
    d = today or date.today()
    start = d.replace(day=1).isoformat()
    end = d.isoformat()
    label = f"{d.year}年{d.month}月"
    return start, end, label


def _supplier_name(row: dict) -> str:
    part = row.get("partDetail") if isinstance(row.get("partDetail"), dict) else {}
    sup = part.get("supplier") if isinstance(part.get("supplier"), dict) else {}
    name = (sup.get("name") or "").strip()
    if name:
        return name
    return "（未知供应商）"


def _line_cancelled(row: dict) -> bool:
    remark = str(row.get("remark") or "")
    return "已取消" in remark


def _part_fields(row: dict) -> dict:
    part = row.get("partDetail") if isinstance(row.get("partDetail"), dict) else {}
    return {
        "partCode": (part.get("partCode") or "").strip() or "-",
        "partName": (part.get("name") or "").strip() or "-",
        "specification": (part.get("specification") or part.get("model") or "").strip() or "-",
    }


def aggregate_order_details(lines: List[dict]) -> Dict[str, Any]:
    """按 orderId 去重汇总，并保留物料明细行。"""
    buckets: Dict[Any, dict] = {}
    detail_lines: List[dict] = []
    for row in lines or []:
        if not isinstance(row, dict):
            continue
        oid = row.get("orderId")
        if oid is None:
            continue
        if oid not in buckets:
            buckets[oid] = {
                "orderId": oid,
                "supplierVotes": defaultdict(int),
                "lineCount": 0,
                "totalAmount": 0.0,
                "cancelledLines": 0,
                "createTime": row.get("createTime"),
            }
        b = buckets[oid]
        b["lineCount"] += 1
        try:
            b["totalAmount"] += float(row.get("subtotal") or 0)
        except (TypeError, ValueError):
            pass
        b["supplierVotes"][_supplier_name(row)] += 1
        if _line_cancelled(row):
            b["cancelledLines"] += 1
        ct = row.get("createTime")
        if ct and (not b.get("createTime") or str(ct) < str(b["createTime"])):
            b["createTime"] = ct

        pf = _part_fields(row)
        try:
            qty = int(row.get("quantity") or 0)
        except (TypeError, ValueError):
            qty = row.get("quantity") or "-"
        try:
            subtotal = float(row.get("subtotal") or 0)
        except (TypeError, ValueError):
            subtotal = 0.0
        detail_lines.append(
            {
                "orderId": oid,
                "orderNumber": row.get("orderNumber") or "-",
                "partCode": pf["partCode"],
                "partName": pf["partName"],
                "specification": pf["specification"],
                "quantity": qty,
                "supplier": _supplier_name(row),
                "subtotal": round(subtotal, 2),
                "cancelled": _line_cancelled(row),
            }
        )

    orders: List[dict] = []
    by_supplier: Dict[str, int] = defaultdict(int)
    cancelled_orders = 0
    for oid in sorted(buckets.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x)):
        b = buckets[oid]
        votes = b["supplierVotes"]
        supplier = max(votes.items(), key=lambda kv: kv[1])[0] if votes else "（未知供应商）"
        all_cancelled = b["lineCount"] > 0 and b["cancelledLines"] == b["lineCount"]
        if all_cancelled:
            cancelled_orders += 1
        else:
            by_supplier[supplier] += 1
        orders.append(
            {
                "orderId": oid,
                "orderNumber": "-",
                "supplier": supplier,
                "lineCount": b["lineCount"],
                "totalAmount": round(b["totalAmount"], 2),
                "allLinesCancelled": all_cancelled,
                "createTime": b.get("createTime"),
                "status": None,
            }
        )

    active = [o for o in orders if not o["allLinesCancelled"]]
    return {
        "uniqueOrderCount": len(orders),
        "activeOrderCount": len(active),
        "cancelledOrderCount": cancelled_orders,
        "lineCount": sum(o["lineCount"] for o in orders),
        "orders": orders,
        "activeOrders": active,
        "detailLines": detail_lines,
        "bySupplier": dict(sorted(by_supplier.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


def apply_order_headers(
    agg: Dict[str, Any],
    headers: Dict[Any, dict],
) -> Dict[str, Any]:
    """把 /orders/get/{id} 的 orderNumber/status 填回汇总与明细。"""
    for o in agg.get("orders") or []:
        h = headers.get(o["orderId"]) or {}
        if h.get("orderNumber"):
            o["orderNumber"] = h["orderNumber"]
        if h.get("status") is not None:
            o["status"] = h["status"]
    for line in agg.get("detailLines") or []:
        h = headers.get(line["orderId"]) or {}
        if h.get("orderNumber"):
            line["orderNumber"] = h["orderNumber"]
        if h.get("status") is not None:
            line["orderStatus"] = h["status"]

    # 进行中：状态 1/2/3（待审核/已审核/采购中）；无状态则退回非整单取消
    in_prog_orders = []
    for o in agg.get("orders") or []:
        st = o.get("status")
        if st is not None:
            try:
                if int(st) in (1, 2, 3):
                    in_prog_orders.append(o)
            except (TypeError, ValueError):
                pass
        elif not o.get("allLinesCancelled"):
            in_prog_orders.append(o)

    in_prog_ids = {o["orderId"] for o in in_prog_orders}
    detail_active = [
        ln
        for ln in (agg.get("detailLines") or [])
        if ln["orderId"] in in_prog_ids and not ln.get("cancelled")
    ]
    by_supplier: Dict[str, int] = defaultdict(int)
    for o in in_prog_orders:
        by_supplier[o.get("supplier") or "（未知供应商）"] += 1

    agg = dict(agg)
    agg["inProgressOrders"] = in_prog_orders
    agg["inProgressOrderCount"] = len(in_prog_orders)
    agg["inProgressDetailLines"] = detail_active
    agg["bySupplier"] = dict(sorted(by_supplier.items(), key=lambda kv: (-kv[1], kv[0])))
    return agg


def _fmt_money(v: float) -> str:
    return f"¥{v:,.2f}"


def build_month_summary_markdown(
    *,
    period_label: str,
    start: str,
    end: str,
    dash_order_count: Optional[int],
    dash_completed: Optional[int],
    agg: Dict[str, Any],
) -> str:
    n_unique = int(agg.get("uniqueOrderCount") or 0)
    n_lines = int(agg.get("lineCount") or 0)
    n_cancelled = int(agg.get("cancelledOrderCount") or 0)

    in_prog_orders = agg.get("inProgressOrders")
    if in_prog_orders is None:
        in_prog_orders = agg.get("activeOrders") or []
    detail_rows = agg.get("inProgressDetailLines")
    if detail_rows is None:
        detail_rows = [
            ln
            for ln in (agg.get("detailLines") or [])
            if not ln.get("cancelled")
        ]

    # 优先用订单头状态统计；否则仪表盘本月−已完成；再否则有效单数
    if agg.get("inProgressOrderCount") is not None and any(
        o.get("status") is not None for o in (agg.get("orders") or [])
    ):
        in_progress = int(agg["inProgressOrderCount"])
        count_note = "口径：订单状态∈待审核/已审核/采购中"
    elif dash_order_count is not None and dash_completed is not None:
        try:
            in_progress = max(0, int(dash_order_count) - int(dash_completed))
        except (TypeError, ValueError):
            in_progress = int(agg.get("activeOrderCount") or 0)
        count_note = f"口径：仪表盘本月 {dash_order_count} − 已完成 {dash_completed}"
    else:
        in_progress = int(agg.get("activeOrderCount") or len(in_prog_orders))
        count_note = "口径：明细去重且非整单取消"

    lines = [
        f"**{period_label}采购订单（{start} ~ {end}）**",
        "",
        f"- **进行中**：**{in_progress}** 个（{count_note}）",
        f"- **区间订单合计**：{n_unique} 个（整单备注取消 {n_cancelled}；明细行 {n_lines}）",
        "",
    ]
    # 供应商汇总放表前，避免模型把表后说明粘进末格
    if agg.get("bySupplier"):
        lines.append("**按供应商（进行中订单）**")
        lines.append("")
        for name, cnt in agg["bySupplier"].items():
            lines.append(f"- {name}：{cnt} 单")
        lines.append("")
    lines.extend(
        [
            "> 下表为进行中订单的**物料明细**；订单编号来自 `/orders/get/{{id}}`。"
            "**禁止手改订单ID/编号/物料字段；禁止把表外说明写入单元格。**",
            "",
            "| 订单ID | 订单编号 | 物料编号 | 物料名称 | 物料规格 | 物料数量 | 供应商 | 小计 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for ln in detail_rows:
        lines.append(
            "| {oid} | {on} | {pc} | {pn} | {sp} | {qty} | {sup} | {amt} |".format(
                oid=ln.get("orderId", "-"),
                on=ln.get("orderNumber") or "-",
                pc=ln.get("partCode") or "-",
                pn=ln.get("partName") or "-",
                sp=ln.get("specification") or "-",
                qty=ln.get("quantity", "-"),
                sup=ln.get("supplier") or "-",
                amt=_fmt_money(float(ln.get("subtotal") or 0)),
            )
        )
    lines.append("")
    lines.append(
        f"**结论：本月正在进行的采购订单为 {in_progress} 个。**"
        "（请原样采用上述数字与表格，勿重新心算；结论必须在表外另起一段。）"
    )
    return "\n".join(lines)


def register_order_tools(mcp: FastMCP):
    """注册订单分组的所有工具"""

    @mcp.tool(name=f"{GROUP_NAME}_create")
    async def create_order(
        order_detail: List[dict],
        order_number: Optional[str] = None,
        total_amount: Optional[float] = None,
        status: Optional[int] = None,
        order_time: Optional[str] = None,
        expected_delivery_date: Optional[str] = None,
        actual_delivery_date: Optional[str] = None,
        created_by: Optional[int] = None,
        remark: Optional[str] = None,
        ctx: Context = None,
    ) -> dict:
        """
        创建采购订单（POST /orders/create）。

        orderNumber 不传则自动生成（规则：PO+年月日+3位随机数字）。
        orderTime 不传则默认当前时间（格式：yyyy-MM-ddTHH:mm:ss.SSS）。
        orderDetail 必填，至少包含一个明细项；每项需提供 partId、quantity、unitPrice。

        Args:
            order_detail: 订单明细列表，每项需提供 partId, quantity, unitPrice，可选 subtotal, remark
            order_number: 订单编号（唯一标识），不传则自动生成
            total_amount: 订单总金额，不传则自动根据明细计算
            status: 订单状态(1-待审核, 2-已审核, 3-采购中, 4-已入库, 5-已取消)，默认1
            order_time: 下单时间，格式 yyyy-MM-ddTHH:mm:ss.SSS，不传则默认当前时间
            expected_delivery_date: 预计交货日期，格式 yyyy-MM-dd
            actual_delivery_date: 实际交货日期，格式 yyyy-MM-dd
            created_by: 创建人 ID
            remark: 备注
        """
        http_client = ctx.request_context.lifespan_context.get("http_client")

        request_data = {}
        if order_number is not None:
            request_data["orderNumber"] = order_number
        if total_amount is not None:
            request_data["totalAmount"] = total_amount
        if status is not None:
            request_data["status"] = status
        if order_time is not None:
            request_data["orderTime"] = order_time
        if expected_delivery_date is not None:
            request_data["expectedDeliveryDate"] = expected_delivery_date
        if actual_delivery_date is not None:
            request_data["actualDeliveryDate"] = actual_delivery_date
        if created_by is not None:
            request_data["createdBy"] = created_by
        if remark is not None:
            request_data["remark"] = remark
        if order_detail is not None:
            normalized = []
            for item in order_detail:
                if not isinstance(item, dict):
                    continue
                row = dict(item)
                if "part_id" in row and "partId" not in row:
                    row["partId"] = row.pop("part_id")
                if "unit_price" in row and "unitPrice" not in row:
                    row["unitPrice"] = row.pop("unit_price")
                normalized.append(row)
            request_data["orderDetail"] = normalized

        request_data = _prepare_request(request_data)

        try:
            response = await http_client.post(
                "/orders/create",
                json=request_data
            )
            response.raise_for_status()
            result = response.json()

            if result.get("code") != 200:
                return {
                    "error": f"API error: code={result.get('code')}, message={result.get('message')}"
                }

            return result.get("data", {})
        except Exception as e:
            return {"error": str(e)}

    @mcp.tool(name=f"{GROUP_NAME}_update")
    async def update_order(
        order_id: int,
        order_detail: Optional[List[dict]] = None,
        order_number: Optional[str] = None,
        total_amount: Optional[float] = None,
        status: Optional[int] = None,
        order_time: Optional[str] = None,
        expected_delivery_date: Optional[str] = None,
        actual_delivery_date: Optional[str] = None,
        created_by: Optional[int] = None,
        remark: Optional[str] = None,
        ctx: Context = None,
    ) -> dict:
        """
        更新采购订单（PUT /orders/update/{id}）。

        Args:
            order_id: 订单 ID（路径参数，必填）
            order_detail: 订单明细列表（可选），每项需提供 partId, quantity, unitPrice
            order_number: 订单编号
            total_amount: 订单总金额
            status: 订单状态(1-待审核, 2-已审核, 3-采购中, 4-已入库, 5-已取消)
            order_time: 下单时间
            expected_delivery_date: 预计交货日期
            actual_delivery_date: 实际交货日期
            created_by: 创建人 ID
            remark: 备注
        """
        http_client = ctx.request_context.lifespan_context.get("http_client")

        request_data = {}
        if order_number is not None:
            request_data["orderNumber"] = order_number
        if total_amount is not None:
            request_data["totalAmount"] = total_amount
        if status is not None:
            request_data["status"] = status
        if order_time is not None:
            request_data["orderTime"] = order_time
        if expected_delivery_date is not None:
            request_data["expectedDeliveryDate"] = expected_delivery_date
        if actual_delivery_date is not None:
            request_data["actualDeliveryDate"] = actual_delivery_date
        if created_by is not None:
            request_data["createdBy"] = created_by
        if remark is not None:
            request_data["remark"] = remark
        if order_detail is not None:
            normalized = []
            for item in order_detail:
                if not isinstance(item, dict):
                    continue
                row = dict(item)
                if "part_id" in row and "partId" not in row:
                    row["partId"] = row.pop("part_id")
                if "unit_price" in row and "unitPrice" not in row:
                    row["unitPrice"] = row.pop("unit_price")
                normalized.append(row)
            request_data["orderDetail"] = normalized

        request_data = _prepare_request(request_data)

        try:
            response = await http_client.put(
                f"/orders/update/{order_id}",
                json=request_data
            )
            response.raise_for_status()
            result = response.json()

            if result.get("code") != 200:
                return {
                    "error": f"API error: code={result.get('code')}, message={result.get('message')}"
                }

            return result.get("data", {})
        except Exception as e:
            return {"error": str(e)}

    @mcp.tool(name=f"{GROUP_NAME}_search_details")
    async def search_order_details(
        part_name: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        ctx: Context = None,
    ) -> list:
        """
        搜索采购订单明细（原始行，可能很多）。

        **若用户问「有多少个订单 / 本月进行中」请改用 order_month_summary**，勿对本工具结果心算。

        Args:
            part_name: 物料名称（模糊查询），可选
            start_date: 开始日期（yyyy-MM-dd 格式），可选
            end_date: 结束日期（yyyy-MM-dd 格式），可选
        """
        http_client = ctx.request_context.lifespan_context.get("http_client")

        request_params = {}
        if part_name is not None:
            request_params["partName"] = part_name
        if start_date is not None:
            request_params["startDate"] = start_date
        if end_date is not None:
            request_params["endDate"] = end_date

        try:
            response = await http_client.get(
                "/orders/search-details",
                params=request_params
            )
            response.raise_for_status()
            result = response.json()

            if result.get("code") != 200:
                return [
                    f"API error: code={result.get('code')}, message={result.get('message')}"
                ]

            data = result.get("data", [])
            return data if isinstance(data, list) else ([data] if data else [])
        except Exception as e:
            return [f"查询失败: {e}"]

    @mcp.tool(name=f"{GROUP_NAME}_month_summary")
    async def order_month_summary(
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        ctx: Context = None,
    ) -> dict:
        """本月（或指定区间）采购订单汇总——回答「有多少个/进行中」必须用本工具。

        返回物料明细表（订单ID、订单编号、物料编号/名称/规格/数量）+ 进行中笔数。
        suggested_markdown 必须原样采用，禁止心算、禁止改字段。

        Args:
            start_date: 开始日期 YYYY-MM-DD；默认本月1日
            end_date: 结束日期 YYYY-MM-DD；默认今天
        """
        import asyncio

        try:
            start, end, label = _month_bounds()
            if start_date:
                start = start_date
            if end_date:
                end = end_date
                try:
                    ed = date.fromisoformat(end)
                    label = f"{ed.year}年{ed.month}月"
                except ValueError:
                    pass

            lines_raw = await erp_get(
                ctx,
                "/orders/search-details",
                params={"startDate": start, "endDate": end},
            )
            lines = lines_raw if isinstance(lines_raw, list) else ([lines_raw] if lines_raw else [])
            agg = aggregate_order_details(lines)

            # 补订单编号 / 状态
            order_ids = [o["orderId"] for o in (agg.get("orders") or [])]

            async def _fetch_header(oid: Any) -> tuple[Any, dict]:
                try:
                    data = await erp_get(ctx, f"/orders/get/{oid}")
                    return oid, data if isinstance(data, dict) else {}
                except Exception:
                    return oid, {}

            headers: Dict[Any, dict] = {}
            if order_ids:
                pairs = await asyncio.gather(*[_fetch_header(oid) for oid in order_ids])
                headers = {oid: data for oid, data in pairs}

            agg = apply_order_headers(agg, headers)

            dash_order = dash_completed = None
            try:
                dash = await erp_get(ctx, "/statistics/dashboard")
                mp = (dash or {}).get("monthPurchase") or {}
                if isinstance(mp, dict):
                    dash_order = mp.get("orderCount")
                    dash_completed = mp.get("completedCount")
            except Exception:
                pass

            in_progress = agg.get("inProgressOrderCount")
            if in_progress is None:
                if dash_order is not None and dash_completed is not None:
                    try:
                        in_progress = max(0, int(dash_order) - int(dash_completed))
                    except (TypeError, ValueError):
                        in_progress = agg["activeOrderCount"]
                else:
                    in_progress = agg["activeOrderCount"]

            md = build_month_summary_markdown(
                period_label=label,
                start=start,
                end=end,
                dash_order_count=dash_order if dash_order is not None else None,
                dash_completed=dash_completed if dash_completed is not None else None,
                agg=agg,
            )
            return {
                "period": {"start": start, "end": end, "label": label},
                "inProgressCount": in_progress,
                "dashboard": {
                    "orderCount": dash_order,
                    "completedCount": dash_completed,
                },
                "fromDetails": {
                    "uniqueOrderCount": agg["uniqueOrderCount"],
                    "activeOrderCount": agg["activeOrderCount"],
                    "cancelledOrderCount": agg["cancelledOrderCount"],
                    "inProgressOrderCount": agg.get("inProgressOrderCount"),
                    "lineCount": agg["lineCount"],
                    "bySupplier": agg["bySupplier"],
                    "orders": agg["orders"],
                    "detailLines": agg.get("inProgressDetailLines") or agg.get("detailLines"),
                },
                "statusLegend": _STATUS_LABEL,
                "note": "订单编号/状态来自 /orders/get/{id}；进行中=状态1/2/3",
                "suggested_markdown": md,
                "instruction": "向用户回复时必须原样使用 suggested_markdown，禁止手改订单ID/编号/物料字段。",
            }
        except Exception as e:
            return tool_error_dict(e)
