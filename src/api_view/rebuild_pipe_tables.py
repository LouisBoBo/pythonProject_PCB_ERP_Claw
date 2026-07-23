"""报告表格整段重建（与 frontend rebuildPipeTables.js 对齐）。"""

from __future__ import annotations

import re
from collections import Counter

_TITLE_CELL = re.compile(
    r"^(?:板)?(?:单价走势|供应商对比|双渠道比价|渠道对比|比价|走势|方案|清单|概览)$"
)
_SECTION_LABELS = [
    "MSL预警",
    "供应结构",
    "关键风险",
    "渠道分析",
    "供应商集中度风险",
    "关键发现",
    "行动建议",
]


def fix_dense_report_prose(text: str) -> str:
    s = text or ""
    for lab in _SECTION_LABELS:
        s = re.sub(
            rf"(?<![\u4e00-\u9fff*#])({re.escape(lab)})(?![\u4e00-\u9fff])",
            r"\n\n**\1**\n",
            s,
        )
    s = re.sub(
        r"(^|\n)[ \t]*-[ \t]*(?=板多多|1688|覆铜板|半固化|阿里巴巴)",
        r"\1- ",
        s,
        flags=re.M,
    )
    s = re.sub(
        r"([^\n|\-A-Za-z0-9])[ \t]+-[ \t]*(?=板多多|1688|覆铜板|半固化|阿里巴巴)",
        r"\1\n- ",
        s,
    )
    s = re.sub(r"([：:])\s*-\s*(?=\*\*)", r"\1\n- ", s)
    s = re.sub(r"([\u4e00-\u9fff])\s*-\s*(?=\*\*)", r"\1\n- ", s)
    # 月度采购密文：…规律：-最高月：…-最低月：…-近期…
    s = re.sub(
        r"(?<!\n)-\s*(?=最高月|最低月|近期[（(])",
        r"\n- ",
        s,
    )
    s = re.sub(r"([^\n!\]])\s*(!\[[^\]]*\]\([^)]+\))", r"\1\n\n\2", s)
    s = re.sub(r"(\)\s*)---(?=\s*(?:\n|#|是否))", r"\1\n\n---", s)
    s = re.sub(r"([。！？])---(?=\s*(?:\n|#|是否))", r"\1\n\n---", s)
    s = re.sub(r"---(?=#{1,3})", "---\n\n", s)
    s = re.sub(
        r"\*\*(供应结构|关键风险|渠道分析|MSL预警|供应商画像)\*\*[ \t]*[：:]?\s*",
        r"**\1**\n\n",
        s,
    )
    return s


def split_heading_tables(text: str) -> str:
    out = []
    for line in (text or "").split("\n"):
        m = re.match(
            r"^(#{1,6}\s+)([^|#\n][^|\n]*?)(\|[^|\n]+(?:\|[^|\n]*)+\|?\s*)$",
            line,
        )
        if not m:
            out.append(line)
            continue
        hashes, title, table_part = m.group(1), m.group(2), m.group(3).strip()
        if not table_part.startswith("|"):
            table_part = "|" + table_part
        if not table_part.endswith("|"):
            table_part += "|"
        out.append(f"{hashes}{title.strip()}\n\n{table_part}")
    return "\n".join(out)


def rebuild_pipe_tables(text: str) -> str:
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        block = _find_table_block(lines, i)
        if not block:
            out.append(lines[i])
            i += 1
            continue
        start, end = block["start"], block["end"]
        slice_ = lines[start:end]
        if not _block_needs_rebuild(slice_):
            out.extend(slice_)
            i = end
            continue
        title, header, rows, trailing = _normalize_table_block(slice_)
        if title:
            out.extend([title, ""])
        if header and rows:
            col = len(header)
            out.append("|" + "|".join(_clean(c) for c in header) + "|")
            out.append("|" + "|".join(["---"] * col) + "|")
            for row in rows:
                cells = [_clean(c) for c in row[:col]]
                while len(cells) < col:
                    cells.append("")
                out.append("|" + "|".join(cells) + "|")
            out.append("")
        else:
            out.extend(slice_)
        out.extend(t for t in trailing if t)
        i = end
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


def _clean(c: str) -> str:
    return re.sub(r"\s+", " ", str(c or "")).strip()


def _is_sep_line(line: str) -> bool:
    s = (line or "").strip()
    return bool(s) and bool(re.fullmatch(r"[\s|:\-]+", s)) and "--" in s and "|" in s


def _count_sep_cols(line: str) -> int:
    s = (line or "").strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    parts = s.split("|")
    dashed = [p for p in parts if re.search(r"-{2,}", p)]
    return len(dashed) or len(parts)


def _most_common(arr: list[int]) -> int:
    if not arr:
        return 0
    return Counter(arr).most_common(1)[0][0]


def _default_headers(n: int) -> list[str]:
    if n == 2:
        return ["项目", "内容"]
    if n == 3:
        return ["项目", "数值", "备注"]
    if n == 4:
        return ["对比维度", "主供", "备选", "差异"]
    if n == 5:
        return ["供应商", "角色", "金额", "占比", "状态"]
    if n == 6:
        return ["物料", "最低价", "最高价", "均价", "基准价", "偏离"]
    if n == 7:
        return ["供应商", "角色", "评级", "金额", "占比", "交期", "状态"]
    return [f"字段{i+1}" for i in range(n)]


