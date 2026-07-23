"""采购仪表盘 / 月度趋势 Markdown 终审（与 frontend dashboardLayout.js 对齐）。

覆盖模型全部常见坏写法：
- 列1|列2 / 项目|内容 假表头
- KPI 表吞入 1月/01月/2026-01 金额行 + 孤立订单数行
- 预警/风险要点吞入月度或趋势散文
- 标题粘表头（含「（2026）」夹在中间）
- 表后无空行导致 **趋势小结** 进表

硬性要求：normalize(normalize(x)) == normalize(x)。
"""

from __future__ import annotations

import re
from datetime import datetime

from api_view.report_table_canon import render_gfm_table

# 与 frontend monthlyTrendChart.js / chart_embed 对齐：仅有此标记才允许 SVG 兜底
from api_view.chart_embed import AUTO_LINE_CHART_MARKER

_FAKE_HEADER = re.compile(
    r"\|\s*(?:列\s*[12]|项目|内容|字段\s*\d+)\s*\|\s*(?:列\s*[12]|项目|内容|字段\s*\d+)?\s*\|"
)
_GLUED_TREND = re.compile(
    r"#{0,3}\s*[^\n]*月度采购趋势[^\n]{0,40}?月份[ \t]+(?:采购额|订单数)"
)


def _fmt_amount(v: str) -> str:
    s = str(v or "").strip().replace(",", "")
    if not s:
        return "-"
    if s.startswith("¥"):
        return s
    try:
        n = float(s)
        if n == int(n):
            return f"¥{int(n):,}"
        return f"¥{n:,.2f}"
    except ValueError:
        return f"¥{v}" if "¥" not in str(v) else str(v)


def _infer_year(text: str) -> int:
    m = re.search(r"月度采购趋势[^\n]{0,30}?(20\d{2})", text or "")
    if m:
        return int(m.group(1))
    years = [int(y) for y in re.findall(r"(20\d{2})", text or "")]
    if years:
        return max(years)
    return datetime.now().year


def _to_ym(month_token: str, year: int) -> str | None:
    t = (month_token or "").strip()
    m = re.fullmatch(r"(20\d{2})-(0[1-9]|1[0-2])", t)
    if m:
        return f"{m.group(1)}-{m.group(2)}"
    m = re.fullmatch(r"0?(\d{1,2})\s*月", t)
    if m:
        mon = int(m.group(1))
        if 1 <= mon <= 12:
            return f"{year}-{mon:02d}"
    return None


def _extract_monthly_amount_rows(text: str, year: int | None = None) -> list[tuple[str, str]]:
    """抽出 (YYYY-MM, amount)。兼容 2026-01 / 1月 / 01月。"""
    y = year or _infer_year(text)
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(ym: str, amt: str) -> None:
        amt = amt.replace(",", "")
        if ym in seen:
            return
        try:
            if float(amt) < 100:  # 像订单数，不是金额
                return
        except ValueError:
            return
        seen.add(ym)
        rows.append((ym, amt))

    for m in re.finditer(
        r"\|\s*((?:20\d{2})-(?:0[1-9]|1[0-2]))\s*\|\s*¥?\s*([\d,]+(?:\.\d+)?)\s*\|",
        text or "",
    ):
        _add(m.group(1), m.group(2))

    for m in re.finditer(
        r"\|\s*(0?\d{1,2}\s*月)\s*\|\s*¥?\s*([\d,]+(?:\.\d+)?)\s*\|",
        text or "",
    ):
        ym = _to_ym(m.group(1), y)
        if ym:
            _add(ym, m.group(2))

    # 散文行：07月 85,176 11
    for m in re.finditer(
        r"(?:^|\n)\s*(0?\d{1,2}\s*月|(?:20\d{2})-(?:0[1-9]|1[0-2]))\s+"
        r"¥?\s*([\d,]+(?:\.\d+)?)\s+(\d{1,4})\b",
        text or "",
    ):
        ym = _to_ym(m.group(1), y)
        if ym:
            _add(ym, m.group(2))

    rows.sort(key=lambda r: r[0])
    return rows


