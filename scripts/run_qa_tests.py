#!/usr/bin/env python3
"""
问答式功能验收：向 Agent 发送固定问题集，收集回复，输出 Q&A 报告。

用法:
  python3 scripts/run_qa_tests.py
  python3 scripts/run_qa_tests.py --limit 5
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
API_BASE = os.getenv("API_BASE_URL", "http://127.0.0.1:8091")
AUTH_USER = os.getenv("TEST_USERNAME", "Louis")
AUTH_PASS = os.getenv("TEST_PASSWORD", "Louis123")
REPORT_JSON = ROOT / "logs" / "qa_test_report.json"
REPORT_MD = ROOT / "logs" / "qa_test_report.md"

# 32 个覆盖各功能的验收问题
QA_CASES: list[dict[str, str]] = [
    {"id": "Q01", "feature": "能力说明", "question": "你是什么助手？能帮我做什么？请用三句话说明。"},
    {"id": "Q02", "feature": "供应商查询", "question": "查一下立创相关供应商，列出名称和关键信息。"},
    {"id": "Q03", "feature": "供应商查询", "question": "搜索 Digi-Key 或得捷相关供应商。"},
    {"id": "Q04", "feature": "物料搜索", "question": "搜索名称含「电阻」的物料，给出前几条的 MPN/封装/MSL（如有）。"},
    {"id": "Q05", "feature": "物料搜索", "question": "搜索「半固化片」相关物料。"},
    {"id": "Q06", "feature": "物料分页", "question": "用物料分页查询看一下系统里有哪些分类或物料示例。"},
    {"id": "Q07", "feature": "按供应商查物料", "question": "查供应商 ID 为 1 的物料列表。"},
    {"id": "Q08", "feature": "替代料", "question": "物料 ID 为 1 的有没有替代料？"},
    {"id": "Q09", "feature": "安全库存", "question": "当前有哪些安全库存预警？"},
    {"id": "Q10", "feature": "MSL预警", "question": "有没有 MSL 开封超时预警？"},
    {"id": "Q11", "feature": "近效期", "question": "近 30 天内有哪些近效期批次预警？"},
    {"id": "Q12", "feature": "库存批次", "question": "查一下物料 ID 1 的库存批次明细。"},
    {"id": "Q13", "feature": "采购仪表盘", "question": "给我看一下本月采购仪表盘总览。"},
    {"id": "Q14", "feature": "采购分析", "question": "输出一份采购分析报表要点。"},
    {"id": "Q15", "feature": "月度趋势", "question": "月度采购趋势怎么样？"},
    {"id": "Q16", "feature": "供应商统计", "question": "按供应商维度的统计数据有哪些？"},
    {"id": "Q17", "feature": "分类统计", "question": "物料/产品分类统计结果是什么？"},
    {"id": "Q18", "feature": "库存统计", "question": "库存预警相关的统计汇总。"},
    {"id": "Q19", "feature": "订单明细", "question": "搜索订单明细里和「电阻」相关的记录。"},
    {"id": "Q20", "feature": "物流查询", "question": "查订单 ID 为 1 的物流信息。"},
    {"id": "Q21", "feature": "贸泽供应商", "question": "查一下贸泽相关供应商。"},
    {"id": "Q22", "feature": "连接器物料", "question": "搜索「连接器」相关物料。"},
    {"id": "Q23", "feature": "覆铜板", "question": "搜索「覆铜板」或 FR4 相关物料。"},
    {"id": "Q24", "feature": "锡膏助焊", "question": "搜索「锡膏」相关物料。"},
    {"id": "Q25", "feature": "库存风险综合", "question": "综合说明当前库存、MSL、近效期三类风险，各给一句结论。"},
    {"id": "Q26", "feature": "仪表盘解读", "question": "根据采购仪表盘，用三句话告诉我现在该关注什么。"},
    {"id": "Q27", "feature": "供应商对比提示", "question": "如果要比价立创和 Digi-Key 的同类料，你建议先查哪些 ERP 数据？不要做外网抓取，只给步骤。"},
    {"id": "Q28", "feature": "下单流程说明", "question": "我想下一单采购，需要准备哪些信息？说明审批流程，先不要真正下单。"},
    {"id": "Q29", "feature": "华强供应商", "question": "查一下华强相关供应商。"},
    {"id": "Q30", "feature": "电容物料", "question": "搜索「电容」相关物料，简要列出。"},
    {"id": "Q31", "feature": "交期关注", "question": "从现有物料数据里，哪些字段能反映交期或 MOQ？举例说明。"},
    {"id": "Q32", "feature": "总结", "question": "用五条 bullet 总结你刚才能帮我完成的 PCB 采购能力。"},
]


def login() -> str:
    body = json.dumps({"username": AUTH_USER, "password": AUTH_PASS}).encode()
    req = urllib.request.Request(
        f"{API_BASE}/api/auth/login",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode())
    token = data.get("access_token")
    if not token:
        raise RuntimeError(f"login failed: {data}")
    return token


def ask(token: str, question: str, *, timeout: float = 180) -> dict[str, Any]:
    """POST /api/chat/stream，聚合 token / tool / interrupt / error。"""
    payload = json.dumps({"message": question}).encode()
    req = urllib.request.Request(
        f"{API_BASE}/api/chat/stream",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        },
        method="POST",
    )
    tokens: list[str] = []
    tools: list[str] = []
    events: list[str] = []
    interrupt: Any = None
    error: str | None = None
    thread_id: str | None = None
    t0 = time.perf_counter()

    with urllib.request.urlopen(req, timeout=timeout) as resp:
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline:
            chunk = resp.read(2048)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode("utf-8", errors="replace").strip()
                if not text.startswith("data:"):
                    continue
                raw = text[5:].strip()
                if not raw or raw == "[DONE]":
                    continue
                try:
                    evt = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                et = evt.get("type") or evt.get("event") or ""
                events.append(et)
                thread_id = evt.get("thread_id") or thread_id
                if et == "token":
                    tokens.append(str(evt.get("content") or evt.get("delta") or ""))
                elif et == "tool_start":
                    tools.append(str(evt.get("tool_name") or evt.get("name") or evt.get("tool") or "tool"))
                elif et == "interrupt":
                    interrupt = evt
                elif et == "error":
                    error = str(evt.get("content") or evt.get("message") or evt)
                elif et == "done":
                    if evt.get("content") and not tokens:
                        tokens.append(str(evt.get("content")))
                    deadline = 0
                    break

    answer = "".join(tokens).strip()
    if not answer and interrupt:
        answer = f"[HITL中断] {json.dumps(interrupt, ensure_ascii=False)[:500]}"
    if not answer and error:
        answer = f"[错误] {error}"
    if not answer:
        answer = f"[无文本回复] events={events[:20]}"

    status = "fail" if error else "pass"
    if interrupt and not error:
        status = "interrupt"

    return {
        "answer": answer,
        "status": status,
        "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        "tools": tools,
        "events": events,
        "thread_id": thread_id,
        "error": error,
        "interrupt": bool(interrupt),
    }


def write_markdown(rows: list[dict]) -> None:
    lines = [
        "# PCB 采购智能助手 · 问答验收报告",
        "",
        f"- 生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- 问题数：{len(rows)}",
        f"- 通过：{sum(1 for r in rows if r['status']=='pass')}",
        f"- 中断：{sum(1 for r in rows if r['status']=='interrupt')}",
        f"- 失败：{sum(1 for r in rows if r['status']=='fail')}",
        "",
        "---",
        "",
    ]
    for r in rows:
        lines.append(f"## {r['id']} · {r['feature']}")
        lines.append("")
        lines.append(f"**问：** {r['question']}")
        lines.append("")
        lines.append(f"**答：** {r['answer']}")
        lines.append("")
        meta = f"状态={r['status']} · 耗时={r['duration_ms']}ms"
        if r.get("tools"):
            meta += f" · 工具={','.join(r['tools'])}"
        lines.append(f"*{meta}*")
        lines.append("")
        lines.append("---")
        lines.append("")
    REPORT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题（调试）")
    parser.add_argument("--timeout", type=float, default=180, help="单题超时秒")
    args = parser.parse_args()

    cases = QA_CASES[: args.limit] if args.limit > 0 else QA_CASES
    print("=" * 64)
    print(f"  问答验收 · 共 {len(cases)} 题")
    print("=" * 64)

    token = login()
    rows: list[dict] = []
    t0 = time.perf_counter()

    for i, case in enumerate(cases, 1):
        print(f"\n[{i}/{len(cases)}] {case['id']} {case['feature']}")
        print(f"  Q: {case['question'][:60]}…")
        try:
            result = ask(token, case["question"], timeout=args.timeout)
            row = {**case, **result}
            preview = result["answer"].replace("\n", " ")[:80]
            print(f"  [{result['status']}] {result['duration_ms']:.0f}ms  A: {preview}…")
        except Exception as e:
            row = {
                **case,
                "answer": f"[异常] {type(e).__name__}: {e}",
                "status": "fail",
                "duration_ms": 0,
                "tools": [],
                "events": [],
                "thread_id": None,
                "error": str(e),
                "interrupt": False,
            }
            print(f"  [fail] {e}")
        rows.append(row)
        # 轻微间隔，减轻 LLM/ERP 压力
        time.sleep(0.4)

    duration_ms = round((time.perf_counter() - t0) * 1000, 1)
    report = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "duration_ms": duration_ms,
        "summary": {
            "total": len(rows),
            "pass": sum(1 for r in rows if r["status"] == "pass"),
            "interrupt": sum(1 for r in rows if r["status"] == "interrupt"),
            "fail": sum(1 for r in rows if r["status"] == "fail"),
        },
        "qa": [
            {
                "id": r["id"],
                "feature": r["feature"],
                "question": r["question"],
                "answer": r["answer"],
                "status": r["status"],
                "duration_ms": r["duration_ms"],
                "tools": r.get("tools") or [],
                "error": r.get("error"),
            }
            for r in rows
        ],
    }

    REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(rows)

    s = report["summary"]
    print("\n" + "=" * 64)
    print(
        f"  汇总: {s['total']} 问 · pass={s['pass']} interrupt={s['interrupt']} "
        f"fail={s['fail']} · {duration_ms:.0f}ms"
    )
    print(f"  JSON: {REPORT_JSON}")
    print(f"  MD:   {REPORT_MD}")
    print("=" * 64)
    return 1 if s["fail"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
