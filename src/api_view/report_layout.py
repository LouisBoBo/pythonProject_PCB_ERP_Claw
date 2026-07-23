"""报告可读性布局 + 终审修复（与 frontend reportLayout.js 对齐）。

硬性要求：normalize(normalize(x)) == normalize(x)（幂等）。
关键区块表格一律经 report_table_canon.render_gfm_table / emit_* 产出。
"""

from __future__ import annotations

import re

from api_view.dashboard_layout import repair_dashboard_and_monthly_trend
from api_view.report_table_canon import (
    emit_order_integrity_table,
    emit_risk_table,
    emit_supply_table,
)

_IMG_IN_CELL = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_SEP_LINE = re.compile(r"^\|(?:[ \t]*:?-{1,}:?[ \t]*\|)+$")


def detach_media_from_pipe_tables(text: str) -> str:
    """表格单元格内的 `![…](url)` 一律剥到表后独立成块，避免图被塞进风险/数据行。"""
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if not lines[i].strip().startswith("|"):
            out.append(lines[i])
            i += 1
            continue
        block: list[str] = []
        while i < len(lines) and lines[i].strip().startswith("|"):
            block.append(lines[i])
            i += 1
        images: list[str] = []
        new_block: list[str] = []
        for line in block:
            trimmed = line.strip()
            found = _IMG_IN_CELL.findall(trimmed)
            if not found:
                new_block.append(line)
                continue
            images.extend(found)
            if _SEP_LINE.match(trimmed):
                new_block.append(_IMG_IN_CELL.sub("", line))
                continue
            cleaned = _IMG_IN_CELL.sub("", trimmed)
            body = cleaned[1:] if cleaned.startswith("|") else cleaned
            if body.endswith("|"):
                body = body[:-1]
            cells = [c.strip() for c in body.split("|")]
            nonempty = [c for c in cells if c]
            if (
                len(cells) >= 2
                and re.match(r"^\d+$", cells[0] or "")
                and not any(cells[1:])
            ):
                continue
            if not nonempty:
                continue
            new_block.append("| " + " | ".join(cells) + " |")
        out.extend(new_block)
        if images:
            if out and out[-1].strip():
                out.append("")
            for im in images:
                out.append(im)
            out.append("")
    return "\n".join(out)


def format_report_layout(text: str) -> str:
    s = text or ""
    s = merge_orphan_table_name_rows(s)
    s = repair_supplier_amount_share_tables(s)
    s = repair_order_integrity_tables(s)
    s = expand_supply_and_risk_blocks(s)
    s = expand_supplier_profile(s)
    s = expand_price_trend_blocks(s)
    s = expand_conclusion_actions(s)
    s = repair_dashboard_and_monthly_trend(s)
    s = audit_and_repair_report(s)
    # 表行与独立 --- 之间必须空行（幂等）
    s = re.sub(r"(^\|[^\n]*\|)\n(---\s*$)", r"\1\n\n\2", s, flags=re.M)
    return s


_SUPPLIER_SHARE_SKIP = re.compile(
    r"^(?:供应商|采购金额(?:\s*[（(]?¥[）)]?)?|占比|项目|内容|金额|角色|信用评级|数值|备注)$"
)
_SUPPLIER_SHARE_PCT = re.compile(r"^\d+(?:\.\d+)?%$")
_SUPPLIER_SHARE_AMT = re.compile(r"^(?:¥|￥)?[\d,]+(?:\.\d+)?$")


def _supplier_share_row_cells(line: str) -> list[str] | None:
    t = (line or "").strip()
    if not t.startswith("|") or _SEP_LINE.match(t):
        return None
    body = t[1:] if t.startswith("|") else t
    if body.endswith("|"):
        body = body[:-1]
    return [c.strip() for c in body.split("|")]


def _looks_supplier_share_amt(c: str) -> bool:
    return bool(_SUPPLIER_SHARE_AMT.match(re.sub(r"\s", "", c or "")))


def _looks_supplier_share_pct(c: str) -> bool:
    return bool(_SUPPLIER_SHARE_PCT.match(re.sub(r"\s", "", c or "")))


def _looks_supplier_share_name(c: str) -> bool:
    s = (c or "").strip()
    if not s or s in {"—", "-"}:
        return False
    compact = re.sub(r"\s", "", s)
    if _SUPPLIER_SHARE_SKIP.match(compact) or _SUPPLIER_SHARE_SKIP.match(s):
        return False
    if _looks_supplier_share_amt(s) or _looks_supplier_share_pct(s):
        return False
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z]", s))


def _triplet_supplier_share_rows(flat: list[str]) -> list[list[str]] | None:
    if not flat or len(flat) < 6 or len(flat) % 3 != 0:
        return None
    rows: list[list[str]] = []
    for i in range(0, len(flat), 3):
        name, amt, pct = flat[i], flat[i + 1], flat[i + 2]
        if not (
            _looks_supplier_share_name(name)
            and _looks_supplier_share_amt(amt)
            and _looks_supplier_share_pct(pct)
        ):
            return None
        rows.append([name, amt, pct])
    return rows if len(rows) >= 2 else None


def repair_supplier_amount_share_tables(text: str) -> str:
    """修复「按供应商分布（金额）」锯齿错位表（含 项目|内容 假表头）。"""
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        trimmed = raw.strip()
        if not (trimmed.startswith("#") and "按供应商分布" in trimmed):
            out.append(raw)
            i += 1
            continue
        heading = re.sub(r"\|.*$", "", trimmed).strip()
        out.append(heading)
        i += 1
        while i < len(lines) and not lines[i].strip():
            i += 1

        block_start = i
        flat: list[str] = []
        while i < len(lines):
            t = lines[i].strip()
            if not t:
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines) and lines[j].strip().startswith("|"):
                    i = j
                    continue
                break
            if re.fullmatch(r"-+", t) or t.startswith("#"):
                break
            if not t.startswith("|"):
                break
            cells = _supplier_share_row_cells(t)
            if cells:
                for c in cells:
                    if not c:
                        continue
                    compact = re.sub(r"\s", "", c)
                    if _SUPPLIER_SHARE_SKIP.match(compact) or _SUPPLIER_SHARE_SKIP.match(c):
                        continue
                    flat.append(c)
            i += 1

        rows = _triplet_supplier_share_rows(flat)
        if rows:
            if out and out[-1].strip():
                out.append("")
            out.append("| 供应商 | 采购金额 (¥) | 占比 |")
            out.append("|--------|---------------|------|")
            for name, amt, pct in rows:
                out.append(
                    f"| {_cell_safe(name)} | {_cell_safe(amt)} | {_cell_safe(pct)} |"
                )
            out.append("")
        else:
            out.extend(lines[block_start:i])
    return "\n".join(out)


_ORDER_INTEGRITY_FIELDS = (
    r"物料名称|物料编码|partId|MPN|供应商|数量|单价|创建人|预计交货日期|备注|"
    r"createdBy|orderNumber|order_id|订单编号|订单ID"
)
_ORDER_INTEGRITY_FIELD_RE = re.compile(
    rf"\|\s*\*{{0,2}}({_ORDER_INTEGRITY_FIELDS})\*{{0,2}}\s*\|\s*([^|]*)\|?\s*([^|\n]*)",
    re.I,
)


def _normalize_order_integrity_status(status: str, value: str) -> tuple[str, str]:
    st = re.sub(r"\s+", " ", status or "").strip()
    val = re.sub(r"\s+", " ", value or "").strip()
    if (not st or not re.search(r"[✅⚠️❓❌]", st)) and re.search(r"[✅⚠️❓❌]", val):
        sm = re.match(r"^(.*?)([✅⚠️❓❌].*)$", val)
        if sm:
            val = sm.group(1).strip() or val
            st = sm.group(2).strip()
    st = re.sub(r"需要\s*createdBy\s*ID", "需要 createdById", st, flags=re.I)
    st = re.sub(r"需要\s*createdById", "需要 createdById", st, flags=re.I)
    st = re.sub(r"^⚠️\s*", "⚠️ ", st)
    st = re.sub(r"^❓\s*", "❓ ", st)
    if re.search(r"需要\s*createdById", st, re.I) and "⚠️" not in st:
        st = f"⚠️ {st}"
    if not st:
        st = "—"
    if val in {"-", "", "—"}:
        val = "-"
    return val, st


def _parse_order_integrity_rows(chunk: str) -> tuple[list[list[str]], str]:
    rows: list[list[str]] = []
    schema_from_cell = ""
    for m in _ORDER_INTEGRITY_FIELD_RE.finditer(chunk or ""):
        field = m.group(1)
        value = (m.group(2) or "").strip()
        status = (m.group(3) or "").strip()
        for key in ("status", "value"):
            part = status if key == "status" else value
            idx_m = re.search(r"(?:---+\s*)?\*{0,2}Schema\s*校验结果", part)
            if idx_m:
                schema_from_cell = part[idx_m.start() :].lstrip("-").strip()
                if key == "status":
                    status = part[: idx_m.start()].strip()
                else:
                    value = part[: idx_m.start()].strip()
        value, status = _normalize_order_integrity_status(status, value)
        rows.append([field, value, status])
    return rows, schema_from_cell


def _format_order_schema_block(raw: str) -> str:
    t = re.sub(
        r"^\*{0,2}Schema\s*校验结果\*{0,2}[：:]?\s*",
        "",
        raw or "",
        flags=re.I,
    )
    t = t.replace("|", "").strip()
    if not t:
        return ""
    t = re.sub(r"\s*-\s+\*\*", "\n- **", t)
    lines = []
    for line in t.split("\n"):
        line = line.strip()
        if not line or line in {"-", "- **", "**"}:
            continue
        lines.append(line if line.startswith("-") else f"- {line}")
    if not lines:
        return ""
    return "**Schema 校验结果：**\n\n" + "\n".join(lines) + "\n"


def _rewrite_order_integrity_region(full: str, index: int, region: str) -> str:
    rows, schema_from_cell = _parse_order_integrity_rows(region)
    if len(rows) < 3:
        return full
    schema_raw = schema_from_cell
    sm = re.search(r"\*{0,2}Schema\s*校验结果[\s\S]*", region, re.I)
    if sm:
        schema_raw = sm.group(0)
    out = (
        "好的，让我进行数据完整性校验。\n\n**已收集到的订单数据：**\n\n"
        + emit_order_integrity_table(rows)
    )
    schema_block = _format_order_schema_block(schema_raw)
    if schema_block:
        out += f"\n---\n\n{schema_block}"
    return full[:index] + out + full[index + len(region) :]


