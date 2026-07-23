"""
统一配置中心（生产级）

所有可变配置从环境变量读取，避免散落硬编码。
通过 `from agent.settings import settings` 使用。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

# 项目根目录 .env（不覆盖已有环境变量：K8s/Docker 注入优先）
_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_ROOT / ".env", override=False)
load_dotenv(override=False)


def _app_env() -> str:
    return os.getenv("APP_ENV", "development").strip().lower()


def _is_prod_env() -> bool:
    return _app_env() in {"prod", "production"}


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _bool_prod_aware(name: str, *, default_dev: bool, default_prod: bool) -> bool:
    """未显式设置时：生产环境用更严默认值，开发保持宽松。"""
    if os.getenv(name) is None:
        return default_prod if _is_prod_env() else default_dev
    return _bool(name, default_dev)


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _int_prod_aware(name: str, *, default_dev: int, default_prod: int) -> int:
    if os.getenv(name) is None or os.getenv(name, "").strip() == "":
        return default_prod if _is_prod_env() else default_dev
    return _int(name, default_dev)


def _mongo_uri_has_credentials(uri: str) -> bool:
    """粗检 URI 是否含 user:pass@（不含则生产告警）。"""
    try:
        after_scheme = uri.split("://", 1)[1]
    except IndexError:
        return False
    userinfo = after_scheme.split("@", 1)[0] if "@" in after_scheme else ""
    return bool(userinfo) and ":" in userinfo


@dataclass(frozen=True)
class Settings:
    """应用全局配置。"""

    # ---- LLM ----
    deepseek_api_key: Optional[str] = field(default_factory=lambda: os.getenv("DEEPSEEK_API_KEY"))
    deepseek_base_url: str = field(
        default_factory=lambda: os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
    )
    zhipu_api_key: Optional[str] = field(default_factory=lambda: os.getenv("ZHIPU_API_KEY"))
    zhipu_base_url: str = field(
        default_factory=lambda: os.getenv(
            "ZHIPU_BASE_URL", "https://open.bigmodel.cn/api/paas/v4/"
        )
    )
    main_model: str = field(default_factory=lambda: os.getenv("MAIN_MODEL", "deepseek-v4-pro"))
    summary_model: str = field(
        default_factory=lambda: os.getenv("SUMMARY_MODEL", "deepseek-v4-flash")
    )

    # ---- MongoDB ----
    mongodb_uri: str = field(
        default_factory=lambda: os.getenv(
            "MONGODB_URI",
            "mongodb://39.100.100.28:27017/?authSource=admin",
        )
    )
    mongodb_db_name: str = field(
        default_factory=lambda: os.getenv("MONGODB_DB_NAME", "pcb_langchain_db")
    )
    mongodb_checkpoint_collection: str = field(
        default_factory=lambda: os.getenv("MONGODB_CHECKPOINT_COLLECTION", "checkpoints")
    )

    # ---- OpenSandbox ----
    sandbox_domain: str = field(
        default_factory=lambda: os.getenv("SANDBOX_DOMAIN", "http://127.0.0.1:18080")
    )
    sandbox_use_server_proxy: bool = field(
        default_factory=lambda: _bool("SANDBOX_USE_SERVER_PROXY", False)
    )
    sandbox_request_timeout_sec: int = field(
        default_factory=lambda: _int("SANDBOX_REQUEST_TIMEOUT_SEC", 120)
    )
    sandbox_id: Optional[str] = field(default_factory=lambda: os.getenv("SANDBOX_ID") or None)
    sandbox_api_key: Optional[str] = field(
        default_factory=lambda: os.getenv("SANDBOX_API_KEY") or None
    )
    sandbox_skip_venv_install: bool = field(
        default_factory=lambda: _bool("SANDBOX_SKIP_VENV_INSTALL", False)
    )

    # ---- ERP / MCP ----
    java_api_base_url: str = field(
        default_factory=lambda: os.getenv("JAVA_API_BASE_URL", "http://localhost:8081/api")
    )
    mcp_host: str = field(default_factory=lambda: os.getenv("MCP_HOST", "127.0.0.1"))
    mcp_port: int = field(default_factory=lambda: _int("MCP_PORT", 8001))
    mcp_path: str = field(default_factory=lambda: os.getenv("MCP_PATH", "/mcp"))
    mcp_erp_url: str = field(
        default_factory=lambda: os.getenv("MCP_ERP_URL", "http://127.0.0.1:8001/mcp")
    )
    mcp_analysis_url: str = field(
        default_factory=lambda: os.getenv(
            "MCP_ANALYSIS_URL",
            "https://mcp.api-inference.modelscope.net/af3893df5be041/mcp",
        )
    )
    mcp_api_key: Optional[str] = field(
        default_factory=lambda: os.getenv("MCP_API_KEY") or None
    )

    # ---- Auth ----
    auth_enabled: bool = field(default_factory=lambda: _bool("AUTH_ENABLED", True))
    jwt_secret: str = field(
        default_factory=lambda: os.getenv(
            "JWT_SECRET", "change-me-in-production-pcb-erp-openclaw"
        )
    )
    jwt_expire_hours: int = field(
        default_factory=lambda: _int_prod_aware(
            "JWT_EXPIRE_HOURS", default_dev=72, default_prod=12
        )
    )
    # JSON: [{"user_id":"Louis","username":"Louis","password":"Louis123"}]
    # 生产请用 bcrypt$...（见 scripts/hash_password.py）
    auth_users_json: str = field(
        default_factory=lambda: os.getenv(
            "AUTH_USERS",
            '[{"user_id":"Louis","username":"Louis","password":"Louis123"}]',
        )
    )
    default_user_id: str = field(
        default_factory=lambda: os.getenv("DEFAULT_USER_ID", "Louis")
    )
    default_username: str = field(
        default_factory=lambda: os.getenv("DEFAULT_USERNAME", "Louis")
    )

    # ---- Runtime / resilience ----
    app_env: str = field(default_factory=_app_env)
    allow_degraded_start: bool = field(
        default_factory=lambda: _bool_prod_aware(
            "ALLOW_DEGRADED_START", default_dev=True, default_prod=False
        )
    )
    require_sandbox: bool = field(
        default_factory=lambda: _bool_prod_aware(
            "REQUIRE_SANDBOX", default_dev=True, default_prod=True
        )
    )
    require_mcp: bool = field(default_factory=lambda: _bool("REQUIRE_MCP", False))
    require_java_erp: bool = field(
        default_factory=lambda: _bool("REQUIRE_JAVA_ERP", False)
    )
    # Mongo 失败时可降级内存 checkpointer；生产默认强制持久化
    require_mongodb: bool = field(
        default_factory=lambda: _bool_prod_aware(
            "REQUIRE_MONGODB", default_dev=False, default_prod=True
        )
    )
    cors_origins: str = field(
        default_factory=lambda: os.getenv(
            "CORS_ORIGINS", "http://localhost:3001,http://127.0.0.1:3001"
        )
    )
    api_title: str = field(
        default_factory=lambda: os.getenv("API_TITLE", "江西中软 PCB 采购智能助手 API")
    )
    api_version: str = field(default_factory=lambda: os.getenv("API_VERSION", "1.2.0"))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))
    audit_log_enabled: bool = field(
        default_factory=lambda: _bool("AUDIT_LOG_ENABLED", True)
    )
    # 生产默认拒绝弱配置启动
    fail_on_insecure_config: bool = field(
        default_factory=lambda: _bool_prod_aware(
            "FAIL_ON_INSECURE_CONFIG", default_dev=False, default_prod=True
        )
    )

    # ---- Rate limit / security headers ----
    rate_limit_enabled: bool = field(
        default_factory=lambda: _bool("RATE_LIMIT_ENABLED", True)
    )
    rate_limit_window_sec: int = field(
        default_factory=lambda: _int("RATE_LIMIT_WINDOW_SEC", 60)
    )
    rate_limit_max_requests: int = field(
        default_factory=lambda: _int("RATE_LIMIT_MAX_REQUESTS", 180)
    )
    login_rate_limit_max: int = field(
        default_factory=lambda: _int("LOGIN_RATE_LIMIT_MAX", 10)
    )
    security_headers_enabled: bool = field(
        default_factory=lambda: _bool("SECURITY_HEADERS_ENABLED", True)
    )

    # ---- Ports (launcher) ----
    backend_port: int = field(default_factory=lambda: _int("BACKEND_PORT", 8091))
    frontend_port: int = field(default_factory=lambda: _int("FRONTEND_PORT", 3001))

    def auth_users(self) -> List[Dict[str, str]]:
        try:
            data = json.loads(self.auth_users_json)
            if isinstance(data, list):
                return data
        except json.JSONDecodeError:
            pass
        return [
            {
                "user_id": self.default_user_id,
                "username": self.default_username,
                "password": "Louis123",
            }
        ]

    def cors_origin_list(self) -> List[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

    def is_production(self) -> bool:
        return self.app_env in {"prod", "production"}

    def _has_plaintext_passwords(self) -> bool:
        for u in self.auth_users():
            pw = str(u.get("password") or "")
            if not pw:
                continue
            if not (
                pw.startswith("bcrypt$")
                or pw.startswith("sha256$")
                or pw.startswith("$2")
            ):
                return True
        return False

    def security_warnings(self) -> List[str]:
        """启动/健康检查用的安全告警（不含密钥明文）。"""
        warnings: List[str] = []
        default_jwts = {
            "change-me-in-production-erp-openclaw",
            "change-me-in-production-pcb-erp-openclaw",
        }
        if self.jwt_secret in default_jwts or len(self.jwt_secret) < 32:
            warnings.append("JWT_SECRET 使用默认值或过短，生产环境必须更换")
        if not self.auth_enabled:
            warnings.append("AUTH_ENABLED=false，所有接口无登录校验")
        if self.allow_degraded_start and not self.require_sandbox:
            warnings.append("沙箱非强制且允许降级：沙箱失败时可能落到本机 Shell")
        if self.is_production() and self.allow_degraded_start:
            warnings.append("生产环境 ALLOW_DEGRADED_START=true，存在降级到不安全路径风险")
        if self.is_production() and not self.require_sandbox:
            warnings.append("生产环境 REQUIRE_SANDBOX=false，禁止本机 Shell 降级未强制")
        if self.is_production() and not self.require_mongodb:
            warnings.append("生产环境 REQUIRE_MONGODB=false，会话可能不持久")
        if self.is_production() and not _mongo_uri_has_credentials(self.mongodb_uri):
            warnings.append("生产环境 MONGODB_URI 未含账号密码，鉴权库将失败或降级")
        if self._has_plaintext_passwords():
            warnings.append("AUTH_USERS 含明文密码，生产请改用 bcrypt$（scripts/hash_password.py）")
        if self.cors_origins.strip() == "*":
            warnings.append("CORS_ORIGINS=* 过于宽松，生产请限制前端域名")
        if self.mcp_host not in {"127.0.0.1", "localhost"} and not self.mcp_api_key:
            warnings.append("MCP 未绑定本机且未配置 MCP_API_KEY，存在未鉴权调用风险")
        if not self.deepseek_api_key:
            warnings.append("未配置 DEEPSEEK_API_KEY")
        return warnings

    def validate_startup(self) -> None:
        """打印安全告警；生产或 FAIL_ON_INSECURE_CONFIG 时拒绝弱配置启动。"""
        warns = self.security_warnings()
        for w in warns:
            print(f"[SECURITY] {w}")
        if not (self.is_production() or self.fail_on_insecure_config):
            return

        blocking_keys = (
            "JWT_SECRET",
            "AUTH_ENABLED=false",
            "ALLOW_DEGRADED_START=true",
            "REQUIRE_SANDBOX=false",
            "明文密码",
            "CORS_ORIGINS=*",
        )
        if self.is_production():
            blocking_keys = blocking_keys + (
                "REQUIRE_MONGODB=false",
                "MONGODB_URI 未含账号密码",
            )

        blocking = [w for w in warns if any(k in w for k in blocking_keys)]
        if blocking:
            raise RuntimeError(
                "不安全配置阻止启动："
                + "; ".join(blocking)
                + "（开发可设 APP_ENV=development；生产请修复后重试）"
            )

    def public_dict(self) -> Dict[str, Any]:
        """可对外暴露的非敏感配置（用于 /health）。"""
        return {
            "app_env": self.app_env,
            "sandbox_domain": self.sandbox_domain,
            "mcp_erp_url": self.mcp_erp_url,
            "java_api_base_url": self.java_api_base_url,
            "auth_enabled": self.auth_enabled,
            "allow_degraded_start": self.allow_degraded_start,
            "require_sandbox": self.require_sandbox,
            "require_mcp": self.require_mcp,
            "require_mongodb": self.require_mongodb,
            "mongodb_db_name": self.mongodb_db_name,
            "rate_limit_enabled": self.rate_limit_enabled,
            "security_headers_enabled": self.security_headers_enabled,
            "security_warnings": self.security_warnings(),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