def _extract_monthly_order_counts(text: str, year: int | None = None) -> dict[str, str]:
    """月份→订单数。兼容 YYYY-MM / N月，以及金额行下一行孤立 |8|。"""
    y = year or _infer_year(text)
    out: dict[str, str] = {}
    lines = (text or "").split("\n")

    for i, line in enumerate(lines):
        raw = (line or "").strip()
        m3 = re.match(
            r"\|\s*((?:20\d{2})-(?:0[1-9]|1[0-2])|0?\d{1,2}\s*月)\s*\|\s*¥?[\d,.]+\s*\|\s*(\d{1,4})\s*\|",
            raw,
        )
        if m3:
            ym = _to_ym(m3.group(1), y)
            if ym:
                out[ym] = m3.group(2)
            continue

        m2 = re.match(
            r"\|\s*((?:20\d{2})-(?:0[1-9]|1[0-2])|0?\d{1,2}\s*月)\s*\|\s*¥?\s*([\d,]+(?:\.\d+)?)\s*\|?\s*$",
            raw,
        )
        if not m2:
            continue
        ym = _to_ym(m2.group(1), y)
        if not ym:
            continue
        amt = m2.group(2).replace(",", "")
        try:
            if float(amt) < 100 and "." not in amt:
                out[ym] = amt
                continue
        except ValueError:
            pass
        if i + 1 < len(lines):
            nxt = (lines[i + 1] or "").strip()
            m_oc = re.match(r"\|\s*(\d{1,4})\s*\|+\s*$", nxt)
            if m_oc and int(m_oc.group(1)) <= 5000:
                out[ym] = m_oc.group(1)

    for m in re.finditer(
        r"(?:^|\n)\s*(0?\d{1,2}\s*月|(?:20\d{2})-(?:0[1-9]|1[0-2]))\s+"
        r"¥?\s*[\d,]+(?:\.\d+)?\s+(\d{1,4})\b",
        text or "",
    ):
        ym = _to_ym(m.group(1), y)
        if ym:
            out[ym] = m.group(2)

    for m in re.finditer(
        r"\|\s*(0?\d{1,2}\s*月)\s*\|\s*(\d{1,4})\s*\|",
        text or "",
    ):
        ym = _to_ym(m.group(1), y)
        val = m.group(2)
        if ym and int(val) <= 5000:
            out.setdefault(ym, val)

    return out


def _extract_warning_counts(text: str) -> tuple[str | None, str | None]:
    expiry = msl = None
    s = text or ""
    for pat in (
        r"近效期(?:预警)?(?:批次)?\s*[：:]?\s*(\d+)",
        r"近效期预警批次\s*(\d+)",
        r"\|\s*近效期[^|]*\|\s*(\d+)\s*\|",
    ):
        m = re.search(pat, s)
        if m:
            expiry = m.group(1)
            break
    for pat in (
        r"MSL(?:开封超时|预警)?(?:批次)?\s*[：:]?\s*(\d+)",
        r"MSL预警批次\s*(\d+)",
        r"\|\s*MSL[^|]*\|\s*(\d+)\s*\|",
    ):
        m = re.search(pat, s)
        if m:
            msl = m.group(1)
            break
    return expiry, msl


def _extract_kpi_rows(text: str) -> list[tuple[str, str]]:
    """从仪表盘正文抽出总览 KPI（不含月度）。"""
    wanted = (
        "物料总数",
        "供应商数",
        "客户数",
        "本月采购额",
        "本月订单数",
        "已完成订单",
    )
    found: dict[str, str] = {}
    for name in wanted:
        m = re.search(
            rf"\|\s*{re.escape(name)}\s*\|\s*([^|]+?)\s*\|",
            text or "",
        )
        if m:
            found[name] = m.group(1).strip()
    if "本月订单数" in found and "已完成订单" not in found:
        m = re.search(r"(\d+)\s*笔.*?完成\s*(\d+)", found["本月订单数"])
        if m:
            found["本月订单数"] = m.group(1)
            found["已完成订单"] = m.group(2)
    order = [
        "物料总数",
        "供应商数",
        "客户数",
        "本月采购额",
        "本月订单数",
        "已完成订单",
    ]
    return [(k, found[k]) for k in order if k in found]