def repair_order_collected_data_prose(text: str) -> str:
    """密文「**已收集的数据：**-物料ID：…」→ 字段|值|状态 表。"""
    s = text or ""
    if "已收集的数据" not in s and "已收集到的订单数据" not in s:
        return s
    if re.search(r"\|\s*字段\s*\|\s*值\s*\|", s) and (
        re.search(r"\| ?partId\s*\|", s) or re.search(r"\| ?物料名称\s*\|", s)
    ):
        return s
    m = re.search(
        r"(\*{0,2}已收集的(?:订单)?数据\*{0,2}[：:]?)([\s\S]*?)"
        r"(?=数据看起来|让我先进行|让我直接|不过按照|Schema\s*校验|必填字段|"
        r"现在可以创建|我还需要确认|请问 |\n#{1,3}\s|$)",
        s,
    )
    if not m:
        return s
    rows = _parse_order_collected_prose(m.group(2) or "")
    if not rows or len(rows) < 3:
        return s
    table = "**已收集的订单数据：**\n\n" + emit_order_integrity_table(
        [[a, b, "✅"] for a, b in rows]
    )
    tail = _DASH_RE.sub("-", s[m.end() :])
    return s[: m.start()] + table + "\n" + tail


_ORDER_COLLECTED_FIELDS = [
    ("物料名称", ["物料名称", "名称"]),
    ("partId", ["物料ID", "物料 Id", "partId", "part_id"]),
    ("MPN", ["MPN", "mpn"]),
    ("规格", ["规格", "partCode", "物料编码"]),
    ("数量", ["数量"]),
    ("单价", ["单价"]),
    ("供应商", ["供应商"]),
    ("预计交货", ["预计交货日期", "预计交货", "预计交期", "交期"]),
    ("创建人", ["创建人", "用户", "采购人"]),
    ("备注", ["备注"]),
]


def _canon_order_label(raw: str) -> str:
    k = (raw or "").strip()
    for label, keys in _ORDER_COLLECTED_FIELDS:
        if any(k.lower() == x.lower() for x in keys):
            return label
    return k


def _expand_material_id_value(val: str) -> list[list[str]]:
    rows: list[list[str]] = []
    s = (val or "").strip()
    idm = re.match(r"^(\d+)\s*[（(]", s) or re.match(r"^(\d+)\s*$", s)
    if idm:
        rows.append(["partId", idm.group(1)])
    code = re.search(r"partCode\s*[：:=]\s*([A-Za-z0-9_-]+)", s, re.I)
    if code:
        rows.append(["规格", code.group(1)])
    mpn = re.search(r"MPN\s*[：:=]\s*([A-Za-z0-9_-]+)", s, re.I)
    if mpn:
        rows.append(["MPN", mpn.group(1)])
    name = re.search(r"名称\s*[：:=]\s*([^）)]+)", s) or re.search(
        r"[，,]\s*([^，,）)]*铜箔[^，,）)]*)", s
    )
    if name:
        n = re.sub(r"^名称\s*[：:=]\s*", "", name.group(1)).strip()
        if n and not re.match(r"^(partCode|MPN|FOIL)", n, re.I):
            rows.append(["物料名称", n])
    if not rows and s:
        rows.append(["partId", s])
    return rows


def _clean_delivery_value(val: str) -> str:
    v = val or ""
    days = re.search(r"(\d+)\s*天", v)
    if days and re.search(r"基于当前日期|假设今天约|大约\s*20\d{2}", v):
        return f"{days.group(1)} 天"
    v = re.sub(r"[，,]?\s*基于当前日期大约[^）)]*[）)]?", "", v)
    v = re.sub(r"[，,]?\s*假设今天约[^）)]*[）)]?", "", v)
    v = re.sub(r"约为?", "", v)
    v = re.sub(r"[（(]\s*[）)]", "", v)
    v = re.sub(r"\s+", " ", v).strip()
    return v or (f"{days.group(1)} 天" if days else "")


def _parse_order_collected_prose(chunk: str) -> list[list[str]] | None:
    text = chunk or ""
    keys = [k for _, ks in _ORDER_COLLECTED_FIELDS for k in ks]
    key_alt = "|".join(re.escape(k) for k in keys)
    split_re = re.compile(
        rf"(?:^|[\s\-－—｜|])\s*\*?({key_alt})\*?\s*[：:]\s*",
        re.I,
    )
    matches = list(split_re.finditer(text))
    if len(matches) < 2:
        return None
    pairs: list[list[str]] = []
    for i, m in enumerate(matches):
        key = m.group(1)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        val = text[start:end].strip()
        val = re.sub(r"^[-－—]\s*", "", val)
        val = re.sub(r"\s*[-－—]\s*$", "", val)
        val = re.sub(r"\*+", "", val)
        val = re.sub(r"[。；;]+$", "", val).strip()
        if not val:
            continue
        label = _canon_order_label(key)
        if label == "partId" or re.search(r"物料ID", key, re.I):
            pairs.extend(_expand_material_id_value(val))
            continue
        if label == "预计交货":
            pairs.append([label, _clean_delivery_value(val)])
            continue
        if label == "供应商":
            val = re.split(r"-\s*预计", val, maxsplit=1)[0].strip()
        if label == "创建人":
            val = re.sub(r"数据看起来[\s\S]*$", "", val).strip()
        pairs.append([label, val])
    seen: set[str] = set()
    rows: list[list[str]] = []
    for k, v in pairs:
        if k in seen:
            continue
        seen.add(k)
        rows.append([k, v])
    return rows if len(rows) >= 3 else None


def repair_order_integrity_tables(text: str) -> str:
    """下单「已收集订单数据」完整性表 → 标准三列（字段|值|状态）。"""
    s = repair_order_collected_data_prose(text or "")
    # 已是标准三列表则不再套「完整性校验」开场
    if re.search(r"\|\s*字段\s*\|\s*值\s*\|\s*状态\s*\|", s) and (
        re.search(r"\| ?partId\s*\|", s) or re.search(r"\| ?物料名称\s*\|", s)
    ):
        return s
    if (
        "已收集到的订单数据" not in s
        and "数据完整性校验" not in s
        and "已收集的订单数据" not in s
    ):
        return s
    m = re.search(
        r"(?:\|[^\n]*)?(?:好的[，,]?)?(?:让我)?进行数据完整性校验[\s\S]*?"
        r"已收集到的订单数据[\s\S]*?(?=\n请问 |\n子 Agent|$)",
        s,
    )
    if not m:
        alt = re.search(
            r"\*{0,2}已收集到?的订单数据\*{0,2}[：:]?[\s\S]*?"
            r"(?=\n请问 |\n子 Agent|数据看起来|让我直接|$)",
            s,
        )
        if not alt:
            return s
        return _rewrite_order_integrity_region(s, alt.start(), alt.group(0))
    return _rewrite_order_integrity_region(s, m.start(), m.group(0))


def _looks_like_table(body: str) -> bool:
    """已是 GFM 表则不再二次改写。"""
    if not body:
        return False
    return bool(
        re.search(r"\|[^\n]+\|\s*\n\s*\|?\s*[-:| \t]+\|", body)
        or re.search(r"^\s*\|.+\|\s*$", body, re.M)
        and re.search(r"^\s*\|?\s*[-]{2,}", body, re.M)
    )


def _cell_safe(c: str) -> str:
    """单元格内禁止再出现 |，用全角竖线，避免拆表；去掉 � / 残破代理对。"""
    s = str(c or "").replace("|", "｜").replace("\n", " ")
    s = s.replace("\ufffd", "")
    s = re.sub(r"[\ud800-\udfff]", "", s)
    return s.strip()


def merge_orphan_table_name_rows(text: str) -> str:
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    name_re = re.compile(
        r"板多多|1688|阿里|供应商|SUP-|CCL-|PCB-|FR-?4|高TG|半固化|PP-"
    )
    data_re = re.compile(
        r"主供|备选|合作|对比|替代|优先级|已建立|[A-D]\s*\| |\d+\.\d+%"
    )
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        nxt2 = lines[i + 2].strip() if i + 2 < len(lines) else ""
        pipe_count = line.count("|")
        name_only = (
            line.startswith("|")
            and pipe_count <= 2
            and not re.fullmatch(r"\|(?:[ \t]*:?-{1,}:?[ \t]*\|)+", line)
            and name_re.search(line)
        )
        data_line = ""
        skip = 0
        if name_only:
            if (
                nxt.startswith("|")
                and nxt.count("|") >= 3
                and not re.match(r"^[\s|:\-]+$", nxt)
            ):
                data_line, skip = nxt, 1
            elif not nxt and nxt2.startswith("|") and nxt2.count("|") >= 3:
                data_line, skip = nxt2, 2
        if name_only and data_line and data_re.search(data_line):
            # 下一行首格必须是角色/信用类，避免误吞「3个核心料|金额|…」
            first_data = data_line.lstrip("|").split("|")[0].strip()
            if re.match(r"^\d", first_data) or re.match(
                r"^\d+\s*个", first_data
            ):
                out.append(raw)
                i += 1
                continue
            # 仅拦截「供应结构」被拆成「名 / 3个核心料|金额…」的假合并；
            # 替代料下一行首格常为编码（CCL-…），必须允许合并。
            if re.search(r"核心料|金额|占比", first_data):
                out.append(raw)
                i += 1
                continue
            name = line.lstrip("|").rstrip("|").strip()
            body = data_line[1:] if data_line.startswith("|") else data_line
            prose = ""
            bm = re.search(r"(?:\|\s*)?(-\s+\*\*[^*].*)$", body)
            if bm:
                prose = bm.group(1).strip()
                body = body[: bm.start()].rstrip()
                if body.endswith("|"):
                    pass
                elif "|" in body:
                    body = body + "|"
                else:
                    body = body + "|"
            out.append("|" + name + "|" + body)
            if prose:
                out.extend(["", prose.lstrip("- ").strip()])
            i += skip + 1
            continue
        out.append(raw)
        i += 1
    return "\n".join(out)


def _split_dash_items(body: str) -> list[str]:
    s = (body or "").strip()
    s = re.sub(r"^[：:\s]+", "", s)
    if not s or _looks_like_table(s):
        return []
    if "\n" in s and (
        re.search(r"^\s*[-•]", s, re.M) or re.search(r"\n\s*[-•]", s)
    ):
        return [
            re.sub(r"^\s*[-•*]\s*", "", l).strip()
            for l in s.split("\n")
            if re.sub(r"^\s*[-•*]\s*", "", l).strip()
            and not l.strip().startswith("|")
        ]
    s = re.sub(r"^[-•]\s*", "", s)
    if re.search(r"(?:板多多|1688|阿里巴巴).{0,120}(?:板多多|1688|阿里巴巴)", s):
        parts = re.split(r"\s*-\s*(?=板多多|阿里巴巴|1688工业品)", s)
        out = [
            re.sub(r"\*\*$", "", re.sub(r"^\*\*", "", p)).strip()
            for p in parts
            if p.strip() and not p.strip().startswith("|")
        ]
        if len(out) >= 2:
            return out
    parts = re.split(r"(?<=[。；）%）])\s*-\s*(?=[\u4e00-\u9fffA-Za-z*])", s)
    if len(parts) >= 2:
        return [
            re.sub(r"\*\*$", "", re.sub(r"^\*\*", "", p)).strip()
            for p in parts
            if p.strip() and "|" not in p[:3]
        ]
    # 必须两侧有空白，避免切开物料编码 CCL-FR4 / PP-7628
    parts = re.split(
        r"\s+-\s+(?=(?:覆铜板|高\s*TG|FR\d|半固化|PP-|CCL-|库存))",
        s,
    )
    if len(parts) >= 2:
        return [
            re.sub(r"\*\*$", "", re.sub(r"^\*\*", "", p)).strip()
            for p in parts
            if p.strip() and "|" not in p[:3]
        ]
    parts = re.split(r"(?<=[\s。；）%）])-\s+(?=[\u4e00-\u9fffA-Za-z*])", s)
    return [
        re.sub(r"\*\*$", "", re.sub(r"^\*\*", "", p)).strip()
        for p in parts
        if p.strip() and not p.strip().startswith("|")
    ]


