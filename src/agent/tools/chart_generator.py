"""
可视化生成工具（合并入口）。

将魔塔社区 MCP 的 26 个 generate_* 可视化工具合并为 1 个 generate_visualization，
通过 chart_type 参数路由到对应的底层 MCP 工具，大幅减少子 Agent 的工具列表。

非可视化工具（如 generate_spreadsheet）不会被合并，作为独立工具返回。

策略（方案 A）：
  - 工具描述仅含紧凑速查表（~800 tokens），列出 chart_type → 数据模式 → 特殊参数
  - 完整参数 schema 写入沙箱 /skills/procurement/chart_params.md
  - Agent 不确定参数时先 read_file 参考文件，确认后再调用 generate_visualization
  - 支持循环多次调用：读一次参考文件 → 多次调用不同 chart_type

使用方式:
    from agent.tools.chart_generator import create_generate_chart_tool

    generate_visualization, other_tools = create_generate_chart_tool(chart_mcp_tools)
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.tools import tool

# 年月类横轴：用于判断是否应按时间排序
_TIME_LIKE_RE = re.compile(r"^20\d{2}[-/]?\d{1,2}([-/]\d{1,2})?$")


def _time_sort_key(raw: Any) -> tuple:
    """把 time/年月 转成可比较键；非法值靠后。"""
    s = str(raw or "").strip()
    if not s:
        return (1, "")
    m = re.match(r"^(20\d{2})[-/]?(\d{1,2})(?:[-/](\d{1,2}))?$", s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        day = int(m.group(3) or 1)
        return (0, f"{y:04d}-{mo:02d}-{day:02d}")
    return (1, s)


def normalize_chart_config_for_render(chart_type: str, chart_config: dict) -> dict:
    """出图前规范化：时间序列按年月全局排序，避免多系列折线缠线。

    根因：模型常按 group 拼接 data（先全部板多多、再全部 1688），
    魔塔按首次出现顺序建类目 → 轴尾再出现 2025-06 等旧月，折线回头。
    """
    if not isinstance(chart_config, dict):
        return chart_config
    cfg = copy.deepcopy(chart_config)
    ctype = (chart_type or "").strip().lower()

    data = cfg.get("data")
    if ctype in {"line", "area"} and isinstance(data, list) and data:
        rows = [d for d in data if isinstance(d, dict)]
        if rows and any(
            _TIME_LIKE_RE.match(str(d.get("time") or d.get("x") or "").strip())
            for d in rows[: min(5, len(rows))]
        ):
            rows.sort(
                key=lambda d: (
                    _time_sort_key(d.get("time") or d.get("x")),
                    str(d.get("group") or ""),
                )
            )
            cfg["data"] = rows

    # dual_axes: categories + 各 series.data 同步按时间重排
    cats = cfg.get("categories")
    series = cfg.get("series")
    if (
        ctype == "dual_axes"
        and isinstance(cats, list)
        and cats
        and isinstance(series, list)
        and all(_TIME_LIKE_RE.match(str(c).strip()) for c in cats)
    ):
        indexed = list(enumerate(cats))
        indexed.sort(key=lambda iv: _time_sort_key(iv[1]))
        order = [i for i, _ in indexed]
        cfg["categories"] = [cats[i] for i in order]
        new_series = []
        for s in series:
            if not isinstance(s, dict):
                new_series.append(s)
                continue
            s2 = dict(s)
            vals = s2.get("data")
            if isinstance(vals, list) and len(vals) == len(cats):
                s2["data"] = [vals[i] for i in order]
            new_series.append(s2)
        cfg["series"] = new_series

    return cfg

# 有效的可视化后缀
_CHART_SUFFIXES = ("_chart",)
_KEEP_SUFFIXES = ("_map", "_diagram", "_graph")

# chart_type → 使用场景映射（供 system_prompt 引用，共 26 种）
CHART_TYPE_GUIDE: Dict[str, str] = {
    # === 标准图表（19 种）===
    "area": "数据随时间变化趋势，如库存量变化",
    "bar": "供应商价格横向分类对比",
    "boxplot": "多类别数据分布对比（箱线图），如供应商交货周期分布",
    "column": "各物料采购量/金额纵向对比",
    "dual_axes": "价格+数量双轴复合分析（柱+线）",
    "funnel": "转化漏斗，如采购流程各环节转化率",
    "histogram": "价格/交货周期数值分布频率",
    "line": "价格/订单量时间趋势",
    "liquid": "单一百分比指标（水波图），如采购完成率、预算执行率",
    "organization": "组织架构层级关系",
    "pie": "采购金额按分类/供应商占比",
    "radar": "供应商多维度综合评分（价格、质量、交期、服务）",
    "sankey": "数据流向/转化（桑基图），如物料从供应商到仓库流转",
    "scatter": "价格-质量二维相关性分析",
    "treemap": "采购金额层级占比（矩形树图）",
    "venn": "集合交集关系（韦恩图），如供应商与物料交叉分析",
    "violin": "数据分布密度（小提琴图），比箱线图展示更详细分布形态",
    "waterfall": "累计增减变化（瀑布图），如采购成本逐项构成",
    "word_cloud": "物料名称/供应商高频分析词云",
    # === 地图（3 种）===
    "district_map": "中国行政区划数据分布，如各省/市采购额分布",
    "path_map": "路线规划展示，如物流配送路线",
    "pin_map": "兴趣点位置分布，如供应商/仓库地理位置",
    # === 图表/关系图（3 种）===
    "fishbone_diagram": "质量问题根因分析（鱼骨图）",
    "flow_diagram": "采购审批/业务流程步骤展示",
    "network_graph": "供应商-物料关系网络拓扑",
    # === 思维导图（1 种）===
    "mind_map": "采购策略/产品架构结构化梳理",
}


# ---- 紧凑速查表：chart_type → 数据模式 + 特殊参数（用于工具描述，~800 tokens） ----

_COMPACT_TABLE = """
## Chart Type Quick Reference