def _looks_like_dashboard(text: str) -> bool:
    s = text or ""
    return bool(
        re.search(r"采购仪表盘|月度采购趋势|stats_dashboard|本月采购额", s)
        or (_FAKE_HEADER.search(s) and re.search(r"\d{1,2}\s*月|20\d{2}-", s))
        or (
            re.search(r"物料总数", s)
            and re.search(r"(?:\d{1,2}\s*月|20\d{2}-\d{2}).{0,20}[\d,]{4,}", s)
        )
    )


def _needs_full_rebuild(text: str, monthly: list) -> bool:
    s = text or ""
    if _FAKE_HEADER.search(s):
        return True
    if _GLUED_TREND.search(s):
        return True
    if re.search(r"\|[^\n]*\|\n\*\*?趋势小结", s):
        return True
    if re.search(
        r"\|\s*(?:0?\d{1,2}\s*月|(?:20\d{2})-(?:0[1-9]|1[0-2]))\s*\|\s*¥?[\d,]{3,}",
        s,
    ):
        if re.search(r"\|\s*\d{1,4}\s*\|+\s*\n\|\s*(?:0?\d{1,2}\s*月|20\d{2}-)", s):
            return True
        if not re.search(r"\|\s*月份\s*\|\s*采购额", s):
            return True
        if re.search(
            r"\|\s*(?:指标|数值|本月订单数|本月采购额)[^\n]*\|\n"
            r"(?:\|[-:| \t]+\|\n)*"
            r"(?:\|\s*(?:列\s*[12]|项目|内容)[^\n]*\|\n)*"
            r"\|\s*(?:0?\d{1,2}\s*月|20\d{2}-)",
            s,
        ):
            return True
    if re.search(r"风险要点[\s\S]{0,400}月度采购趋势", s):
        return True
    if monthly and not re.search(r"\|\s*月份\s*\|\s*采购额", s):
        return True
    return False


def ensure_blank_line_after_tables(text: str) -> str:
    """表行后若紧贴非表行，补空行，否则 markdown-it 会吞进表内。"""
    lines = (text or "").split("\n")
    out: list[str] = []
    for i, line in enumerate(lines):
        out.append(line)
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if nxt is None:
            continue
        cur = (line or "").strip()
        nxt_s = (nxt or "").strip()
        if not cur.startswith("|") or not cur.endswith("|"):
            continue
        if re.fullmatch(r"\|?\s*[-:| \t]+\|?", cur):
            continue
        if not nxt_s or nxt_s.startswith("|") or nxt_s.startswith("```"):
            continue
        out.append("")
    return "\n".join(out)