def _parse_supply_item(item: str) -> dict | None:
    s = re.sub(r"^\*\*", "", item)
    s = re.sub(r"\*\*$", "", s).strip()
    if not s or "风险" in s[:4] or s.startswith("|"):
        return None
    name_m = re.match(r"^(.+?)[：:]", s)
    name = (name_m.group(1) if name_m else s.split("，")[0]).strip()
    if not name or len(name) > 40:
        return None
    sku_m = re.search(r"物料\s*([^；;]+)", s) or re.search(
        r"(\d+\s*个[^，,¥%（(]*)", s
    )
    sku = (sku_m.group(1) if sku_m else "").strip()
    amount_m = re.search(r"金额\s*¥?\s*([\d,.]+)", s)
    amount = amount_m.group(1) if amount_m else ""
    pct_m = re.search(r"占比约?\s*([\d.]+%)", s)
    pct = pct_m.group(1) if pct_m else ""
    role, credit = "", ""
    rm = re.search(r"角色\s*([^；;]+)", s)
    if rm:
        role = rm.group(1).strip()
    cm = re.search(r"信用\s*([A-D])", s)
    if cm:
        credit = cm.group(1)
    if not role or not credit:
        for inner in reversed(re.findall(r"（([^）]+)）", s)):
            if re.search(r"主供|备选|信用", inner):
                if not role:
                    r2 = re.search(r"(主供|备选|合作主供|对比备选|备选/比价)", inner)
                    role = r2.group(1) if r2 else inner.split("，")[0]
                if not credit:
                    c2 = re.search(r"信用(?:评级)?\s*([A-D])", inner)
                    credit = c2.group(1) if c2 else ""
                break
    if not role:
        r3 = re.search(r"(主供|备选/比价|备选|合作主供)", s)
        role = r3.group(1) if r3 else ""
    if not amount and not pct:
        return None
    return {
        "name": name,
        "sku": sku or "-",
        "amount": amount or "-",
        "pct": pct or "-",
        "role": role or "-",
        "credit": credit or "-",
    }


def expand_supply_and_risk_blocks(text: str) -> str:
    s = text or ""

    def _supply(m: re.Match[str]) -> str:
        body = m.group(1)
        if _looks_like_table(body):
            return m.group(0)
        items = _split_dash_items(body)
        rows = [r for r in (_parse_supply_item(it) for it in items) if r]
        if not rows:
            if len(items) >= 2 and not any("|" in it for it in items):
                return (
                    "\n\n**供应结构**\n\n"
                    + "\n".join(f"- {it}" for it in items)
                    + "\n\n"
                )
            return m.group(0)
        table_rows = [
            [r[k] for k in ("name", "sku", "amount", "pct", "role", "credit")]
            for r in rows
        ]
        return "\n\n" + emit_supply_table(table_rows)

    s = re.sub(
        r"\*\*供应结构\*\*[：:]?\s*([\s\S]*?)(?=\*\*风险|\n---\s*\n|\n## |\n### |$)",
        _supply,
        s,
    )

    def _risk(m: re.Match[str]) -> str:
        body = m.group(1)
        if _looks_like_table(body):
            return m.group(0)
        items = [
            it
            for it in _split_dash_items(body)
            if it
            and not it.startswith("风险")
            and "|" not in it
            and "序号" not in it
            and "风险说明" not in it
        ]
        if not items:
            return m.group(0)
        return "\n\n" + emit_risk_table(items)

    s = re.sub(
        r"\*\*风险要点?\*\*[：:]?\s*([\s\S]*?)(?=\n---\s*\n|\n## |\n### |\n\*\*(?:供应结构|风险要点|关键数字)\*\*|$)",
        _risk,
        s,
    )
    return s


def _parse_profile_chunk(title: str, rest: str) -> dict:
    name, role, share = title, "", ""
    tm = re.match(r"^(.+?[）)])\s*[-—–]\s*(.+)$", title) or re.match(
        r"^([^（(]+?)\s*[-—–]\s*(.+)$", title
    )
    if tm:
        name = tm.group(1).strip()
        tag = tm.group(2)
        rm = re.search(r"(主供|备选|散剪比价渠道|合作主供|对比备选)", tag)
        role = rm.group(1) if rm else tag.split("，")[0]
        sm = re.search(r"占比[^\s，,]*", tag) or re.search(
            r"[一二三四五六七八九十\d]+成", tag
        )
        share = sm.group(0) if sm else ""
    bullets = _split_dash_items(rest)
    coverage = lead = credit = note = ""
    for b in bullets:
        if "|" in b:
            continue
        if re.search(r"涵盖|供应|仅供|核心渠道|物料", b) and not coverage:
            coverage = re.sub(r"^[-•]\s*", "", b)[:40]
        elif "交期" in b and not lead:
            lead = re.sub(r"^[-•]\s*", "", b)[:36]
        elif "信用" in b and not credit:
            cm = re.search(r"[A-D]", b)
            credit = cm.group(0) if cm else b[:20]
            if re.search(r"稳定|波动", b):
                note = ((note + "；") if note else "") + re.sub(
                    r"^[-•]\s*", "", b
                )[:30]
        elif re.search(r"劣势|优势|风险|无卤|备选", b):
            note = ((note + "；") if note else "") + re.sub(r"^[-•]\s*", "", b)[
                :40
            ]
    if not share:
        sm = re.search(r"占比[^\s，,。]*", rest)
        share = sm.group(0) if sm else ""
    if not credit:
        cm = re.search(r"信用(?:评级)?\s*([A-D])", rest)
        credit = cm.group(1) if cm else ""
    return {
        "name": name,
        "role": role or "-",
        "share": share or "-",
        "coverage": coverage or "-",
        "lead": lead or "-",
        "credit": credit or "-",
        "note": note or "-",
    }


