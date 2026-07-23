from fastmcp import FastMCP, Context

from mcp_server.http_utils import as_list, erp_get, tool_error

GROUP_NAME = "supplier"

# PCB / 电子元器件常见供应商中英文别名
_BRAND_ALIASES = {
    "立创": ["立创", "立创商城", "嘉立创", "LCSC", "lcsc"],
    "华强": ["华强", "华强电子网", "华强北"],
    "得捷": ["得捷", "Digi-Key", "DigiKey", "Digikey"],
    "贸泽": ["贸泽", "Mouser"],
    "板多多": ["板多多"],
    "1688": ["1688", "阿里巴巴", "阿里"],
}


def _search_keywords(name: str) -> list[str]:
    name = (name or "").strip()
    if not name:
        return []
    keys = [name]
    for brand, aliases in _BRAND_ALIASES.items():
        if brand in name or name in aliases:
            keys.extend(aliases)
            break
    seen = set()
    out = []
    for k in keys:
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def register_supplier_tools(mcp: FastMCP):
    """注册供应商分组的所有工具"""

    @mcp.tool(name=f"{GROUP_NAME}_query")
    async def query_suppliers(name: str, ctx: Context) -> list:
        """
        按名称模糊搜索 PCB/电子元器件供应商（自动尝试常见中英文别名并去重合并）。

        Args:
            name: 供应商名称（模糊查询），必填。如：立创、华强、Digi-Key、贸泽
        """
        try:
            merged = []
            seen_ids = set()
            for kw in _search_keywords(name):
                data = as_list(await erp_get(ctx, "/suppliers/search", params={"name": kw}))
                for row in data:
                    if not isinstance(row, dict):
                        continue
                    rid = row.get("id") or row.get("supplierCode") or row.get("name")
                    if rid in seen_ids:
                        continue
                    seen_ids.add(rid)
                    merged.append(row)
            return merged
        except Exception as e:
            return tool_error(e)