def _infer_pair_headers(cells: list[str]) -> list[str] | None:
    """残缺两列表头：|数值|| / |数量|| → 正规 KPI/预警表头。"""
    if len(cells) != 2:
        return None
    a, b = (cells[0] or "").strip(), (cells[1] or "").strip()
    if re.fullmatch(r"列\s*\d+|字段\s*\d+", a):
        a = ""
    if re.fullmatch(r"列\s*\d+|字段\s*\d+", b):
        b = ""
    known = {a, b} - {""}
    if "数值" in known or "指标" in known:
        return ["指标", "数值"]
    if "数量" in known or "类型" in known:
        return ["类型", "数量"]
    if a and not b:
        return None
    if b and not a:
        return None
    return None

def _is_narrative(c: str) -> bool:
    t = c or ""
    if len(t) < 36:
        return False
    if re.search(r"渠道分析|集中度风险|供应核心|独家供应|板多多供应", t):
        return True
    return len(re.findall(r"[。；]", t)) >= 2


def _split_trailing_prose(cell: str) -> tuple[str, str]:
    t = cell or ""
    m = re.match(r"^(.*?)((?:板多多供应|渠道分析|供应商集中度|阿里巴巴1688).+)$", t)
    if m and len(m.group(2)) > 15:
        return m.group(1).strip(), m.group(2).strip()
    if _is_narrative(t):
        return "", t
    return t, ""


_LABEL_ROW = re.compile(
    r"^(对比项|角色|金额占比|覆盖物料|交期|信用|优势与风险|优势\s*/\s*风险|供应商|物料|序号|事项|优先级|建议)$"
)


def _parse_row(line: str, is_header: bool) -> tuple[str, list[str], str]:
    s = (line or "").strip()
    prefix, prose = "", ""
    if "|" not in s:
        return "", [], s
    if not s.startswith("|"):
        idx = s.find("|")
        prefix, s = s[:idx].strip(), s[idx:]
    if not s.endswith("|"):
        s += "|"
    # 只剥首尾各一个 |，保留空单元格（|数值|| → ['数值', '']）
    # 禁止用 strip('|')，否则会把尾部空列吃掉并诱发「列2」假表头
    body = s[1:-1] if s.startswith("|") and s.endswith("|") else s.strip("|")
    cells = [c.strip() for c in body.split("|")]
    if prefix and (
        _TITLE_CELL.match(re.sub(r"\s", "", prefix))
        or re.search(r"(?:对比|比价|走势|方案)$", prefix)
    ):
        pass
    elif prefix:
        cells = [prefix, *cells]
        prefix = ""
    # 对比表的「覆盖物料」等行：禁止把长单元格当正文剥掉
    if not is_header and cells and _LABEL_ROW.match(cells[0]):
        return prefix, cells, ""
    if not is_header:
        for i, c in enumerate(cells):
            if _is_narrative(c):
                prose = " ".join(cells[i:]).strip()
                cells = cells[:i]
                break
    return prefix, cells, prose


def _block_needs_rebuild(block: list[str]) -> bool:
    sep_idx = next((i for i, l in enumerate(block) if _is_sep_line(l)), -1)
    if sep_idx < 0:
        return len(block) >= 2
    if sep_idx >= 2:
        return True
    head = block[sep_idx - 1] if sep_idx > 0 else ""
    if "|" in head and not head.strip().startswith("|"):
        return True
    _, header, _ = _parse_row(head, True) if head else ("", [], "")
    if header and _TITLE_CELL.match(re.sub(r"\s", "", header[0])):
        return True
    sep_cols = _count_sep_cols(block[sep_idx])
    data_lines = [
        l
        for l in block[sep_idx + 1 :]
        if (l or "").strip().startswith("|") and not _is_sep_line(l)
    ]
    data_col_counts = [_count_pipe_cols(l) for l in data_lines if _count_pipe_cols(l) >= 2]
    if not data_col_counts:
        return False
    data_cols = _most_common(data_col_counts)
    if data_cols and sep_cols and data_cols != sep_cols:
        return True
    if data_cols and header and len(header) != data_cols:
        return True
    head = block[sep_idx - 1] if sep_idx > 0 else ""
    if (
        data_cols >= 2
        and sep_cols == data_cols
        and (not header or len(header) == data_cols)
        and head.strip().startswith("|")
    ):
        return False
    data = []
    for l in data_lines:
        _, cells, _ = _parse_row(l, False)
        if len(cells) >= 2:
            data.append(cells)
    if any(_is_narrative(c) for r in data for c in r):
        return True
    return False


def _count_pipe_cols(line: str) -> int:
    s = (line or "").strip()
    if "|" not in s:
        return 0
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return len(s.split("|"))