def expand_supplier_profile(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        heading, body = m.group(1), m.group(2)
        if _looks_like_table(body) and not re.search(
            r"对比项\s*\|+\s*对比项|/\s*信用\s*/|/\s*角色\s*/|/\s*优势\s*/", body
        ):
            return m.group(0)
        marks = list(re.finditer(r"\*\*([^*]+)\*\*", body))
        chunks: list[tuple[str, str]] = []
        if len(marks) >= 2:
            for i, mk in enumerate(marks):
                title = mk.group(1).strip()
                if len(title) < 2 or title.startswith("|"):
                    continue
                start = mk.end()
                end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
                chunks.append((title, body[start:end].strip()))
        else:
            parts = re.split(
                r"(?=(?:\*\*)?(?:板多多|1688工业品|阿里巴巴1688))", body
            )
            parts = [p for p in parts if p.strip()]
            for a in parts:
                t = re.sub(r"^\*\*", "", a)
                t = re.sub(r"\*\*", " ", t, count=1).strip()
                nm = re.match(
                    r"^(板多多[^\-\n]*|1688工业品[^\-\n]*|阿里巴巴1688[^\-\n]*)",
                    t,
                )
                name = nm.group(1) if nm else t[:20]
                chunks.append(
                    (name.strip(), t[len(name) :].lstrip("-：: ").strip())
                )
        if len(chunks) < 2:
            return m.group(0)
        parsed = [
            p
            for p in (_parse_profile_chunk(n, r) for n, r in chunks[:3])
            if p.get("name") and len(str(p["name"])) >= 2
        ]
        if len(parsed) < 2:
            return m.group(0)
        headers = ["对比项"] + [p["name"] for p in parsed]
        fields = [
            ["角色"] + [p["role"] for p in parsed],
            ["金额占比"] + [p["share"] for p in parsed],
            ["覆盖物料"] + [p["coverage"] for p in parsed],
            ["交期"] + [p["lead"] for p in parsed],
            ["信用"] + [p["credit"] for p in parsed],
            ["优势与风险"] + [p["note"] for p in parsed],
        ]
        lines = [
            "",
            heading.strip(),
            "",
            "| " + " | ".join(_cell_safe(h) for h in headers) + " |",
            "| " + " | ".join(["---"] * len(headers)) + " |",
        ]
        for row in fields:
            lines.append("| " + " | ".join(_cell_safe(c) for c in row) + " |")
        lines.append("")
        return "\n".join(lines)

    return re.sub(
        r"(#{2,3}\s+[^\n]*供应商画像)([\s\S]*?)(?=\n---\s*\n|\n## |\n### \d|\n### [^\d]|$)",
        _repl,
        text or "",
    )


def _extract_date_prices(segment: str) -> list[tuple[str, str]]:
    """抽出 (YYYY-MM, price)。兼容「2025-03：¥82.59」与「最低：2025-03 ¥82.59」。"""
    s = segment or ""
    pts = re.findall(r"(\d{4}-\d{2})\s*[：:]\s*¥\s*([\d.]+)", s)
    if len(pts) < 2:
        pts = re.findall(r"(\d{4}-\d{2})\s+¥\s*([\d.]+)", s)
    return [(a, b) for a, b in pts]


def _emit_price_trend_table(
    heading: str, rows: list[tuple[str, str, str, str, str]]
) -> str:
    lines = [
        heading.rstrip(),
        "",
        "双渠道价格对比如下：",
        "",
        "| 规格 / 渠道 | 起点价 | 终点价 | 涨幅 | 备注 |",
        "|-------------|--------|--------|------|------|",
    ]
    for r in rows:
        lines.append("| " + " | ".join(_cell_safe(x) for x in r) + " |")
    lines.append("")
    return "\n".join(lines)


def _parse_price_trend_rows(body: str) -> list[tuple[str, str, str, str, str]]:
    """从密文/列表解析板多多 / 1688 / 高TG 三行。"""
    body = body or ""
    # 板多多段：截到高TG或1688之前，避免把其它渠道日期价误归到主供
    bdd_seg = re.split(r"高\s*TG|1688", body, maxsplit=1)[0]
    pts = _extract_date_prices(bdd_seg)
    if len(pts) < 2:
        pts = _extract_date_prices(body)
    bdd_pct = re.search(r"累计涨幅\s*\*?\*?约?\s*([\d.]+%)", body)
    if not bdd_pct:
        bdd_pct = re.search(
            r"(?:板多多|FR4\s*1\.6mm)[^。\n]{0,80}?涨幅\s*\*?\*?约?\s*([\d.]+%)",
            body,
        )
    annual = re.search(r"年均约?\s*([\d.]+%)", body)

    s1688 = re.search(
        r"1688[^\n]{0,80}?¥\s*([\d.]+)[^\n]{0,40}?¥\s*([\d.]+)", body
    )
    if not s1688:
        s1688 = re.search(
            r"1688[^\n]{0,50}?从\s*¥\s*([\d.]+)\s*涨至\s*¥\s*([\d.]+)", body
        )
    s1688_pct = re.search(r"1688[^\n]{0,120}?涨幅\s*\*?\*?约?\s*([\d.]+%)", body)
    cheap = re.search(r"便宜\s*约?\s*([\d.\-~～]+%?)", body)
    tg = re.search(
        r"高\s*TG[^。\n]{0,50}?¥\s*([\d.]+)\s*[~～\-至到]\s*¥?\s*([\d.]+)",
        body,
    )

    rows: list[tuple[str, str, str, str, str]] = []
    if len(pts) >= 2:
        start_d, start_p = pts[0]
        end_d, end_p = pts[-1]
        note = f"年均约{annual.group(1)}" if annual else ""
        if len(pts) >= 3:
            note = (note + "；" if note else "") + f"中段 {pts[1][0]} ¥{pts[1][1]}"
        rows.append(
            (
                "FR4 1.6mm · 板多多",
                f"¥{start_p}（{start_d}）",
                f"¥{end_p}（{end_d}）",
                f"**{bdd_pct.group(1)}**" if bdd_pct else "-",
                note or "18个月稳步上行",
            )
        )
    else:
        # 无日期：风险要点常见「从 ¥82.59 上行至 ¥97.63，涨幅 18.2%」
        loose = re.search(
            r"(?:板多多|FR4\s*1\.6mm)[^¥\n]{0,40}¥\s*([\d.]+)[^¥\n]{0,40}¥\s*([\d.]+)"
            r"[^。\n]{0,40}?涨幅\s*\*?\*?约?\s*([\d.]+%)",
            body,
        )
        if not loose:
            loose = re.search(
                r"价格从\s*约?\s*¥\s*([\d.]+)[^¥\n]{0,40}¥\s*([\d.]+)"
                r"[^。\n]{0,40}?涨幅\s*\*?\*?约?\s*([\d.]+%)",
                body,
            )
        if loose:
            rows.append(
                (
                    "FR4 1.6mm · 板多多",
                    f"¥{loose.group(1)}",
                    f"¥{loose.group(2)}",
                    f"**{loose.group(3)}**",
                    f"年均约{annual.group(1)}" if annual else "18个月稳步上行",
                )
            )
    if s1688:
        cnote = (
            f"仍比板多多便宜约 {cheap.group(1)}" if cheap else "价低于板多多"
        )
        rows.append(
            (
                "FR4 1.6mm · 1688",
                f"¥{s1688.group(1)}",
                f"¥{s1688.group(2)}",
                f"**{s1688_pct.group(1)}**" if s1688_pct else "-",
                cnote,
            )
        )
    if tg:
        rows.append(
            (
                "高TG覆铜板",
                f"¥{tg.group(1)}",
                f"¥{tg.group(2)}",
                "相对稳定",
                "-",
            )
        )
    return rows


def _rows_from_price_table(body: str) -> list[tuple[str, str, str, str, str]]:
    out: list[tuple[str, str, str, str, str]] = []
    for line in (body or "").split("\n"):
        t = line.strip()
        if not t.startswith("|") or re.match(r"^[\s|:\-]+$", t):
            continue
        cells = [c.strip() for c in t.strip("|").split("|")]
        if len(cells) < 4 or "规格" in cells[0]:
            continue
        if re.match(r"^:?-{2,}", cells[0].replace(" ", "")):
            continue
        while len(cells) < 5:
            cells.append("-")
        out.append((cells[0], cells[1], cells[2], cells[3], cells[4]))
    return out


def _merge_price_rows(
    *groups: list[tuple[str, str, str, str, str]],
) -> list[tuple[str, str, str, str, str]]:
    """按渠道去重合并，板多多优先保留带日期的行。"""
    by_key: dict[str, tuple[str, str, str, str, str]] = {}

    def _key(name: str) -> str:
        if "板多多" in name:
            return "bdd"
        if "1688" in name:
            return "1688"
        if "高TG" in name.replace(" ", "") or "高 TG" in name:
            return "tg"
        return name

    for group in groups:
        for r in group:
            k = _key(r[0])
            prev = by_key.get(k)
            if not prev:
                by_key[k] = r
                continue
            # 已有行缺日期、新行带日期 → 替换
            if "（20" not in prev[1] and "（20" in r[1]:
                by_key[k] = r
    order = ["bdd", "1688", "tg"]
    rows = [by_key[k] for k in order if k in by_key]
    for k, r in by_key.items():
        if k not in order:
            rows.append(r)
    return rows


def expand_price_trend_blocks(text: str) -> str:
    """价格趋势密文 → 渠道对比表（板多多 / 1688 / 高TG）。"""
    s = text or ""
    # 标题粘正文：### 6.1 覆铜板价格趋势FR41.6mm…
    s = re.sub(
        r"(#{2,3}\s+\d+\.\d+\s+[^\n]{0,40}?(?:价格趋势|价格走势|采购额变化))"
        r"(?=FR|覆铜板与|板多多|高\s*TG|CCL|[A-Za-z0-9])",
        r"\1\n\n",
        s,
    )

    def _repl(m: re.Match[str]) -> str:
        heading, body = m.group(1), m.group(2)
        if "¥" not in body and "涨幅" not in body and "价格" not in body:
            return m.group(0)

        table_rows = _rows_from_price_table(body) if _looks_like_table(body) else []
        has_bdd = any("板多多" in r[0] for r in table_rows)
        # 完整表保留
        if table_rows and has_bdd and len(table_rows) >= 2:
            return m.group(0)

        parsed = _parse_price_trend_rows(body)
        # 残表缺板多多：整篇再捞一次（风险要点里常有涨价句）
        if table_rows and not has_bdd:
            parsed = _parse_price_trend_rows(m.string)
        # 表内已有渠道优先，parsed 只补缺（避免全文误匹配污染高TG）
        rows = _merge_price_rows(table_rows, parsed)
        if len(rows) < 1:
            return m.group(0)
        return _emit_price_trend_table(heading, rows)

    return re.sub(
        r"(#{2,3}\s+[^\n]*(?:价格趋势|价格走势)[^\n]*)\n+([\s\S]*?)"
        r"(?=\n#{2,3}\s+|\n---\s*\n|$)",
        _repl,
        s,
    )


def expand_conclusion_actions(text: str) -> str:
    s = text or ""
    s = re.sub(
        r"^(#{1,3}\s+[^\n]*结论)\s*\n+与行动建议\s*",
        r"\1与行动建议\n\n",
        s,
        flags=re.M,
    )
    s = re.sub(r"(结论与行动建议)\s*(?=\d+\.)", r"\1\n\n", s)
    s = re.sub(r"(#{1,3}\s+[^\n]*行动建议)\s*(?=\d+\.)", r"\1\n\n", s)

    def _repl(m: re.Match[str]) -> str:
        head, lst = m.group(1), m.group(2)
        if _looks_like_table(lst) or "| 序号 |" in lst or "|序号|" in lst:
            return m.group(0)
        items = []
        for im in re.finditer(
            r"([1-9]\d?)\.\s+\*\*([^*]+?)\*\*[：:]\s*([\s\S]*?)(?=(?:[1-9]\d?\.\s+\*\*)|$)",
            lst,
        ):
            raw_title = im.group(2).strip()
            body = re.sub(r"\s+", " ", im.group(3)).strip()
            title, priority = raw_title, ""
            pm = re.match(r"^(.+?)[（(]([^）)]+)[）)]$", raw_title)
            if pm:
                title, priority = pm.group(1).strip(), pm.group(2).strip()
            items.append((im.group(1), title, priority, body))
        if len(items) < 2:
            return m.group(0)
        lines = [
            head.rstrip() + "\n",
            "| 序号 | 事项 | 优先级 | 建议 |",
            "|------|------|--------|------|",
        ]
        for n, title, priority, body in items:
            lines.append(
                f"| {n} | {_cell_safe(title)} | {_cell_safe(_normalize_action_priority(priority or '-'))} | {_cell_safe(_clean_action_body(body))} |"
            )
        lines.append("")
        # 多留空行，避免表尾与后续 --- 粘连（二次 normalize 才补空会破坏幂等）
        return "\n".join(lines) + "\n"

    s = re.sub(
        r"(#{1,3}\s+[^\n]*(?:结论与行动建议|结论|行动建议)[^\n]*\n+)"
        r"((?:[1-9]\d?\.\s+\*\*[^*\n]+?\*\*[：:][^\n]*(?:\n(?![1-9]\d?\.\s+|#{1,3}\s+|---)[^\n]*)*\n?)+)",
        _repl,
        s,
    )
    return s


def audit_and_repair_report(text: str) -> str:
    """终审：修被二次重整弄坏的表、斜杠伪表、粘连说明。"""
    s = text or ""
    s = detach_media_from_pipe_tables(s)
    s = _fix_split_headings(s)
    s = _detach_section_glues(s)
    s = _repair_fragmented_supply_and_risk_tables(s)
    s = _merge_duplicate_risk_sections(s)
    s = _purge_fake_risk_rows(s)
    s = detach_media_from_pipe_tables(s)
    s = _merge_incomplete_table_rows(s)
    s = _repair_comparison_advantage_rows(s)
    s = _repair_metrics_table_holding_risks(s)
    s = _repair_slash_pseudo_tables(s)
    s = _repair_nested_risk_tables(s)
    s = _repair_broken_profile_tables(s)
    s = _repair_broken_action_and_quickcheck(s)
    s = _repair_orphan_action_rows(s)
    s = merge_orphan_table_name_rows(s)
    s = _detach_section_glues(s)  # 终审后再拆一次粘连
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s


def _detach_section_glues(text: str) -> str:
    """图片/冒号/管道与章节标题粘连 → 强制拆开。"""
    s = text or ""
    s = re.sub(
        r"(\]\([^)]+\))\s*(\*\*(?:供应结构|风险要点|关键数字)\*\*)",
        r"\1\n\n\2",
        s,
    )
    s = re.sub(
        r"(\*\*(?:供应结构|风险要点)\*\*)[：:]\s*",
        r"\1\n\n",
        s,
    )
    s = re.sub(r"(\*\*(?:供应结构|风险要点)\*\*)[ \t]*\|", r"\1\n\n|", s)
    # 无加粗时：风险要点：|序号|
    s = re.sub(
        r"(?<!\*)(供应结构|风险要点)[：:][ \t]*\|",
        r"**\1**\n\n|",
        s,
    )
    return s


_IMG_MD = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_RISK_STATUS_EMOJI = re.compile(r"[🔴🟡🟢🟠]|⚠️")


def _is_fake_risk_desc(desc: str) -> bool:
    """金额占比/渠道份额误入风险表；图/残片也不算风险行。"""
    d = (desc or "").strip()
    if not d:
        return True
    if _IMG_MD.search(d) and not _IMG_MD.sub("", d).strip():
        return True
    if re.fullmatch(r"MSL\s*=?\s*\d+(?:\s*[-–]\s*\d+)?", d, re.I):
        return True
    if re.search(
        r"(库存|安全|替代|单源|涨|交期|效期|到期|预警|断供|缺口|无替代|缺料|"
        r"潮敏|双渠道|覆盖|信用|品质|批次)",
        d,
    ):
        return False
    if re.search(r"¥\s*[\d,]+\s*[（(]?\s*\d+\.?\d*\s*%", d):
        return True
    if re.match(
        r"^(?:板多多|阿里|1688|立创|华强).{0,48}\d+\.?\d*\s*%", d
    ):
        return True
    if "¥" in d and "%" in d and len(d) < 48:
        return True
    return False


def _split_mashed_risk_desc(desc: str) -> list[str]:
    """多条风险挤在一格：`🔴…- 🟡…- 🟢…` → 多条独立说明。"""
    d = _IMG_MD.sub("", (desc or "").strip()).strip(" -–—\t")
    if not d:
        return []
    # 粘进下一行序号：`…压力低 2 MSL 1 - 1`
    d = re.sub(
        r"\s+(\d{1,3}\s+(?:MSL\b|[🔴🟡🟢🟠]|⚠️))",
        r"\n\1",
        d,
        flags=re.I,
    )
    if len(_RISK_STATUS_EMOJI.findall(d)) < 2 and "\n" not in d:
        return [d]
    parts = re.split(r"(?=(?:[🔴🟡🟢🟠]|⚠️))", d)
    flat: list[str] = []
    for p in parts:
        for q in p.split("\n"):
            q = q.strip(" -–—\t")
            if len(q) >= 4 and not _is_fake_risk_desc(q):
                flat.append(q)
    if len(flat) >= 2:
        return flat
    one = d.replace("\n", " ").strip()
    return [one] if one else []


def _extract_risk_items_from_block(body: str) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()

    def _push(desc: str) -> None:
        for part in _split_mashed_risk_desc(desc):
            if part in ("风险说明", "序号") or _is_fake_risk_desc(part):
                continue
            if len(part) < 6:
                continue
            key = re.sub(r"\s+", "", part)[:48]
            if key in seen:
                continue
            seen.add(key)
            items.append(part)

    for m in re.finditer(
        r"^\|\s*\d+\s*\|\s*([^|]+?)\s*\|?\s*$", body or "", re.M
    ):
        _push(m.group(1).strip())
    if not items:
        for it in _risk_items_from_mangled_block("**风险要点**\n" + (body or "")):
            _push(it)
    return items


def _merge_duplicate_risk_sections(text: str) -> str:
    """摘要里多个「风险要点」合并为一张真风险表。"""
    s = text or ""
    # 仅处理文首到「## 二」或第一个 ## 二/三…
    m = re.search(r"\n##\s*[二三四五六七]", s)
    head, tail = (s[: m.start()], s[m.start() :]) if m else (s, "")
    blocks = list(
        re.finditer(
            r"\*\*风险要点\*\*\s*\n+([\s\S]*?)(?=\n\*\*(?:供应结构|风险要点|关键数字)\*\*|\n##\s|\n---\s*\n|$)",
            head,
        )
    )
    if len(blocks) < 1:
        return s
    all_items: list[str] = []
    seen: set[str] = set()
    for b in blocks:
        for it in _extract_risk_items_from_block(b.group(1)):
            key = re.sub(r"\s+", "", it)[:40]
            if key in seen:
                continue
            seen.add(key)
            all_items.append(it)
    if not all_items:
        # 全是伪行：删掉所有风险块
        new_head = re.sub(
            r"\n*\*\*风险要点\*\*\s*\n+(?:\|[^\n]*\n*)+",
            "\n\n",
            head,
        )
        return new_head + tail

    # 删掉原有风险块，在供应结构表（或图表）后插入一张
    new_head = re.sub(
        r"\n*\*\*风险要点\*\*\s*\n+(?:\|[^\n]*\n*)+",
        "\n\n",
        head,
    )
    risk_md = emit_risk_table(all_items)
    # 插在供应结构段落后；否则摘要末
    insert_at = None
    sm = re.search(
        r"(\*\*供应结构\*\*\s*\n+(?:\|[^\n]+\n)+)(\n*!\[|\n*---|\n*##|\n*$)",
        new_head,
    )
    if sm:
        insert_at = sm.end(1)
    else:
        im = list(re.finditer(r"!\[[^\]]*\]\([^)]+\)", new_head))
        if im:
            insert_at = im[-1].end()
    if insert_at is None:
        new_head = new_head.rstrip() + "\n\n" + risk_md
    else:
        new_head = (
            new_head[:insert_at].rstrip()
            + "\n\n"
            + risk_md
            + new_head[insert_at:].lstrip("\n")
        )
    return re.sub(r"\n{3,}", "\n\n", new_head) + tail


def _purge_fake_risk_rows(text: str) -> str:
    """单段风险表内去掉金额占比伪行。"""

    def _repl(m: re.Match[str]) -> str:
        body = m.group(1)
        items = _extract_risk_items_from_block(body)
        if not items:
            return "\n\n"
        return "\n\n" + emit_risk_table(items)

    return re.sub(
        r"\*\*风险要点\*\*\s*\n+((?:\|[^\n]*\n*)+)",
        _repl,
        text or "",
    )


_SUPPLY_HEADER_WORDS = {
    "供应商",
    "涉及物料",
    "物料",
    "金额",
    "金额 (¥)",
    "金额(¥)",
    "占比",
    "角色",
    "信用",
}


def _is_fragmented_pipe_block(body: str) -> bool:
    """表头被拆成多行、或多段假分隔 → 视为碎片表。"""
    if not body or "|" not in body:
        return False
    # 仍出现「占比/角色/信用」独占短行 = 表头竖切
    if re.search(r"^\|\s*(占比|角色|信用|涉及物料)\s*\|", body, re.M):
        return True
    if re.search(r"\*\*供应结构\*\*\s*\|?\s*供应商", body):
        return True
    if re.search(r"^\|\s*供应商\s*\|?\s*$", body, re.M):
        return True
    if re.search(r"\|供应商\|", body) and re.search(
        r"\|(?:涉及)?物料\|", body
    ):
        return True
    sep_n = len(re.findall(r"^\|[\s|:\-]+\|$", body, re.M))
    if sep_n >= 2 and re.search(r"板多多|1688", body):
        return True
    # 健康：单行表头含供应商+金额/占比 且列够
    for line in body.split("\n"):
        t = line.strip()
        if (
            t.startswith("|")
            and "供应商" in t
            and ("金额" in t or "占比" in t)
            and "角色" in t
            and t.count("|") >= 6
        ):
            return False
    return False


def _flatten_pipe_cells(block: str) -> list[str]:
    cells: list[str] = []
    for line in block.split("\n"):
        t = line.strip()
        if not t.startswith("|"):
            continue
        if re.match(r"^[\s|:\-]+$", t):
            continue
        # 图片粘在表行：剥掉
        t = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", t)
        parts = [c.strip() for c in t.strip("|").split("|")]
        for p in parts:
            if not p:
                continue
            if p in _SUPPLY_HEADER_WORDS or re.fullmatch(r"金额\s*\(¥\)", p):
                continue
            if p in ("序号", "风险说明"):
                continue
            cells.append(p)
    return cells


def _looks_like_supplier_name(s: str) -> bool:
    if re.search(r"CCL-|PCB-|FR-?\d|PP-|HIGH-?TG|¥|%|^\d|交期|库存", s):
        return False
    return bool(
        re.search(r"板多多|1688工业|阿里巴巴|立创|华强|得捷|SUP-", s)
    )


def _repair_fragmented_supply_and_risk_tables(text: str) -> str:
    """重建被拆成多行的供应结构 / 风险要点表（模型常把表头竖着写）。"""

    def _supply_repl(m: re.Match[str]) -> str:
        full, body = m.group(0), m.group(1)
        # 粘在表尾的图片先提出来
        imgs = re.findall(r"!\[[^\]]*\]\([^)]+\)", body)
        body_wo = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", body)
        if not _is_fragmented_pipe_block(body_wo) and not _is_fragmented_pipe_block(
            "**供应结构**\n" + body_wo
        ):
            return full
        cells = _flatten_pipe_cells(body_wo)
        rows: list[list[str]] = []
        i = 0
        while i < len(cells):
            if not _looks_like_supplier_name(cells[i]):
                i += 1
                continue
            name = cells[i]
            i += 1
            vals: list[str] = []
            while i < len(cells) and len(vals) < 5:
                if _looks_like_supplier_name(cells[i]):
                    break
                vals.append(cells[i])
                i += 1
            while len(vals) < 5:
                vals.append("-")
            rows.append([name] + vals[:5])
        if len(rows) < 1:
            return full
        out = emit_supply_table(rows)
        for img in imgs:
            out += f"\n{img}\n"
        return out

    def _risk_repl(m: re.Match[str]) -> str:
        full, body = m.group(0), m.group(1)
        mangled = bool(
            re.search(r"^\d+[\.、]\s+", body, re.M)
            or re.search(r"^\d+[\.、]\s*\*\*[^*]*\|", body, re.M)
            or re.search(r"\|\s*\d+\s*\|[^|\n]*\*\*\s*$", body, re.M)
        )
        good = re.findall(r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|", body, re.M)
        if (
            not mangled
            and good
            and all(len(d.strip()) >= 12 and "序号" not in d for _, d in good)
        ):
            return full

        imgs = re.findall(r"!\[[^\]]*\]\([^)]+\)", body)
        if mangled or (
            good and any(len(d.strip()) < 8 for _, d in good)
        ):
            clean = _risk_items_from_mangled_block("**风险要点**\n" + body)
        else:
            body_wo = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", body)
            prose = re.sub(r"^\|[^\n]*$", "", body_wo, flags=re.M)
            prose = re.sub(r"\n{2,}", "\n", prose).strip()
            prose = re.sub(r"^(序号|风险说明)\s*", "", prose)
            if not prose or len(prose) < 8:
                return full
            parts = re.split(r"(?:\s+|\n)+(?=\d+(?:[\.、]\s*|\s+)\*\*)", prose)
            parts = [p.strip() for p in parts if p.strip()]
            if len(parts) < 2:
                parts = _split_dash_items(prose)
            if len(parts) < 1:
                parts = [prose]
            clean = []
            for p in parts:
                p = re.sub(r"^\d+\s+", "", p)
                p = re.sub(r"^\d+[\.、]\s*", "", p)
                p = re.sub(r"\*\*([^*]+)\*\*", r"\1", p)
                p = p.replace("**", "").strip()
                if p.startswith("|") or p in ("序号", "风险说明"):
                    continue
                if len(p) >= 6:
                    clean.append(p)
        if not clean:
            return full
        out = emit_risk_table(clean)
        for img in imgs:
            out += f"\n{img}\n"
        return out

    s = text or ""
    # 供应结构粘表头：**供应结构**|供应商| 或 **风险要点**：|
    s = re.sub(r"(\*\*供应结构\*\*)[：:]?\s*\|", r"\1\n\n|", s)
    s = re.sub(r"(\*\*风险要点\*\*)[：:]?\s*\|", r"\1\n\n|", s)
    # 图片粘风险/供应标题
    s = re.sub(
        r"(\]\([^)]+\))\s*(\*\*(?:风险要点|供应结构)\*\*)",
        r"\1\n\n\2",
        s,
    )

    s = re.sub(
        r"\*\*供应结构\*\*\s*\n+([\s\S]*?)(?=\*\*风险|\n---\s*\n|\n## |\n### |$)",
        _supply_repl,
        s,
    )
    s = re.sub(
        r"\*\*风险要点?\*\*\s*\n+([\s\S]*?)(?=\n---\s*\n|\n## |\n### |\n\*\*(?:供应结构|风险要点|关键数字)\*\*|$)",
        _risk_repl,
        s,
    )
    return s


def _repair_comparison_advantage_rows(text: str) -> str:
    """对比表「1688价格优势|- 便宜约10%|」→ 数值归到 1688 列。"""
    out: list[str] = []
    for line in (text or "").split("\n"):
        t = line.strip()
        if not t.startswith("|") or re.match(r"^[\s|:\-]+$", t):
            out.append(line)
            continue
        cells = [c.strip() for c in t.strip("|").split("|")]
        if len(cells) < 2:
            out.append(line)
            continue
        label = cells[0]
        # 仅处理「…价格优势」这类行，勿误伤「FR4·1688」趋势行（备注里常有「便宜」）
        if not re.search(r"价格优势|(?<![/\w])优势$", label):
            out.append(line)
            continue
        if not re.search(r"1688|板多多|价格优势", label):
            out.append(line)
            continue
        raw_vals = [c for c in cells[1:] if c]
        val = ""
        for v in raw_vals:
            if v in ("-", "—", "–"):
                continue
            val = re.sub(r"^[-—–]\s*", "", v).strip() or v
            break
        if not val:
            out.append(line)
            continue
        if "1688" in label:
            out.append(f"| 价格优势 | - | {_cell_safe(val)} |")
        elif "板多多" in label:
            out.append(f"| 价格优势 | {_cell_safe(val)} | - |")
        else:
            out.append(line)
    return "\n".join(out)


def _fix_split_headings(text: str) -> str:
    """### 4.1 覆铜\\n\\n板供应商对比 → ### 4.1 覆铜板供应商对比"""
    s = text or ""
    s = re.sub(
        r"(#{2,3}\s+\d+(?:\.\d+)?\s*[^\n]*?覆铜)\s*\n+\s*(板[^\n]*)",
        r"\1\2",
        s,
    )
    s = re.sub(
        r"(#{2,3}\s+\d+(?:\.\d+)?\s*[^\n]*?半固)\s*\n+\s*(化片[^\n]*)",
        r"\1\2",
        s,
    )
    return s


def _merge_incomplete_table_rows(text: str) -> str:
    """把 `|交期（FR4）` + `|3天|2天|` 合并回同一行；丢掉误插的假分隔行。"""
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        t = raw.strip()
        if t.startswith("|") and not re.match(r"^[\s|:\-]+$", t):
            body = t.strip("|")
            cells = [c.strip() for c in body.split("|")]
            # 残行：只有标签一格，或未以 | 收尾且列不足
            incomplete = (len(cells) == 1 and len(cells[0]) >= 2) or (
                not t.endswith("|") and len(cells) <= 2
            )
            if incomplete:
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                nxt = lines[j].strip() if j < len(lines) else ""
                if (
                    nxt.startswith("|")
                    and not re.match(r"^[\s|:\-]+$", nxt)
                    and "对比项" not in nxt
                ):
                    vals = [c.strip() for c in nxt.strip("|").split("|")]
                    vals = [v for v in vals if v != ""]
                    # 短单元格更像数值（3天 / 2天 / ¥82）
                    if vals and all(len(v) <= 28 for v in vals) and not re.match(
                        r"^(供应商|物料|指标|序号)", vals[0]
                    ):
                        label = cells[0]
                        out.append(
                            "| "
                            + _cell_safe(label)
                            + " | "
                            + " | ".join(_cell_safe(v) for v in vals)
                            + " |"
                        )
                        # 跳过假表头分隔 `|---|---|`
                        k = j + 1
                        while k < len(lines) and not lines[k].strip():
                            k += 1
                        if k < len(lines) and re.match(
                            r"^\|[\s|:\-]+\|$", lines[k].strip()
                        ):
                            k += 1
                        i = k
                        continue
        out.append(raw)
        i += 1
    return "\n".join(out)


_METRIC_LABEL = re.compile(
    r"^(?:SKU|sku|累计|采购|订单|品类|排名|数量|金额|笔数|占比|总额|均价)"
)
_RISK_HINT = re.compile(
    r"库存|安全库存|替代|单源|交期|预警|近效期|缺料|涨幅|风险|无卤|集中"
)


def _repair_metrics_table_holding_risks(text: str) -> str:
    """摘要里误把风险写进「指标|数值」表 → 拆成真指标表 + 风险要点表。"""

    def _fix(m: re.Match[str]) -> str:
        block = m.group(0)
        rows = re.findall(r"^\|([^\n]+)\|$", block, re.M)
        if len(rows) < 2:
            return block
        # 跳过表头与分隔
        data: list[tuple[str, str]] = []
        for r in rows[1:]:
            if re.match(r"^[\s|:\-]+$", r.replace("|", "")):
                continue
            parts = [c.strip() for c in r.split("|")]
            parts = [p for p in parts if p is not None]
            if len(parts) < 2:
                continue
            a, b = parts[0], parts[1]
            if re.fullmatch(r":?-{2,}:?", a) or a in ("指标", "数值"):
                continue
            data.append((a, b))
        if not data:
            return block

        metrics: list[tuple[str, str]] = []
        risks: list[str] = []
        for a, b in data:
            # 序号 + 长说明
            if re.fullmatch(r"\d+", a) and len(b) >= 12:
                risks.append(b)
                continue
            if re.fullmatch(r"\d+", b) and len(a) >= 12:
                risks.append(a)
                continue
            # 分隔符残片当数值
            if b in ("---", "—", "-", "------") and len(a) >= 8:
                risks.append(a)
                continue
            if _METRIC_LABEL.match(a) and len(a) <= 20 and len(b) <= 40:
                metrics.append((a, b))
                continue
            if _RISK_HINT.search(a) or _RISK_HINT.search(b):
                risks.append(a if len(a) >= len(b) else b)
                continue
            # 默认：短标签+短值当指标，否则当风险
            if len(a) <= 16 and len(b) <= 24 and not _RISK_HINT.search(a + b):
                metrics.append((a, b))
            else:
                risks.append(a if len(a) >= len(b) else b)

        if len(risks) < 1:
            return block

        parts_out: list[str] = []
        if metrics:
            parts_out.extend(
                [
                    "| 指标 | 数值 |",
                    "|------|------|",
                ]
            )
            for lab, val in metrics:
                parts_out.append(f"| {_cell_safe(lab)} | {_cell_safe(val)} |")
            parts_out.append("")
        parts_out.extend(
            [
                "**风险要点**",
                "",
                "| 序号 | 风险说明 |",
                "|------|----------|",
            ]
        )
        for i, desc in enumerate(risks, 1):
            parts_out.append(f"| {i} | {_cell_safe(desc)} |")
        parts_out.append("")
        return "\n".join(parts_out)

    s = re.sub(
        r"\|[ \t]*指标[ \t]*\|[ \t]*数值[ \t]*\|[ \t]*\n\|[-:| \t]+\|[ \t]*\n(?:\|[^\n]+\|\n?)+",
        _fix,
        text or "",
    )
    # 风险表后单独掉队的涨价/交期说明 → 并入下一序号
    def _append_orphan_risk(m: re.Match[str]) -> str:
        block, orphan = m.group(1), m.group(2).strip()
        if len(orphan) < 12 or orphan.startswith("|") or orphan.startswith("#"):
            return m.group(0)
        nums = re.findall(r"^\|\s*(\d+)\s*\|", block, re.M)
        n = int(nums[-1]) + 1 if nums else 1
        return block.rstrip() + f"\n| {n} | {_cell_safe(orphan)} |\n\n"

    s = re.sub(
        r"(\*\*风险要点\*\*\s*\n+(?:\|[^\n]+\n)+)\n+([^\n|#>][^\n]{20,}(?:涨幅|上行|交期|库存|单源)[^\n]*)\n",
        _append_orphan_risk,
        s,
    )
    s = _ensure_summary_kpi_table(s)
    return s


def _ensure_summary_kpi_table(text: str) -> str:
    """摘要有体量数字但缺 KPI 表时，从首段补一张「指标|数值」。"""

    def _fix(m: re.Match[str]) -> str:
        head, body = m.group(1), m.group(2)
        if re.search(r"\|[ \t]*指标[ \t]*\|", body):
            return m.group(0)
        prose = body.strip()
        rows: list[tuple[str, str]] = []
        sku = re.search(
            r"(\d+)\s*个\s*SKU|共\s*(\d+)\s*个\s*SKU|覆盖\s*\*?\*?(\d+)\s*个",
            prose,
            re.I,
        )
        orders = re.search(r"累计\s*(\d+)\s*笔|(\d+)\s*笔订单", prose)
        amt = re.search(r"金额\s*¥\s*([\d,]+)|¥\s*([\d,]+)", prose)
        share = re.search(r"占总采购额\s*([\d.]+%)", prose)
        rank = re.search(
            r"第\s*([一二三四五六七八九十\d]+)\s*大|排名\s*\*?\*?第\s*(\d+)", prose
        )
        if sku:
            rows.append(("SKU 数", next(g for g in sku.groups() if g)))
        if orders:
            rows.append(("订单笔数", next(g for g in orders.groups() if g)))
        if amt:
            rows.append(("累计采购金额", "¥" + next(g for g in amt.groups() if g)))
        if share:
            rows.append(("占总采购额", share.group(1)))
        if rank:
            rows.append(("品类地位", "第" + next(g for g in rank.groups() if g) + "大采购品类"))
        if len(rows) < 2:
            return m.group(0)
        lines = [
            head.rstrip("\n") + "\n",
            prose,
            "",
            "| 指标 | 数值 |",
            "|------|------|",
        ]
        for a, b in rows:
            lines.append(f"| {_cell_safe(a)} | {_cell_safe(b)} |")
        lines.append("")
        return "\n".join(lines)

    return re.sub(
        r"(##\s*一、摘要\s*\n+)([\s\S]*?)(?=\n\*\*风险要点\*\*|\n\*\*供应结构\*\*|\n##\s)",
        _fix,
        text or "",
    )


def _repair_orphan_action_rows(text: str) -> str:
    """结论行动表后漏掉的 `6 事项 🟢中 说明` 拉回表内。"""
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        # 检测刚结束的行动建议表（含「优先级」列）
        if re.match(r"^\|\s*\d+\s*\|", line.strip()) and i > 0:
            # 向后收集连续孤儿行
            j = i + 1
            orphans: list[str] = []
            while j < len(lines):
                t = lines[j].strip()
                if not t:
                    j += 1
                    # 允许一个空行
                    if orphans:
                        break
                    continue
                if t.startswith("|") or t.startswith("#") or t.startswith("---") or t.startswith(">"):
                    break
                m = re.match(
                    r"^(\d+)\.?\s+(?:\*\*)?(.+?)(?:\*\*)?\s+(🔴|🟡|🟢)\s*(紧急|高|中|低)?\s*(.*)$",
                    t,
                )
                if not m:
                    break
                n, title, emoji, pri, body = m.groups()
                pri_s = _normalize_action_priority(
                    f"{emoji} {pri}".strip() if pri else emoji
                )
                orphans.append(
                    f"| {n} | {_cell_safe(title.strip())} | {_cell_safe(pri_s)} | {_cell_safe(_clean_action_body(body))} |"
                )
                j += 1
            if orphans:
                # 确认上方近期有行动表头
                window = "\n".join(out[-12:])
                if "| 序号 |" in window and ("优先级" in window or "事项" in window):
                    out.extend(orphans)
                    i = j - 1
        i += 1
    return "\n".join(out)


_ACTION_PRI_WORD = r"(?:紧急|高|中|低)"
_ACTION_EMOJI = r"[🔴🟡🟢🟠]"
_QUICK_CHANNEL = (
    r"(?:立创商城|华强电子网|得捷电子(?:\s*Digi-Key)?|"
    r"Digi-Key(?:（[^）]+）)?(?:\+立创)?|"
    r"板多多|1688(?:工业品)?|暂无渠道(?:（[^）]+）)?)"
)


def _blankish(c: object) -> bool:
    t = str(c or "").strip()
    return (not t) or t in ("-", "—", "–", "|||", "�", "\ufffd")


def _normalize_action_priority(pri: str) -> str:
    """行动表优先级只保留文字：紧急/高/中/低，禁止 emoji（易显示为 �）。"""
    raw = str(pri or "")
    for label in ("紧急", "高", "中", "低"):
        if label in raw:
            return label
    if "🔴" in raw:
        return "紧急"
    if "🟢" in raw:
        return "低"
    if "🟡" in raw or "🟠" in raw:
        return "中"
    t = re.sub(r"[🔴🟡🟢🟠⚠️\ufffd]", "", raw)
    t = re.sub(r"[\ud800-\udfff]", "", t).strip()
    return t or "-"


def _clean_action_body(body: str) -> str:
    b = str(body or "")
    b = b.replace("\ufffd", "")
    b = re.sub(r"[\ud800-\udfff]", "", b)
    b = re.sub(r"^[🔴🟡🟢🟠⚠️]+\s*(?:紧急|高|中|低)?\s*", "", b)
    return b.strip(" -–—\t")


def _parse_action_pipe_rows(block: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in block:
        t = line.strip()
        if not t.startswith("|") or re.match(r"^\|[\s|:\-]+\|$", t):
            continue
        cells = [c.strip() for c in t.strip("|").split("|")]
        if not cells or cells[0] in ("序号",) or "事项" in cells[0]:
            continue
        if not re.match(r"^\d+$", cells[0] or ""):
            continue
        while len(cells) < 4:
            cells.append("")
        rows.append(cells[:4])
    return rows


def _extract_mashed_action_items(prose: str) -> list[list[str]]:
    """从溢出散文解析行动项：`🔴紧急 body 2 标题 🟡高 body…`（亦认 `2.`）。"""
    s = (prose or "").strip()
    if not s:
        return []
    s = re.split(r"(?=###|\n\s*---\s*$)", s, maxsplit=1)[0].strip()
    s = re.sub(r"[|]+", " ", s)
    s = re.sub(r"-{3,}", " ", s)
    s = re.sub(r"\s+", " ", s)
    items: list[list[str]] = []
    mark_re = re.compile(
        rf"(?:(?<=\s)|^)(\d{{1,2}})\.?\s+(.+?)\s+({_ACTION_EMOJI})\s*({_ACTION_PRI_WORD})?"
    )
    marks = list(mark_re.finditer(s))
    prefix = s[: marks[0].start()].strip() if marks else s
    if prefix:
        lm = re.match(
            rf"^({_ACTION_EMOJI})\s*({_ACTION_PRI_WORD})?\s*(.*)$",
            prefix,
        )
        if lm:
            pri = _normalize_action_priority(
                f"{lm.group(1)} {lm.group(2)}".strip() if lm.group(2) else lm.group(1)
            )
            body = _clean_action_body(lm.group(3) or "")
            if body:
                items.append(["1", "", pri, body])
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(s)
        body = _clean_action_body(s[m.end() : end])
        pri = _normalize_action_priority(
            f"{m.group(3)} {m.group(4)}".strip() if m.group(4) else m.group(3)
        )
        title = m.group(2).strip().rstrip(".")
        items.append([m.group(1), title, pri, body])
    return items


def _parse_quickcheck_rows_from_body(body: str) -> list[list[str]]:
    raw = (body or "").strip()
    raw = re.sub(r"^场景\s+推荐渠道\s+理由\s+(?:-{2,}[ \t]*)+", "", raw)
    raw = re.sub(r"[|]+", " ", raw)
    raw = re.sub(r"-{3,}", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if not raw:
        return []
    marks = list(re.finditer(r"\*\*([^*]+)\*\*", raw))
    rows: list[list[str]] = []
    i = 0
    while i < len(marks):
        scene = marks[i].group(1).strip()
        start = marks[i].end()
        if i + 1 < len(marks) and not raw[start : marks[i + 1].start()].strip():
            channel = marks[i + 1].group(1).strip()
            end = marks[i + 2].start() if i + 2 < len(marks) else len(raw)
            reason = raw[marks[i + 1].end() : end].strip()
            if scene and channel:
                rows.append([scene, channel, reason or "-"])
            i += 2
            continue
        end = marks[i + 1].start() if i + 1 < len(marks) else len(raw)
        rest = raw[start:end].strip()
        cm = re.match(rf"^({_QUICK_CHANNEL})\s+(.+)$", rest)
        if cm:
            rows.append([scene, cm.group(1).strip(), cm.group(2).strip()])
        i += 1
    return rows


def _merge_action_row_dicts(
    table_rows: list[list[str]], spilled: list[list[str]]
) -> list[list[str]]:
    by_n: dict[str, list[str]] = {}
    for r in table_rows:
        by_n[r[0]] = [r[0], r[1], r[2], r[3]]
    for n, title, pri, body in spilled:
        if n in by_n:
            old = by_n[n]
            by_n[n] = [
                n,
                old[1] if not _blankish(old[1]) else title,
                old[2] if not _blankish(old[2]) else pri,
                old[3] if not _blankish(old[3]) else body,
            ]
        else:
            by_n[n] = [n, title, pri, body]
    # 序号排序
    def _key(k: str) -> int:
        return int(k) if k.isdigit() else 999

    out = []
    for k in sorted(by_n.keys(), key=_key):
        n, title, pri, body = by_n[k]
        if _blankish(title) and _blankish(body):
            continue
        out.append(
            [
                n,
                title or "-",
                pri or "-",
                body or "-",
            ]
        )
    return out


def _emit_action_table(rows: list[list[str]]) -> str:
    lines = [
        "| 序号 | 事项 | 优先级 | 建议 |",
        "| ------ | ------ | ------ | ------ |",
    ]
    for n, title, pri, body in rows:
        lines.append(
            f"| {n} | {_cell_safe(title)} | {_cell_safe(_normalize_action_priority(pri))} | {_cell_safe(_clean_action_body(body))} |"
        )
    return "\n".join(lines) + "\n"


def _parse_quickcheck_row(chunk: str) -> list[str] | None:
    """兼容旧调用；新路径请用 _parse_quickcheck_rows_from_body。"""
    rows = _parse_quickcheck_rows_from_body(chunk)
    return rows[0] if rows else None


def _repair_selection_quickcheck(text: str) -> str:
    """`###选型建议速查 场景 推荐渠道 理由 ------ … **场景** 渠道 理由` → GFM 表。"""

    def _repl(m: re.Match[str]) -> str:
        heading = m.group(1)
        heading = re.sub(r"^(#{1,3})\s*", r"\1 ", heading).strip()
        body = m.group(2) or ""
        if re.search(r"^\|\s*场景\s*\|", body, re.M) and body.count("\n") >= 3:
            return m.group(0)
        rows = _parse_quickcheck_rows_from_body(body)
        if len(rows) < 2:
            return m.group(0)
        table = (
            "| 场景 | 推荐渠道 | 理由 |\n"
            "| ------ | ------ | ------ |\n"
            + "\n".join(
                f"| {_cell_safe(a)} | {_cell_safe(b)} | {_cell_safe(c)} |"
                for a, b, c in rows
            )
            + "\n"
        )
        return f"{heading}\n\n{table}\n"

    s = re.sub(r"([^\n#])(#{1,3}\s*选型建议速查)", r"\1\n\n\2", text or "")
    s = re.sub(r"^(#{1,3})(选型建议速查)", r"\1 \2", s, flags=re.M)
    return re.sub(
        r"(#{1,3}\s*选型建议速查)\s*([\s\S]*?)(?=\n---\s*\n|\n##\s|\n###\s(?!选型)|\Z)",
        _repl,
        s,
    )


def _repair_action_table_spill(text: str) -> str:
    """行动表只有残行，优先级/建议溢出到表后挤成一段 → 重建完整行动表。"""
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if (
            line.strip().startswith("|")
            and "序号" in line
            and "事项" in line
            and "优先级" in line
        ):
            block = [line]
            i += 1
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i])
                i += 1
            while i < len(lines) and not lines[i].strip():
                i += 1
            spill_parts: list[str] = []
            while i < len(lines):
                raw = lines[i]
                t = raw.strip()
                if re.match(r"^##\s", t) or re.match(r"^---\s*$", t):
                    break
                if t.startswith("是否需要将此报告下载"):
                    break
                if re.match(r"^#{1,3}\s*选型建议速查", t) or (
                    "选型建议速查" in t and not t.startswith("|")
                ):
                    if t.startswith("#"):
                        lines[i] = re.sub(
                            r"^(#{1,3})\s*选型建议速查",
                            r"\1 选型建议速查",
                            t,
                        )
                    else:
                        before, _, after = raw.partition("选型建议速查")
                        pre = before.rstrip("#").rstrip()
                        if pre.strip():
                            spill_parts.append(pre)
                        lines[i] = "### 选型建议速查" + after
                    break
                if t.startswith("|"):
                    cells = [c.strip() for c in t.strip("|").split("|")]
                    if len(cells) >= 6 or any("选型" in c for c in cells):
                        spill_parts.append(" ".join(c for c in cells if c))
                        i += 1
                        while i < len(lines) and lines[i].strip().startswith("|"):
                            ct = lines[i].strip()
                            if re.match(r"^\|[\s|:\-]+\|$", ct):
                                i += 1
                                continue
                            cc = [c.strip() for c in ct.strip("|").split("|")]
                            spill_parts.append(
                                " ".join(c for c in cc if c and c != "-")
                            )
                            i += 1
                        continue
                    break
                spill_parts.append(raw)
                i += 1
            spill = "\n".join(spill_parts).strip()
            rows = _parse_action_pipe_rows(block)
            incomplete = (
                any(_blankish(r[2]) or _blankish(r[3]) for r in rows) if rows else True
            )
            has_mashed = bool(
                re.search(rf"\d+\.?\s+\S.{{0,40}}\s+{_ACTION_EMOJI}", spill)
                or re.match(rf"^{_ACTION_EMOJI}", spill)
            )
            if rows and (incomplete or len(rows) < 2) and has_mashed:
                merged = _merge_action_row_dicts(
                    rows, _extract_mashed_action_items(spill)
                )
                if len(merged) >= 2:
                    out.append(_emit_action_table(merged).rstrip("\n"))
                    out.append("")
                    continue
            out.extend(block)
            if spill_parts:
                out.append("")
                out.extend(spill_parts)
            continue
        out.append(line)
        i += 1
    return "\n".join(out)


def _scrub_action_priority_cells(text: str) -> str:
    """已生成的行动表：优先级列去掉 emoji/�，只留 紧急/高/中/低。"""
    lines = (text or "").split("\n")
    out: list[str] = []
    in_action = False
    for line in lines:
        t = line.strip()
        if t.startswith("|") and "序号" in t and "事项" in t and "优先级" in t:
            in_action = True
            out.append(line)
            continue
        if in_action:
            if not t.startswith("|"):
                in_action = False
                out.append(line)
                continue
            if re.match(r"^\|[\s|:\-]+\|$", t):
                out.append(line)
                continue
            m = re.match(
                r"^\|\s*(\d+)\s*\|\s*([^|]*)\|\s*([^|]*)\|\s*([^|]*)\|?\s*$",
                t,
            )
            if m:
                n, title, pri, body = (x.strip() for x in m.groups())
                out.append(
                    f"| {n} | {_cell_safe(title)} | {_cell_safe(_normalize_action_priority(pri))} | {_cell_safe(_clean_action_body(body))} |"
                )
                continue
        out.append(line)
    return "\n".join(out)


def _repair_broken_action_and_quickcheck(text: str) -> str:
    s = text or ""
    s = re.sub(r"([^\n#])(#{1,3}\s*选型建议速查)", r"\1\n\n\2", s)
    s = re.sub(r"^(#{1,6})([^\s#\n])", r"\1 \2", s, flags=re.M)
    s = _repair_action_table_spill(s)
    s = _scrub_action_priority_cells(s)
    s = _repair_selection_quickcheck(s)
    return s


def _repair_slash_pseudo_tables(text: str) -> str:
    """把 `/ 信用 / A / B /` 伪表恢复为真表格行；绝不碰已是正规 | 表的行。"""
    out = []
    for line in (text or "").split("\n"):
        t = line.strip()
        # 已是多列表行（≥3 个 |）：只清嵌套假表头，绝不按 / 重切
        pipe_n = t.count("|")
        if t.startswith("|") and pipe_n >= 4:
            if re.search(r"序号\s*/\s*风险说明|/ 序号 /", t):
                continue
            if re.fullmatch(r"\|[\s/]*\|?", t):
                continue
            out.append(line)
            continue
        # 整行用 / 当分隔（无 |）
        if (
            t.startswith("/")
            and t.endswith("/")
            and t.count("/") >= 3
            and "|" not in t
            and not t.startswith("//")
        ):
            cells = [c.strip() for c in t.strip("/").split("/") if c.strip()]
            if len(cells) >= 2:
                out.append("| " + " | ".join(_cell_safe(c) for c in cells) + " |")
                continue
        # 混写且几乎不是表：|/ 优势 / 风险 / 信用 ||
        if (
            "|" in t
            and pipe_n <= 3
            and t.count("/") >= 2
            and re.search(r"/\s*(?:信用|优势|风险|角色|交期|对比)", t)
        ):
            core = t.replace("|", " ").strip()
            cells = [c.strip() for c in core.strip("/").split("/") if c.strip() and c.strip() != "-"]
            if len(cells) >= 2:
                out.append("| " + " | ".join(_cell_safe(c) for c in cells) + " |")
                continue
        if t.startswith("|") and re.fullmatch(r"\|[\s/]*\|?", t):
            continue
        out.append(line)
    return "\n".join(out)


def _repair_nested_risk_tables(text: str) -> str:
    """风险表里出现表头原文 / 行间插入编号时，重建干净风险表。

    注意：单元格内合法加粗（如 **2026-09-03**）不算损坏，绝不能走
    mangled 拼散文路径，否则多行会塌成一行。
    """

    def _fix(m: re.Match[str]) -> str:
        block = m.group(0)
        # 仅当表行之间插入「2. …」散文或「**近效期」续行时才算损坏
        prose_intrusion = bool(
            re.search(r"^\d+[\.、]\s+", block, re.M)
            or re.search(r"^\*\*近效期", block, re.M)
        )
        rows = re.findall(
            r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|?\s*$", block, re.M
        )
        clean = [
            (n, desc.strip())
            for n, desc in rows
            if "序号" not in desc
            and "风险说明" not in desc
            and "/" not in desc[:3]
            and not re.search(r"\*\*[A-Za-z]*\s*$", desc)
            and not _is_fake_risk_desc(desc.strip())
        ]
        if prose_intrusion or len(clean) < 1:
            rebuilt = _risk_items_from_mangled_block(block)
            rebuilt = [d for d in rebuilt if not _is_fake_risk_desc(d)]
            if rebuilt:
                clean = [(str(i), d) for i, d in enumerate(rebuilt, 1)]
            elif len(clean) < 1:
                return block
        if len(clean) < 1:
            return block
        items: list[str] = []
        seen: set[str] = set()
        for _n, desc in clean:
            desc = re.sub(r"\*\*([^*]+)\*\*", r"\1", desc).replace("**", "")
            desc = re.sub(r"\bCCL\s+FR", "CCL-FR", desc)
            for part in _split_mashed_risk_desc(desc):
                if _is_fake_risk_desc(part) or len(part) < 6:
                    continue
                key = re.sub(r"\s+", "", part)[:48]
                if key in seen:
                    continue
                seen.add(key)
                items.append(part)
        if not items:
            return block
        return emit_risk_table(items)

    # 含末行无换行、表间编号插入、以及「**近效期…**」续行
    return re.sub(
        r"\*\*风险要点\*\*\s*\n+(?:\|[^\n]*(?:\n|$)|^\d+[\.、][^\n]*(?:\n|$)|^\*\*近效期[^\n]*(?:\n|$))+",
        _fix,
        text or "",
        flags=re.M,
    )


def _risk_items_from_mangled_block(block: str) -> list[str]:
    """从竖切/插行弄坏的风险块提取条目。"""
    chunks: list[str] = []
    for line in (block or "").split("\n"):
        t = line.strip()
        if not t or t.startswith("**风险要点") or re.match(r"^\|[\s|:\-]+$", t):
            continue
        if t.startswith("|"):
            cells = [c.strip() for c in t.strip("|").split("|")]
            if cells and cells[0] in ("序号",):
                continue
            if len(cells) >= 2 and re.match(r"^\d+$", cells[0]):
                chunks.append(cells[1])
            else:
                chunks.extend(
                    c for c in cells if c and c not in ("风险说明", "序号")
                )
        else:
            chunks.append(re.sub(r"^\*\*|\*\*$", "", t).strip())
    # 粘回被拆开的 CCL|FR4 / CCL FR4
    glued: list[str] = []
    for c in chunks:
        if glued and re.search(r"CCL\s*[|｜]?\s*$", glued[-1]) and re.match(
            r"FR\d", c
        ):
            glued[-1] = re.sub(r"\s*[|｜]?\s*$", "", glued[-1]) + "-" + c
        elif glued and glued[-1].rstrip("|｜ ").endswith("CCL") and c.startswith(
            "FR"
        ):
            glued[-1] = glued[-1].rstrip("|｜ ") + "-" + c
        else:
            glued.append(c)
    prose = " ".join(glued)
    prose = re.sub(r"\bCCL\s*[|｜]\s*FR", "CCL-FR", prose)
    prose = re.sub(r"\bCCL\s+FR", "CCL-FR", prose)
    prose = re.sub(r"\s+", " ", prose).strip()
    if not prose or len(prose) < 8:
        return []
    parts = re.split(
        r"(?:(?<=\S)\s+)(?=\d+[\.、]\s*\*?\*?|\d+\s+\*\*)", prose
    )
    parts = [p.strip() for p in parts if p.strip()]
    if len(parts) < 2:
        parts = re.split(r"(?:\s+|\n)+(?=\d+(?:[\.、]\s*|\s+)\*\*)", prose)
        parts = [p.strip() for p in parts if p.strip()]
    clean: list[str] = []
    for p in parts:
        p = re.sub(r"^\d+\s+", "", p)
        p = re.sub(r"^\d+[\.、]\s*", "", p)
        p = re.sub(r"\*\*([^*]+)\*\*", r"\1", p).replace("**", "").strip()
        p = re.sub(r"^\d+\s*$", "", p).strip()
        p = re.sub(r"^[|｜]\s*", "", p)
        p = re.sub(r"[|｜]\s*$", "", p).strip()
        p = re.sub(r"\s*---\s*$", "", p).strip()
        if p in ("序号", "风险说明"):
            continue
        if len(p) >= 6:
            clean.append(p)
    return clean


def _repair_broken_profile_tables(text: str) -> str:
    """画像表被拆烂时：若同节仍能找到两家供应商关键字段，保留现状；
    斜杠伪表已在上一函数处理。此处去掉明显坏掉的重复表头行。"""
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        # 丢掉 `|对比项||对比项||` 这类重复表头
        if re.search(r"\|?\s*对比项\s*\|+\s*对比项", line):
            i += 1
            # 跳过紧随的坏分隔行
            if i < len(lines) and re.match(r"^[\s|:\-/]+$", lines[i].strip()):
                i += 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out)
