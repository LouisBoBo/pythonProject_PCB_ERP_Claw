"""
DeepAgent Chat API - FastAPI 主应用（生产级）

登录/健康检查不阻塞 Agent 初始化：Agent 在后台加载，
避免 Mongo/沙箱慢启动时前端登录一直转圈。
"""

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from agent.settings import settings
from api_view.api import auth_routes, chat, history
from api_view.agent_loader import agent_loader
from api_view.health_deps import collect_dependency_status
from api_view.observability import RequestIdMiddleware, setup_logging
from api_view.runtime_status import runtime_status
from api_view.security_middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from api_view.web_config import API_DESCRIPTION, API_TITLE, API_VERSION

setup_logging()

# 启动安全校验（弱密钥等）
try:
    settings.validate_startup()
except Exception as e:
    print(f"[FATAL] 配置校验失败: {e}")
    raise


async def _init_agent_background():
    """后台初始化 Agent；失败时记录 warning，不拖死 API。"""
    # 先让出事件循环，确保 Uvicorn 完成 Application startup
    await asyncio.sleep(0.05)
    try:
        print("[Startup] Agent 后台初始化开始...")
        await agent_loader.initialize()
        print(f"[Startup] {API_TITLE} Agent 就绪")
        if runtime_status.degraded:
            print(f"[Startup] 降级模式 warnings={runtime_status.warnings}")
    except Exception as e:
        runtime_status.ready = False
        runtime_status.degraded = True
        runtime_status.warnings.append(f"agent_init_failed: {e}")
        print(f"[Startup] Agent 初始化失败: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("=" * 50)
    print(f"正在启动 {API_TITLE}...")
    print("API 立即可用（/api/auth、/health）；Agent 后台加载中")
    print("=" * 50)

    task = asyncio.create_task(_init_agent_background())
    app.state.agent_init_task = task

    yield

    print("=" * 50)
    print(f"正在关闭 {API_TITLE}...")
    print("=" * 50)
    if not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title=API_TITLE,
    description=API_DESCRIPTION,
    version=API_VERSION,
    lifespan=lifespan,
)

# 中间件后添加的先执行：限流 → 安全头 → 请求 ID → CORS
app.add_middleware(CORSMiddleware,
    allow_origins=settings.cors_origin_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "X-Response-Time-Ms", "Retry-After"],
)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)

app.include_router(auth_routes.router, prefix="/api", tags=["认证"])
app.include_router(chat.router, prefix="/api", tags=["对话"])
app.include_router(history.router, prefix="/api", tags=["历史记录"])


@app.get("/", tags=["首页"])
async def root():
    return {
        "name": API_TITLE,
        "version": API_VERSION,
        "description": API_DESCRIPTION,
        "docs": "/docs",
        "health": "/health",
        "live": "/health/live",
        "ready": "/health/ready",
        "auth_enabled": settings.auth_enabled,
        "agent_ready": runtime_status.ready,
    }


def _health_payload() -> dict:
    deps = collect_dependency_status()
    status = "healthy"
    if not runtime_status.ready:
        status = "starting"
    elif runtime_status.degraded or deps["degraded"]:
        status = "degraded"
    if not deps["critical_ok"] and runtime_status.ready:
        status = "unhealthy"

    return {
        "status": status,
        "service": API_TITLE,
        "version": API_VERSION,
        "runtime": {
            "ready": runtime_status.ready,
            "degraded": runtime_status.degraded,
            "sandbox_id": runtime_status.sandbox_id,
            "sandbox_ok": runtime_status.sandbox_ok,
            "mcp_erp_ok": runtime_status.mcp_erp_ok,
            "mcp_chart_ok": runtime_status.mcp_chart_ok,
            "checkpoint_backend": runtime_status.checkpoint_backend,
            "local_shell_fallback": runtime_status.local_shell_fallback,
            "warnings": runtime_status.warnings,
        },
        "config": settings.public_dict(),
        **deps,
    }


@app.get("/health", tags=["系统"])
async def health_check():
    """综合健康检查：含依赖探测与降级状态。"""
    return _health_payload()


@app.get("/health/live", tags=["系统"])
async def health_live():
    """存活探针：进程在即 200（K8s liveness）。"""
    return {"status": "ok", "service": API_TITLE}


@app.get("/health/ready", tags=["系统"])
async def health_ready(response: Response):
    """就绪探针：Agent 就绪且关键依赖可用（K8s readiness）。"""
    payload = _health_payload()
    ready = (
        runtime_status.ready
        and payload.get("critical_ok", False)
        and payload.get("status") != "unhealthy"
    )
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "not_ready",
        "ready": ready,
        "overall": payload.get("status"),
        "critical_ok": payload.get("critical_ok"),
        "agent_ready": runtime_status.ready,
        "degraded": runtime_status.degraded,
        "warnings": runtime_status.warnings[:20],
    }