def _find_table_block(lines: list[str], frm: int):
    if frm >= len(lines) or not (lines[frm] or "").strip():
        return None
    sep_at = -1
    for j in range(frm, min(len(lines), frm + 10)):
        if not _is_sep_line(lines[j]):
            continue
        prev = lines[j - 1] if j > 0 else ""
        nxt = lines[j + 1] if j + 1 < len(lines) else ""
        if ("|" in prev and not _is_sep_line(prev)) or "|" in nxt:
            sep_at = j
            break
    if sep_at >= 0:
        start = sep_at
        while (
            start > frm
            and (lines[start - 1] or "").strip()
            and "|" in lines[start - 1]
            and not _is_sep_line(lines[start - 1])
        ):
            start -= 1
        if start != frm:
            return None
        end = sep_at + 1
        while end < len(lines):
            L = lines[end] or ""
            if not L.strip() or _is_sep_line(L) or "|" not in L:
                break
            end += 1
        if end - start < 2:
            return None
        if end == sep_at + 1 and start == sep_at:
            return None
        return {"start": start, "end": end}
    if "|" not in lines[frm] or _is_sep_line(lines[frm]):
        return None
    end = frm
    cols: list[int] = []
    while end < len(lines):
        L = lines[end] or ""
        if not L.strip() or "|" not in L or _is_sep_line(L):
            break
        _, cells, _ = _parse_row(L, end == frm)
        if len(cells) < 2:
            break
        cols.append(len(cells))
        end += 1
        if end - frm >= 15:
            break
    if end - frm < 2:
        return None
    if _most_common(cols) < 2:
        return None
    return {"start": frm, "end": end}


def _normalize_table_block(block: list[str]):
    sep_idx = next((i for i, l in enumerate(block) if _is_sep_line(l)), -1)
    trailing: list[str] = []
    title = ""
    header: list[str] = []

    if sep_idx < 0:
        parsed_all = [_parse_row(l, i == 0) for i, l in enumerate(block)]
        for p, c, pr in parsed_all:
            if p:
                title = title or p
            if pr:
                trailing.append(pr)
        rows = [c for _, c, _ in parsed_all if len(c) >= 2]
        col = _most_common([len(r) for r in rows]) or len(rows[0])
        first = rows[0]
        first_is_header = len(first) == col and all(
            not re.match(r"^[\d¥~.+\-]+%?$", c) and not re.match(r"^(?:CCL-|PCB-)", c, re.I)
            for c in first
        )
        if first_is_header:
            header = list(first)
            while header and _TITLE_CELL.match(re.sub(r"\s", "", header[0])):
                title = title or header.pop(0)
            rows = rows[1:]
        else:
            header = _default_headers(col)
        return _finish(header, rows, col, title, trailing)

    for h in range(sep_idx):
        p, cells, _ = _parse_row(block[h], True)
        if p:
            title = title or p
        header.extend(cells)

    rows = []
    for r in range(sep_idx + 1, len(block)):
        _, cells, prose = _parse_row(block[r], False)
        if prose:
            trailing.append(prose)
        if len(cells) >= 2:
            rows.append(cells)
        elif len(cells) == 1 and len(cells[0]) > 20:
            trailing.append(cells[0])

    data_cols = _most_common([len(r) for r in rows if len(r) >= 2]) or max(
        [len(r) for r in rows] + [0]
    )
    col = data_cols or len(header) or _count_sep_cols(block[sep_idx])
    while header and _TITLE_CELL.match(re.sub(r"\s", "", header[0])):
        title = title or header[0]
        header = header[1:]
    return _finish(header, rows, col, title, trailing)


def _finish(header, rows, col, title, trailing):
    h = list(header or [])
    if len(h) > col:
        h = h[:col]
    while len(h) < col:
        defs = _default_headers(col)
        h.append(defs[len(h)] if len(h) < len(defs) else "")
    if not any(str(c).strip() for c in h):
        h = _default_headers(col)
    if col == 2:
        inferred = _infer_pair_headers(h[:2])
        if inferred:
            h = inferred
    # 清掉残留假表头名
    h = [
        "" if re.fullmatch(r"列\s*\d+", (c or "").strip()) else c
        for c in h
    ]
    if col == 2 and (not (h[0] or "").strip() or not (h[1] or "").strip()):
        inferred = _infer_pair_headers(
            [(h[0] if len(h) > 0 else ""), (h[1] if len(h) > 1 else "")]
        )
        if inferred:
            h = inferred
        elif not any(str(c).strip() for c in h):
            h = _default_headers(2)
        else:
            defs = _default_headers(col)
            h = [(c or "").strip() or defs[i] for i, c in enumerate(h[:col])]

    clean_rows = []
    more = list(trailing)
    for r in rows:
        cells = list(r)
        if cells:
            cell, prose = _split_trailing_prose(cells[-1])
            if prose:
                cells[-1] = cell
                more.append(prose)
        if len(cells) > col:
            head, rest = cells[: col - 1], " ".join(cells[col - 1 :])
            cell, prose = _split_trailing_prose(rest)
            cells = head + [cell or rest]
            if prose:
                more.append(prose)
        while len(cells) < col:
            cells.append("")
        clean_rows.append(cells[:col])

    uniq = list(dict.fromkeys(t.strip() for t in more if t and t.strip()))
    return title, h, clean_rows, uniq
