"""
服务依赖健康探测（OpenSandbox / MCP / Mongo / Java ERP）。
"""

from __future__ import annotations

import logging
from typing import Any, Dict

import httpx
from pymongo import MongoClient

from agent.settings import settings

logger = logging.getLogger(__name__)


def _check_http(url: str, timeout: float = 3.0) -> Dict[str, Any]:
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(url)
            return {
                "ok": resp.status_code < 500,
                "status_code": resp.status_code,
                "url": url,
            }
    except Exception as e:
        return {"ok": False, "error": str(e), "url": url}


def check_sandbox() -> Dict[str, Any]:
    base = settings.sandbox_domain.rstrip("/")
    return _check_http(f"{base}/health")


def check_mcp() -> Dict[str, Any]:
    # MCP streamable HTTP 对 GET 可能 405/406，能连通即视为存活
    url = settings.mcp_erp_url
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.get(url)
            return {
                "ok": resp.status_code < 500,
                "status_code": resp.status_code,
                "url": url,
            }
    except Exception as e:
        return {"ok": False, "error": str(e), "url": url}


def check_java_erp() -> Dict[str, Any]:
    base = settings.java_api_base_url.rstrip("/")
    # 根路径常 404，只要 TCP/HTTP 有响应即可
    return _check_http(base if base.endswith("/api") else base + "/")


def check_mongodb() -> Dict[str, Any]:
    """探测 Mongo：不仅 ping，还验证目标库可读（暴露缺认证等问题）。"""
    try:
        client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=3000)
        client.admin.command("ping")
        db = client[settings.mongodb_db_name]
        # list_collection_names 在开启 auth 且 URI 无账号时会失败
        colls = db.list_collection_names()
        client.close()
        return {
            "ok": True,
            "db": settings.mongodb_db_name,
            "collections": len(colls),
        }
    except Exception as e:
        return {
            "ok": False,
            "error": str(e),
            "db": settings.mongodb_db_name,
            "hint": "若报 Unauthorized，请在 MONGODB_URI 填入 user:password（authSource=admin）",
        }


def collect_dependency_status() -> Dict[str, Any]:
    """快速探测依赖；单项失败不影响整体返回。"""
    deps = {}
    for name, fn in (
        ("sandbox", check_sandbox),
        ("mcp", check_mcp),
        ("mongodb", check_mongodb),
        ("java_erp", check_java_erp),
    ):
        try:
            deps[name] = fn()
        except Exception as e:
            deps[name] = {"ok": False, "error": str(e)}

    critical_ok = True
    # Mongo：默认非关键（可降级内存 checkpoint）；REQUIRE_MONGODB=true 时才卡死
    if settings.require_mongodb or not settings.allow_degraded_start:
        critical_ok = critical_ok and deps["mongodb"].get("ok", False)
    if settings.require_sandbox:
        critical_ok = critical_ok and deps["sandbox"].get("ok", False)
    if settings.require_mcp:
        critical_ok = critical_ok and deps["mcp"].get("ok", False)
    if settings.require_java_erp:
        critical_ok = critical_ok and deps["java_erp"].get("ok", False)

    any_soft_fail = not (
        deps["sandbox"].get("ok")
        and deps["mcp"].get("ok")
        and deps["java_erp"].get("ok")
        and deps["mongodb"].get("ok")
    )
    return {
        "dependencies": deps,
        "critical_ok": critical_ok,
        "degraded": any_soft_fail,
    }
