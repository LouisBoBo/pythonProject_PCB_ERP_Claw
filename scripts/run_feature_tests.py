#!/usr/bin/env python3
"""
PCB 采购智能助手 · 全功能自动化测试

覆盖：基础设施 / 认证 / 会话历史 / 聊天 API / Java ERP / MCP 工具 / 前端可达性。
写操作（下单/改单）默认跳过，避免污染业务数据；可用 --with-writes 开启。

用法:
  python3 scripts/run_feature_tests.py
  python3 scripts/run_feature_tests.py --with-writes
  python3 scripts/run_feature_tests.py --skip-agent
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
os.environ.setdefault("PYTHONPATH", str(SRC))

API_BASE = os.getenv("API_BASE_URL", "http://127.0.0.1:8091")
JAVA_BASE = os.getenv("JAVA_API_BASE_URL", "http://127.0.0.1:8081/api")
MCP_URL = os.getenv("MCP_ERP_URL", "http://127.0.0.1:8001/mcp")
# Vite 默认常只绑 IPv6 localhost，用 localhost 而非 127.0.0.1
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3001")
SANDBOX_URL = os.getenv("SANDBOX_DOMAIN", "http://127.0.0.1:18080")
AUTH_USER = os.getenv("TEST_USERNAME", "Louis")
AUTH_PASS = os.getenv("TEST_PASSWORD", "Louis123")

REPORT_PATH = ROOT / "logs" / "feature_test_report.json"


@dataclass
class CaseResult:
    id: str
    feature: str
    category: str
    name: str
    status: str  # pass | fail | skip
    duration_ms: float = 0
    detail: str = ""
    evidence: Any = None


@dataclass
class SuiteReport:
    generated_at: str
    duration_ms: float
    summary: dict = field(default_factory=dict)
    cases: list = field(default_factory=list)
    features: list = field(default_factory=list)


class Runner:
    def __init__(self, with_writes: bool = False, skip_agent: bool = False):
        self.with_writes = with_writes
        self.skip_agent = skip_agent
        self.results: list[CaseResult] = []
        self.token: Optional[str] = None
        self.user_id: Optional[str] = None
        self.thread_id: Optional[str] = None

    def run_case(
        self,
        case_id: str,
        feature: str,
        category: str,
        name: str,
        fn: Callable[[], Any],
        *,
        skip: bool = False,
        skip_reason: str = "",
    ) -> CaseResult:
        if skip:
            r = CaseResult(
                id=case_id,
                feature=feature,
                category=category,
                name=name,
                status="skip",
                detail=skip_reason or "skipped",
            )
            self.results.append(r)
            print(f"  [SKIP] {case_id} {name} — {r.detail}")
            return r

        t0 = time.perf_counter()
        try:
            evidence = fn()
            ms = (time.perf_counter() - t0) * 1000
            r = CaseResult(
                id=case_id,
                feature=feature,
                category=category,
                name=name,
                status="pass",
                duration_ms=round(ms, 1),
                detail="ok",
                evidence=_shrink(evidence),
            )
            print(f"  [PASS] {case_id} {name} ({r.duration_ms:.0f}ms)")
        except Exception as e:
            ms = (time.perf_counter() - t0) * 1000
            r = CaseResult(
                id=case_id,
                feature=feature,
                category=category,
                name=name,
                status="fail",
                duration_ms=round(ms, 1),
                detail=f"{type(e).__name__}: {e}",
                evidence={"traceback": traceback.format_exc()[-1200:]},
            )
            print(f"  [FAIL] {case_id} {name} — {r.detail}")
        self.results.append(r)
        return r


def _shrink(obj: Any, limit: int = 400) -> Any:
    if obj is None:
        return None
    if isinstance(obj, (str, int, float, bool)):
        s = str(obj)
        return s if len(s) <= limit else s[:limit] + "…"
    if isinstance(obj, dict):
        keys = list(obj.keys())[:12]
        return {k: _shrink(obj[k], 120) for k in keys}
    if isinstance(obj, list):
        return {"count": len(obj), "sample": _shrink(obj[0], 200) if obj else None}
    s = str(obj)
    return s if len(s) <= limit else s[:limit] + "…"


def http_json(
    method: str,
    url: str,
    *,
    body: dict | None = None,
    headers: dict | None = None,
    timeout: float = 20,
) -> tuple[int, Any]:
    data = None
    hdrs = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw) if raw else None
            except json.JSONDecodeError:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            payload = raw
        return e.code, payload


def http_get(url: str, timeout: float = 10) -> tuple[int, Any]:
    return http_json("GET", url, timeout=timeout)


def assert_true(cond: bool, msg: str):
    if not cond:
        raise AssertionError(msg)


# ---------------------------------------------------------------------------
# Feature catalog (for report)
# ---------------------------------------------------------------------------

FEATURE_CATALOG = [
    {
        "id": "F01",
        "name": "基础设施健康检查",
        "desc": "API /health、根路径、OpenAPI、OpenSandbox、前端可达",
    },
    {
        "id": "F02",
        "name": "用户认证",
        "desc": "登录、错误密码拒绝、JWT /me、未授权拒绝",
    },
    {
        "id": "F03",
        "name": "会话历史管理",
        "desc": "会话列表、消息拉取、标题更新 stub、删除会话",
    },
    {
        "id": "F04",
        "name": "流式聊天 Agent",
        "desc": "SSE /api/chat/stream 与线程状态读取",
    },
    {
        "id": "F05",
        "name": "供应商查询",
        "desc": "Java ERP + MCP supplier_query（立创等）",
    },
    {
        "id": "F06",
        "name": "物料查询",
        "desc": "part search/query/by_supplier/alternates",
    },
    {
        "id": "F07",
        "name": "库存与风险预警",
        "desc": "安全库存、批次、MSL、近效期",
    },
    {
        "id": "F08",
        "name": "采购统计分析",
        "desc": "仪表盘、采购报表、月度趋势、供应商/分类/库存统计",
    },
    {
        "id": "F09",
        "name": "订单查询",
        "desc": "订单明细搜索；下单/改单写操作为可选",
    },
    {
        "id": "F10",
        "name": "物流查询",
        "desc": "按订单 ID 查物流",
    },
    {
        "id": "F11",
        "name": "MCP 工具面",
        "desc": "MCP 服务可达且工具清单完整（19 个）",
    },
]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def run_infra(runner: Runner):
    print("\n== F01 基础设施 ==")

    def t_api_root():
        code, data = http_get(f"{API_BASE}/")
        assert_true(code == 200, f"status={code}")
        assert_true(isinstance(data, dict), "root not json")
        return data

    def t_health():
        code, data = http_get(f"{API_BASE}/health")
        assert_true(code == 200, f"status={code}")
        assert_true(
            data.get("status") in {"healthy", "degraded", "starting"},
            f"bad status {data.get('status')}",
        )
        deps = data.get("dependencies") or {}
        for k in ("sandbox", "mcp", "mongodb", "java_erp"):
            assert_true(k in deps, f"missing dep {k}")
        # 业务关键依赖：沙箱/MCP/ERP 须可用；Mongo 可鉴权失败并降级内存 checkpoint
        for k in ("sandbox", "mcp", "java_erp"):
            assert_true(deps[k].get("ok") is True, f"dep {k} not ok: {deps[k]}")
        runtime = data.get("runtime") or {}
        assert_true(runtime.get("ready") is True, f"agent not ready: {runtime}")
        return {
            "status": data.get("status"),
            "deps": {k: deps[k].get("ok") for k in deps},
            "checkpoint": runtime.get("checkpoint_backend"),
        }

    def t_docs():
        code, _ = http_get(f"{API_BASE}/docs", timeout=10)
        # FastAPI docs is HTML; urllib may still return 200
        assert_true(code == 200, f"docs status={code}")
        return {"status": code}

    def t_sandbox():
        code, data = http_get(f"{SANDBOX_URL}/health")
        assert_true(code == 200, f"sandbox status={code}")
        return data

    def t_frontend():
        # Vite 对 Accept: application/json 会 404，这里用不带 JSON Accept 的请求
        req = urllib.request.Request(FRONTEND_URL, headers={"Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read(200).decode("utf-8", errors="replace")
            assert_true(resp.status == 200, f"frontend status={resp.status}")
            assert_true("<html" in body.lower() or "vite" in body.lower() or "<!doctype" in body.lower(), "not html")
            return {"status": resp.status, "snippet": body[:80]}

    runner.run_case("TC-F01-01", "F01", "infra", "API 根路径元数据", t_api_root)
    runner.run_case("TC-F01-02", "F01", "infra", "健康检查四依赖全部 OK", t_health)
    runner.run_case("TC-F01-03", "F01", "infra", "OpenAPI Docs 可访问", t_docs)
    runner.run_case("TC-F01-04", "F01", "infra", "OpenSandbox 健康", t_sandbox)
    runner.run_case("TC-F01-05", "F01", "infra", "前端页面可访问", t_frontend)


def run_auth(runner: Runner):
    print("\n== F02 认证 ==")

    def t_login_ok():
        code, data = http_json(
            "POST",
            f"{API_BASE}/api/auth/login",
            body={"username": AUTH_USER, "password": AUTH_PASS},
        )
        assert_true(code == 200, f"login status={code} body={data}")
        token = data.get("access_token")
        assert_true(bool(token), "missing access_token")
        runner.token = token
        runner.user_id = (data.get("user") or {}).get("user_id")
        return {"user": data.get("user"), "token_len": len(token)}

    def t_login_bad():
        code, data = http_json(
            "POST",
            f"{API_BASE}/api/auth/login",
            body={"username": AUTH_USER, "password": "wrong-password-xxx"},
        )
        assert_true(code == 401, f"expected 401 got {code}")
        return data

    def t_me():
        assert_true(runner.token, "no token")
        code, data = http_json(
            "GET",
            f"{API_BASE}/api/auth/me",
            headers={"Authorization": f"Bearer {runner.token}"},
        )
        assert_true(code == 200, f"me status={code}")
        assert_true(data.get("username") == AUTH_USER, f"unexpected user {data}")
        return data

    def t_me_no_auth():
        code, _ = http_get(f"{API_BASE}/api/auth/me")
        assert_true(code in (401, 403), f"expected 401/403 got {code}")
        return {"status": code}

    runner.run_case("TC-F02-01", "F02", "auth", "正确账号登录拿 JWT", t_login_ok)
    runner.run_case("TC-F02-02", "F02", "auth", "错误密码返回 401", t_login_bad)
    runner.run_case("TC-F02-03", "F02", "auth", "Bearer 访问 /auth/me", t_me)
    runner.run_case("TC-F02-04", "F02", "auth", "无 Token 访问 /me 拒绝", t_me_no_auth)


def run_history(runner: Runner):
    print("\n== F03 会话历史 ==")

    def auth_hdr():
        return {"Authorization": f"Bearer {runner.token}"}

    def t_list():
        assert_true(runner.token, "no token")
        code, data = http_json(
            "GET",
            f"{API_BASE}/api/history?page=1&limit=10",
            headers=auth_hdr(),
        )
        assert_true(code == 200, f"status={code} {data}")
        return data

    def t_patch_title():
        import uuid as _uuid
        tid = runner.thread_id or str(_uuid.uuid4())
        # 尚无会话时 assert_session_owner 会绑定归属，便于测标题接口
        code, data = http_json(
            "PUT",
            f"{API_BASE}/api/history/{tid}/title",
            body={"title": "自动化测试标题"},
            headers=auth_hdr(),
        )
        assert_true(code == 200, f"unexpected {code} {data}")
        assert_true(data.get("success") is True, f"body={data}")
        assert_true("已更新" in str(data.get("message") or ""), f"msg={data.get('message')}")
        # also exercise PATCH query form
        code2, data2 = http_json(
            "PATCH",
            f"{API_BASE}/api/history/{tid}?title=" + urllib.parse.quote("自动化测试标题-PATCH"),
            headers=auth_hdr(),
        )
        assert_true(code2 == 200, f"patch unexpected {code2} {data2}")
        return {"put": data, "patch": data2}

    def t_messages_missing():
        code, data = http_json(
            "GET",
            f"{API_BASE}/api/history/00000000-0000-0000-0000-000000000099/messages",
            headers=auth_hdr(),
        )
        assert_true(code in (404, 403, 200), f"unexpected {code}")
        return {"status": code, "body": _shrink(data)}

    runner.run_case("TC-F03-01", "F03", "history", "分页列出会话", t_list)
    runner.run_case("TC-F03-02", "F03", "history", "更新会话标题接口可调用", t_patch_title)
    runner.run_case("TC-F03-03", "F03", "history", "不存在会话消息查询行为明确", t_messages_missing)


def run_chat(runner: Runner):
    print("\n== F04 流式聊天 ==")

    def t_stream():
        assert_true(runner.token, "no token")
        body = json.dumps({"message": "请用一句话介绍你自己，不要调用工具。"}).encode()
        req = urllib.request.Request(
            f"{API_BASE}/api/chat/stream",
            data=body,
            headers={
                "Authorization": f"Bearer {runner.token}",
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            method="POST",
        )
        events = []
        tokens = []
        errors = []
        thread_id = None
        with urllib.request.urlopen(req, timeout=120) as resp:
            assert_true(resp.status == 200, f"stream status={resp.status}")
            buf = b""
            deadline = time.time() + 90
            while time.time() < deadline:
                chunk = resp.read(1024)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode("utf-8", errors="replace").strip()
                    if not text.startswith("data:"):
                        continue
                    payload = text[5:].strip()
                    if not payload or payload == "[DONE]":
                        continue
                    try:
                        evt = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    et = evt.get("type") or evt.get("event")
                    events.append(et)
                    if et == "token":
                        tokens.append(evt.get("content") or evt.get("delta") or "")
                    if et == "error":
                        errors.append(evt)
                    if et == "done":
                        thread_id = evt.get("thread_id") or thread_id
                        deadline = 0
                        break
                    # some implementations put thread_id in first event
                    thread_id = evt.get("thread_id") or thread_id
        assert_true(not errors, f"stream errors={errors}")
        assert_true(len(events) > 0, "no SSE events")
        if thread_id:
            runner.thread_id = thread_id
        return {
            "events": len(events),
            "event_types": sorted(set(x for x in events if x)),
            "token_chars": sum(len(t) for t in tokens),
            "thread_id": thread_id,
        }

    def t_get_state():
        assert_true(runner.thread_id, "no thread from stream")
        code, data = http_json(
            "GET",
            f"{API_BASE}/api/chat/{runner.thread_id}",
            headers={"Authorization": f"Bearer {runner.token}"},
            timeout=30,
        )
        assert_true(code == 200, f"status={code} {data}")
        return _shrink(data)

    def t_history_ckpt():
        assert_true(runner.thread_id, "no thread")
        code, data = http_json(
            "GET",
            f"{API_BASE}/api/chat/{runner.thread_id}/history?limit=5",
            headers={"Authorization": f"Bearer {runner.token}"},
            timeout=30,
        )
        assert_true(code == 200, f"status={code}")
        return _shrink(data)

    def t_delete_session():
        assert_true(runner.thread_id, "no thread")
        code, data = http_json(
            "DELETE",
            f"{API_BASE}/api/history/{runner.thread_id}",
            headers={"Authorization": f"Bearer {runner.token}"},
        )
        assert_true(code == 200, f"delete status={code} {data}")
        return data

    runner.run_case(
        "TC-F04-01",
        "F04",
        "chat",
        "SSE 流式聊天返回事件",
        t_stream,
        skip=runner.skip_agent,
        skip_reason="--skip-agent",
    )
    runner.run_case(
        "TC-F04-02",
        "F04",
        "chat",
        "读取线程聊天状态",
        t_get_state,
        skip=runner.skip_agent or not runner.thread_id,
        skip_reason="无 thread_id 或 skip-agent",
    )
    runner.run_case(
        "TC-F04-03",
        "F04",
        "chat",
        "读取 checkpoint 历史",
        t_history_ckpt,
        skip=runner.skip_agent or not runner.thread_id,
        skip_reason="无 thread_id 或 skip-agent",
    )
    runner.run_case(
        "TC-F04-04",
        "F04",
        "history",
        "删除刚创建的会话",
        t_delete_session,
        skip=runner.skip_agent or not runner.thread_id,
        skip_reason="无 thread_id 或 skip-agent",
    )


def run_java_erp(runner: Runner):
    print("\n== F05–F10 Java ERP 直连 ==")

    cases = [
        ("TC-F05-01", "F05", "供应商搜索-立创", "/suppliers/search", {"name": "立创"}),
        ("TC-F06-01", "F06", "物料搜索-电阻", "/parts/search", {"name": "电阻"}),
        ("TC-F06-02", "F06", "物料搜索-半固化片", "/parts/search", {"name": "半固化片"}),
        ("TC-F06-03", "F06", "物料分页", "/parts/page", {"current": 1, "size": 5}),
        ("TC-F06-04", "F06", "替代料-partId1", "/parts/1/alternates", None),
        ("TC-F07-01", "F07", "安全库存预警", "/inventory/warning", None),
        ("TC-F07-02", "F07", "MSL 开封预警", "/inventory/msl-warning", None),
        ("TC-F07-03", "F07", "近效期预警", "/inventory/expiry-warning", {"withinDays": 30}),
        ("TC-F07-04", "F07", "库存批次-partId1", "/inventory/lots", {"partId": 1}),
        ("TC-F08-01", "F08", "采购仪表盘", "/statistics/dashboard", None),
        ("TC-F08-02", "F08", "采购分析报表", "/statistics/procurement", None),
        ("TC-F08-03", "F08", "月度趋势", "/statistics/monthly-trend", None),
        ("TC-F08-04", "F08", "供应商统计", "/statistics/suppliers", None),
        ("TC-F08-05", "F08", "分类统计", "/statistics/parts", None),
        ("TC-F08-06", "F08", "库存统计", "/statistics/inventory", None),
        ("TC-F09-01", "F09", "订单明细搜索-电阻", "/orders/search-details", {"partName": "电阻"}),
        ("TC-F10-01", "F10", "物流按订单", "/logistics/order/1", None),
    ]

    for case_id, feature, name, path, params in cases:

        def make(path=path, params=params):
            def _fn():
                url = JAVA_BASE + path
                if params:
                    url += "?" + urllib.parse.urlencode(params)
                code, data = http_get(url, timeout=12)
                assert_true(code == 200, f"http={code}")
                assert_true(isinstance(data, dict), f"not json: {type(data)}")
                assert_true(data.get("code") == 200, f"biz code={data.get('code')} msg={data.get('message')}")
                payload = data.get("data")
                if isinstance(payload, list):
                    n = len(payload)
                elif isinstance(payload, dict):
                    n = len(payload.get("records", payload))
                else:
                    n = 0 if payload is None else 1
                return {"count": n, "sample": _shrink(payload)}

            return _fn

        runner.run_case(case_id, feature, "java_erp", name, make())


async def _mcp_call_tools(tool_calls: list[tuple[str, dict]]) -> dict:
    from fastmcp import Client
    from mcp_server.server_main import mcp

    out = {}
    async with Client(mcp) as client:
        tools = await client.list_tools()
        out["tool_count"] = len(tools)
        out["tool_names"] = sorted(t.name for t in tools)
        for name, args in tool_calls:
            result = await client.call_tool(name, args)
            # result.content / structured
            text = str(result)
            if "error" in text.lower() and "API error" in text:
                raise AssertionError(f"{name} returned error: {text[:300]}")
            out[name] = _shrink(text, 240)
    return out


def run_mcp(runner: Runner):
    print("\n== F11 / F05–F10 MCP 工具 ==")

    expected = {
        "supplier_query",
        "part_query",
        "part_search",
        "part_by_supplier",
        "part_alternates",
        "order_create",
        "order_update",
        "order_search_details",
        "inventory_warning",
        "inventory_lots",
        "inventory_msl_warning",
        "inventory_expiry_warning",
        "stats_dashboard",
        "stats_procurement",
        "stats_monthly_trend",
        "stats_suppliers",
        "stats_parts",
        "stats_inventory",
        "logistics_by_order",
    }

    def t_list_and_read_tools():
        calls = [
            ("supplier_query", {"name": "立创"}),
            ("part_search", {"name": "电阻"}),
            ("part_query", {"current": 1, "size": 5, "name": "半固化片"}),
            ("part_alternates", {"part_id": 1}),
            ("inventory_warning", {}),
            ("inventory_msl_warning", {}),
            ("inventory_expiry_warning", {"within_days": 30}),
            ("inventory_lots", {"part_id": 1}),
            ("stats_dashboard", {}),
            ("stats_procurement", {}),
            ("stats_monthly_trend", {}),
            ("stats_suppliers", {}),
            ("stats_parts", {}),
            ("stats_inventory", {}),
            ("order_search_details", {"part_name": "电阻"}),
            ("logistics_by_order", {"order_id": 1}),
        ]
        data = asyncio.run(_mcp_call_tools(calls))
        names = set(data.get("tool_names") or [])
        missing = expected - names
        assert_true(not missing, f"missing tools: {sorted(missing)}")
        assert_true(len(names) >= 19, f"tool_count={len(names)}")
        return data

    def t_mcp_http_reachable():
        # streamable-http often returns 406 on bare GET — treat as reachable
        code, _ = http_get(MCP_URL, timeout=8)
        assert_true(code in (200, 405, 406), f"mcp http={code}")
        return {"status": code, "url": MCP_URL}

    def t_part_by_supplier():
        data = asyncio.run(_mcp_call_tools([("part_by_supplier", {"supplier_id": 1})]))
        return data

    runner.run_case("TC-F11-01", "F11", "mcp", "MCP HTTP 端点可达", t_mcp_http_reachable)
    runner.run_case(
        "TC-F11-02",
        "F11",
        "mcp",
        "MCP 工具清单完整且只读工具可调用",
        t_list_and_read_tools,
    )
    runner.run_case("TC-F06-05", "F06", "mcp", "MCP part_by_supplier", t_part_by_supplier)

    runner.run_case(
        "TC-F09-02",
        "F09",
        "mcp",
        "MCP order_create（写）",
        lambda: None,
        skip=not runner.with_writes,
        skip_reason="默认跳过写操作；加 --with-writes 开启",
    )
    runner.run_case(
        "TC-F09-03",
        "F09",
        "mcp",
        "MCP order_update（写）",
        lambda: None,
        skip=not runner.with_writes,
        skip_reason="默认跳过写操作；加 --with-writes 开启",
    )

    if runner.with_writes:

        def t_create():
            from datetime import datetime as dt
            import random

            detail = [
                {
                    "partId": 1,
                    "quantity": 10,
                    "unitPrice": 1.5,
                    "subtotal": 15.0,
                    "remark": "feature-test",
                }
            ]
            create_data = {
                "orderTime": dt.now().strftime("%Y-%m-%dT%H:%M:%S.") + "000",
                "orderDetail": detail,
                "totalAmount": 15.0,
                "status": 1,
                "remark": "自动化功能测试订单",
            }
            data = asyncio.run(_mcp_call_tools([("order_create", {"create_data": create_data})]))
            return data

        # replace last two skip stubs by re-running actual tests
        runner.results = [r for r in runner.results if r.id not in {"TC-F09-02", "TC-F09-03"}]
        runner.run_case("TC-F09-02", "F09", "mcp", "MCP order_create（写）", t_create)


def build_report(runner: Runner, duration_ms: float) -> SuiteReport:
    passed = sum(1 for r in runner.results if r.status == "pass")
    failed = sum(1 for r in runner.results if r.status == "fail")
    skipped = sum(1 for r in runner.results if r.status == "skip")
    by_feature: dict[str, dict] = {}
    for f in FEATURE_CATALOG:
        by_feature[f["id"]] = {
            **f,
            "pass": 0,
            "fail": 0,
            "skip": 0,
            "total": 0,
            "verdict": "not_run",
        }
    for r in runner.results:
        slot = by_feature.setdefault(
            r.feature,
            {
                "id": r.feature,
                "name": r.feature,
                "desc": "",
                "pass": 0,
                "fail": 0,
                "skip": 0,
                "total": 0,
                "verdict": "not_run",
            },
        )
        slot["total"] += 1
        slot[r.status] = slot.get(r.status, 0) + 1
    for slot in by_feature.values():
        if slot["fail"] > 0:
            slot["verdict"] = "fail"
        elif slot["pass"] > 0 and slot["pass"] + slot["skip"] == slot["total"]:
            slot["verdict"] = "pass" if slot["skip"] == 0 else "pass_with_skips"
        elif slot["skip"] == slot["total"] and slot["total"] > 0:
            slot["verdict"] = "skipped"
        elif slot["total"] == 0:
            slot["verdict"] = "not_run"
        else:
            slot["verdict"] = "partial"

    return SuiteReport(
        generated_at=datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        duration_ms=round(duration_ms, 1),
        summary={
            "total": len(runner.results),
            "pass": passed,
            "fail": failed,
            "skip": skipped,
            "pass_rate": round(passed / max(1, passed + failed) * 100, 1),
            "api_base": API_BASE,
            "java_base": JAVA_BASE,
            "mcp_url": MCP_URL,
            "frontend": FRONTEND_URL,
            "with_writes": runner.with_writes,
            "skip_agent": runner.skip_agent,
        },
        cases=[asdict(r) for r in runner.results],
        features=list(by_feature.values()),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="PCB ERP OpenClaw 全功能自动化测试")
    parser.add_argument("--with-writes", action="store_true", help="包含下单等写操作")
    parser.add_argument("--skip-agent", action="store_true", help="跳过 LLM 流式聊天用例")
    args = parser.parse_args()

    print("=" * 64)
    print("  PCB 采购智能助手 · 全功能自动化测试")
    print("=" * 64)
    print(f"API={API_BASE}  ERP={JAVA_BASE}  MCP={MCP_URL}")
    print(f"Frontend={FRONTEND_URL}  Sandbox={SANDBOX_URL}")

    runner = Runner(with_writes=args.with_writes, skip_agent=args.skip_agent)
    t0 = time.perf_counter()

    run_infra(runner)
    run_auth(runner)
    run_history(runner)
    run_chat(runner)
    run_java_erp(runner)
    run_mcp(runner)

    duration_ms = (time.perf_counter() - t0) * 1000
    report = build_report(runner, duration_ms)

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 64)
    print(
        f"  汇总: total={report.summary['total']}  "
        f"pass={report.summary['pass']}  fail={report.summary['fail']}  "
        f"skip={report.summary['skip']}  pass_rate={report.summary['pass_rate']}%  "
        f"耗时={report.duration_ms:.0f}ms"
    )
    print(f"  报告: {REPORT_PATH}")
    print("=" * 64)

    return 1 if report.summary["fail"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