def repair_dashboard_and_monthly_trend(text: str) -> str:
    """终审修复仪表盘/月度趋势残表。非仪表盘正文原样返回。"""
    s = text or ""
    if not _looks_like_dashboard(s):
        return ensure_blank_line_after_tables(s)

    # 拆粘连标题（允许中间夹年份/括号）
    s = re.sub(
        r"(#{1,3}\s*[^\n]*月度采购趋势[^\n]{0,40}?)[ \t]+月份[ \t]+采购额[^\n]*订单数\s*",
        r"\1\n\n",
        s,
    )
    s = re.sub(
        r"(#{1,3}\s*[^\n]*月度采购趋势[^\n]{0,40}?)[ \t]+月份[ \t]+订单数[^\n]*采购额\s*",
        r"\1\n\n",
        s,
    )
    s = re.sub(
        r"(?<![#\w])([^\n]*月度采购趋势[^\n]{0,40}?)[ \t]+月份[ \t]+(?:采购额|订单数)[^\n]*",
        "### 📈月度采购趋势\n\n",
        s,
        count=1,
    )

    year = _infer_year(s)
    monthly = _extract_monthly_amount_rows(s, year)
    orders = _extract_monthly_order_counts(s, year)
    expiry, msl = _extract_warning_counts(s)
    kpi = _extract_kpi_rows(s)

    if not _needs_full_rebuild(s, monthly):
        s = _fix_month_kpi_header(s)
        s = ensure_blank_line_after_tables(s)
        return re.sub(r"\n{3,}", "\n\n", s)

    trend_summary = ""
    m_sum = re.search(r"(\*\*?趋势小[结结简析][^*\n]*\*?\*?[：:][^\n]+)", s)
    if not m_sum:
        m_sum = re.search(r"(📉[^\n]+(?:峰值|回落)[^\n]+)", s)
    if m_sum:
        trend_summary = m_sum.group(1).strip()
        if not trend_summary.startswith("**"):
            trend_summary = f"**趋势小结：**{re.sub(r'^📉', '', trend_summary).strip()}"

    warn_rows: list[list[str]] = []
    if expiry is not None:
        warn_rows.append(["近效期批次", expiry])
    if msl is not None:
        warn_rows.append(["MSL开封超时", msl])
    if not warn_rows:
        warn_rows = [["近效期批次", "-"], ["MSL开封超时", "-"]]

    trend_rows: list[list[str]] = []
    for month, amt in monthly:
        oc = orders.get(month, "-")
        if oc == "-":
            try:
                oc = orders.get(f"{int(month.split('-')[1])}月", "-")
            except Exception:
                pass
        trend_rows.append([month, _fmt_amount(amt), oc])

    parts: list[str] = ["## 📊采购仪表盘", ""]
    if kpi:
        overview = [(k, v) for k, v in kpi if k in ("物料总数", "供应商数", "客户数")]
        month_kpi = [
            (k, v) for k, v in kpi if k in ("本月采购额", "本月订单数", "已完成订单")
        ]
        if overview:
            parts.append(render_gfm_table(["指标", "数值"], overview))
            parts.append("")
        if month_kpi:
            parts.append("### 本月")
            parts.append("")
            parts.append(render_gfm_table(["指标", "数值"], month_kpi))
            parts.append("")
    parts.append("### ⚠️预警")
    parts.append("")
    parts.append(render_gfm_table(["类型", "数量"], warn_rows))
    parts.append("")
    if trend_rows:
        parts.append("### 📈月度采购趋势")
        parts.append("")
        parts.append(AUTO_LINE_CHART_MARKER)
        parts.append(render_gfm_table(["月份", "采购额 (¥)", "订单数"], trend_rows))
        parts.append("")
    if trend_summary:
        parts.append(trend_summary)
        parts.append("")

    out = "\n".join(parts)
    out = ensure_blank_line_after_tables(out)
    return re.sub(r"\n{3,}", "\n\n", out).strip() + "\n"


def _fix_month_kpi_header(text: str) -> str:
    """### 本月… 残表 → 正规两列表。"""
    s = text or ""

    def _emit(head: str, body: str, original: str) -> str:
        rows = re.findall(
            r"\|\s*(本月采购额|本月订单数|已完成订单)\s*\|\s*([^|]+?)\s*\|",
            body,
        )
        if len(rows) < 1:
            return original
        return (
            head
            + "\n\n"
            + render_gfm_table(
                ["指标", "数值"],
                [[a, b.strip()] for a, b in rows],
            )
            + "\n"
        )

    def _repl(m: re.Match[str]) -> str:
        return _emit(m.group(1), m.group(2), m.group(0))

    s = re.sub(
        r"(###\s*[^\n]*本月[^\n]*)\n+(?:指标\s*\n+)?"
        r"\|?\s*数值\s*(?:\|\s*(?:列\s*\d+|字段\s*\d+|项目|内容)?\s*)*\|?\s*\n+"
        r"(?:\|[-:| \t]+\|\n+)*((?:\|[^\n]+\n*)+)",
        _repl,
        s,
    )
    s = re.sub(
        r"(###\s*[^\n]*本月[^\n]*)\n+"
        r"\|?\s*(?:指标|数值)\s*\|\s*(?:列\s*\d+|字段\s*\d+|数值|项目|内容)?\s*\|\n+"
        r"(?:\|[-:| \t]+\|\n+)*((?:\|[^\n]+\n*)+)",
        _repl,
        s,
    )
    s = re.sub(
        r"(###\s*[^\n]*本月[^\n]*)\n+"
        r"((?:\|?\s*(?:本月采购额|本月订单数|已完成订单)\s*\|[^\n]*\n+)+)",
        _repl,
        s,
    )
    return s