**通用可选参数（几乎所有图表）:** `width`(默认600), `height`(默认400), `title`, `theme`("default"|"academy"|"dark"), `style`({backgroundColor, palette, texture})

### category-value 模式
| chart_type | data: [{...}] | 特有可选参数 |
|-----------|------|---------|
| bar | `{category, value}` | group(bool), stack(bool) |
| column | `{category, value}` | group(bool), stack(bool) |
| pie | `{category, value}` | innerRadius(0-1, 环形图) |
| funnel | `{category, value}` | — |
| treemap | `{name, value, children?}` | — |
| word_cloud | `{text, value}` | — |

### time-value 模式
| chart_type | data: [{...}] | 特有可选参数 |
|-----------|------|---------|
| line | `{time, value, group?}` | style.lineWidth |
| area | `{time, value, group?}` | stack(bool) |

### 分布/统计模式
| chart_type | data: [{...}] | 特有可选参数 |
|-----------|------|---------|
| boxplot | `{category, value, group?}` | style.startAtZero |
| violin | `{category, value, group?}` | style.startAtZero |
| histogram | `[number, ...]` (纯数字数组) | binNumber(int) |
| scatter | `{x, y, group?}` | — |

### 多维度/流向/集合
| chart_type | data: [{...}] | 特有可选参数 |
|-----------|------|---------|
| radar | `{name, value, group?}` | style.lineWidth |
| sankey | `{source, target, value}` | nodeAlign("left"&#124;"right"&#124;"center"&#124;"justify") |
| venn | `{value, sets: [str], label?}` | — |
| waterfall | `{category, value?, isIntermediateTotal?, isTotal?}` | style.palette({positiveColor, negativeColor, totalColor}) |
| dual_axes | 见下方说明 | — |

### 特殊图表（非 data 驱动或特殊结构）
| chart_type | 核心参数 | 说明 |
|-----------|---------|------|
| liquid | **`percent`**(0-1, 必填) | 不是 data! shape: "circle"\|"rect"\|"pin"\|"triangle" |
| organization | `data: {name, description?, children: [{name, description?, children: [...]}]}` | 层级树, orient: "vertical"\|"horizontal" |
| mind_map | `data: {name, children: [{name, children: [...]}]}` | 层级树, 最大深度3 |
| fishbone_diagram | `data: {name, children: [{name, children: [...]}]}` | 层级树, 最大深度3 |
| flow_diagram | `data: {nodes: [{name}], edges: [{source, target, name?}]}` | 节点+边 |
| network_graph | `data: {nodes: [{name}], edges: [{source, target, name?}]}` | 节点+边 |

### dual_axes 特殊格式
```
chart_config = {
  "categories": ["2015", "2016", "2017"],
  "series": [
    {"type": "column", "data": [91.9, 99.1, 101.6], "axisYTitle": "销售额"},
    {"type": "line", "data": [0.055, 0.06, 0.062], "axisYTitle": "利润率"}
  ]
}
// 注意: line 的 data 建议 < 1 (表示比率)
```

### 地图
| chart_type | 核心参数 | 说明 |
|-----------|---------|------|
| district_map | **`title`**(必填) + `data: {name, dataType?, dataLabel?, dataValue?, dataValueUnit?, subdistricts?, showAllSubdistricts?}` | 中国行政区划, 见参考文件 |
| pin_map | **`title`**(必填) + `data: [str, ...]` | POI 名称数组, 可选 markerPopup |
| path_map | **`title`**(必填) + `data: [{data: [str, ...]}]` | 路线数组, 每组是一条路线 |

> **不确定 chart_config 的具体字段和格式时，先 `read_file("/skills/procurement/chart_params.md")` 查看完整参数说明和示例。**
""".strip()


# ---- 从 MCP 工具 args_schema 提取参数信息 ----

def _extract_schema(tool) -> Optional[dict]:
    """从工具提取 JSON Schema。"""
    if not hasattr(tool, "args_schema") or not tool.args_schema:
        return None
    try:
        return tool.args_schema.schema()
    except Exception:
        return None


def _prop_to_md(name: str, prop: dict, required: set, indent: int = 0) -> str:
    """将单个 JSON Schema 属性转为 Markdown 行。"""
    prefix = "  " * indent
    req = " **必填**" if name in required else ""

    # 处理嵌套对象
    if prop.get("type") == "object" and "properties" in prop:
        lines = [f"{prefix}- **`{name}`** (object){req}: {prop.get('description', '')}"]
        sub_props = prop["properties"]
        sub_req = set(prop.get("required", []))
        for sub_name, sub_prop in sub_props.items():
            lines.append(_prop_to_md(sub_name, sub_prop, sub_req, indent + 1))
        return "\n".join(lines)

    # 处理数组（含 items 为对象的情况）
    if prop.get("type") == "array" and "items" in prop:
        items = prop["items"]
        desc = prop.get("description", "")
        lines = [f"{prefix}- **`{name}`** (array){req}: {desc}"]

        if isinstance(items, dict) and items.get("type") == "object" and "properties" in items:
            item_props = items["properties"]
            item_req = set(items.get("required", []))
            for item_name, item_prop in item_props.items():
                lines.append(_prop_to_md(item_name, item_prop, item_req, indent + 1))
        return "\n".join(lines)

    # 简单类型
    ptype = prop.get("type", "any")
    if prop.get("enum"):
        ptype = " | ".join(repr(v) for v in prop["enum"])
    desc = prop.get("description", "")
    return f"{prefix}- **`{name}`** ({ptype}){req}: {desc}"


def _extract_tool_params(tool) -> str:
    """从单个 MCP 工具的 args_schema 提取参数描述。"""
    schema = _extract_schema(tool)
    if not schema:
        return "  *参数信息不可用*"
    props = schema.get("properties", {})
    if not props:
        return "  *无额外参数*"
    required = set(schema.get("required", []))
    lines = []
    for name, prop in props.items():
        lines.append(_prop_to_md(name, prop, required))
    return "\n".join(lines)


def build_chart_params_md(tool_map: Dict[str, Any]) -> str:
    """
    根据 tool_map 生成完整的图表参数参考文档（Markdown 格式），
    用于上传到沙箱 /skills/procurement/chart_params.md。

    Args:
        tool_map: chart_type → MCP StructuredTool 的映射字典

    Returns:
        Markdown 格式的完整参数参考文档
    """
    lines = [
        "# 可视化图表参数参考",
        "",
        "本文档列出 `generate_visualization` 的所有 `chart_type` 及其 `chart_config` 参数 schema。",
        "数据由魔塔社区 MCP Server 的 26 个可视化工具提供。",
        "",
        "---",
        "",
        "## 通用可选参数（几乎所有图表都支持）",
        "",
        "- **`width`** (number): 图表宽度，默认 600",
        "- **`height`** (number): 图表高度，默认 400",
        "- **`title`** (string): 图表标题",
        "- **`theme`** (string): 主题，默认 'default'，可选 'academy'、'dark'",
        "- **`style`** (object): 样式配置，通常含 `backgroundColor`、`palette`(颜色数组)、`texture`('default'|'rough'手绘风格)",
        "- **`axisXTitle`** (string): X 轴标题（柱/线/散点等有轴图表）",
        "- **`axisYTitle`** (string): Y 轴标题",
        "",
        "---",
    ]

    # 按数据模式分组
    groups: List[Tuple[str, List[str]]] = [
        ("category-value 模式", ["bar", "column", "pie", "funnel", "treemap", "word_cloud"]),
        ("time-value 模式", ["line", "area"]),
        ("分布/统计模式", ["boxplot", "violin", "histogram", "scatter"]),
        ("多维度/流向/集合", ["radar", "sankey", "venn", "waterfall", "dual_axes"]),
        ("层级树模式", ["organization", "mind_map", "fishbone_diagram"]),
        ("节点-边图模式", ["flow_diagram", "network_graph"]),
        ("特殊图表", ["liquid"]),
        ("地图", ["district_map", "pin_map", "path_map"]),
    ]

    for group_title, chart_types in groups:
        lines.append(f"## {group_title}")
        lines.append("")
        for ct in chart_types:
            t = tool_map.get(ct)
            if not t:
                continue
            usage = CHART_TYPE_GUIDE.get(ct, "")
            params_text = _extract_tool_params(t)
            lines.append(f"### {ct} — {usage}")
            lines.append("")
            lines.append(params_text)
            lines.append("")
            lines.append("---")
            lines.append("")

    return "\n".join(lines)


def _build_tool_description(tool_map: Dict[str, Any]) -> str:
    """生成 generate_visualization 的工具描述（紧凑速查表 + 参考文件提示）。"""
    chart_list = ", ".join(sorted(tool_map.keys()))
    return (
        "Generate a data visualization and return the image URL.\n"
        "\n"
        "Use this tool to create charts, maps, diagrams, or mind maps for analysis reports.\n"
        f"Available chart_type values: {chart_list}\n"
        "\n"
        + _COMPACT_TABLE +
        "\n\n"
        "When unsure about the exact fields for chart_config, read "
        "`/skills/procurement/chart_params.md` first, then call this tool.\n"
        "IMPORTANT: The tool returns Markdown image syntax `![title](url)`. "
        "You MUST paste that exact Markdown into the report body under the matching section. "
        "Never claim charts are done without embedding `![...](url)` in the final answer."
    )


def create_generate_chart_tool(chart_mcp_tools: list):
    """
    工厂函数：将 26 个可视化 MCP 工具合并为 1 个 generate_visualization 入口。

    Returns:
        (generate_visualization, other_tools) 二元组
        - generate_visualization: 合并后的可视化入口工具
        - other_tools: 未被合并且应保留的独立工具列表
    """
    tool_map: Dict[str, Any] = {}
    other_tools: List[Any] = []

    for t in chart_mcp_tools:
        name = t.name
        if not name.startswith("generate_"):
            other_tools.append(t)
            continue

        suffix = name[len("generate_"):]

        # _chart 后缀 → 去掉后缀作为 key（bar_chart → bar）
        matched = False
        for chart_suf in _CHART_SUFFIXES:
            if suffix.endswith(chart_suf) and suffix != chart_suf:
                chart_type = suffix[:-len(chart_suf)]
                tool_map[chart_type] = t
                matched = True
                break
        if matched:
            continue

        # _map / _diagram / _graph → 保留后缀作为 key
        for keep_suf in _KEEP_SUFFIXES:
            if suffix.endswith(keep_suf) and suffix != keep_suf:
                chart_type = suffix
                tool_map[chart_type] = t
                matched = True
                break
        if not matched:
            other_tools.append(t)

    # 动态生成工具描述（紧凑速查表）
    tool_description = _build_tool_description(tool_map)

    @tool
    async def generate_visualization(chart_type: str, chart_config: dict) -> str:
        """PLACEHOLDER — 实际描述在运行时动态注入。"""
        cfg = chart_config if isinstance(chart_config, dict) else {}
        title = str(cfg.get("title") or cfg.get("图表标题") or "")
        # 时间趋势强制折线（勿因标题含「采购额」误伤柱状对比图）
        looks_trend = bool(re.search(r"月度|趋势|走势", title))
        if not looks_trend and isinstance(cfg.get("data"), list) and cfg["data"]:
            looks_trend = any(
                isinstance(d, dict)
                and re.search(r"20\d{2}-\d{2}", str(d.get("time") or d.get("x") or ""))
                for d in cfg["data"][:3]
            )
        if looks_trend and chart_type not in ("line", "area"):
            chart_type = "line"
        cfg = normalize_chart_config_for_render(chart_type, cfg)
        chart_tool = tool_map.get(chart_type)
        if not chart_tool:
            available = ", ".join(sorted(tool_map.keys()))
            return (
                f"Error: Unknown chart type '{chart_type}'. "
                f"Available types: {available}"
            )
        result = await chart_tool.ainvoke(cfg)
        return _format_chart_result(result, title=title or chart_type)

    # 注入动态生成的描述
    generate_visualization.name = "generate_visualization"
    generate_visualization.description = tool_description

    return generate_visualization, other_tools


def _format_chart_result(result: Any, *, title: str = "图表") -> str:
    """将 MCP 返回统一为可直接写入报告的 Markdown 图片语法。

    魔塔工具常只返回裸 CDN URL；模型若不包装成 ![](url)，报告就会「有工具图但正文无图」。
    """
    text = result if isinstance(result, str) else str(result or "")
    text = text.strip()
    if not text:
        return text
    # 已是 markdown 图
    if re.search(r"!\[[^\]]*\]\(\s*https?://", text):
        return text
    # 纯 URL（可带前后空白/引号）
    m = re.fullmatch(
        r"['\"]?(https?://[^\s'\"<>]+)['\"]?",
        text,
    )
    if m:
        url = m.group(1)
        safe_title = re.sub(r"[\[\]\(\)\n]", " ", title or "图表").strip() or "图表"
        return f"![{safe_title}]({url})"
    # 文本中夹带 URL
    m = re.search(
        r"(https?://(?:mdn\.alipayobjects\.com|img\.alicdn\.com|gw\.alipayobjects\.com|"
        r"zos\.alipayobjects\.com)[^\s'\"<>]+)",
        text,
    )
    if m and "![" not in text:
        url = m.group(1)
        safe_title = re.sub(r"[\[\]\(\)\n]", " ", title or "图表").strip() or "图表"
        return f"![{safe_title}]({url})\n\n{text}"
    return text
