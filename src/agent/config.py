from datetime import timedelta
from pathlib import Path

import httpx
from langchain.chat_models import init_chat_model
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.mongodb import MongoDBSaver
from langgraph.store.memory import InMemoryStore
from opensandbox.config import ConnectionConfigSync
from pymongo import MongoClient

from agent.env_utils import (
    DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL,
    ZHIPU_API_KEY, ZHIPU_BASE_URL,
)
from agent.settings import settings

# ---------- 模型配置 ----------
MAIN_MODEL = ChatOpenAI(
    model=settings.main_model,
    temperature=1.1,
    openai_api_key=DEEPSEEK_API_KEY or settings.deepseek_api_key,
    openai_api_base=DEEPSEEK_BASE_URL or settings.deepseek_base_url,
    max_tokens=2560000,
    model_kwargs={
        "extra_body": {
            "thinking": {"type": "disabled"}
        }
    }
)
SUMMARY_MODEL = ChatOpenAI(
    model=settings.summary_model,
    temperature=0.3,
    openai_api_key=DEEPSEEK_API_KEY or settings.deepseek_api_key,
    openai_api_base=DEEPSEEK_BASE_URL or settings.deepseek_base_url,
    max_tokens=2560000,
    model_kwargs={
        "extra_body": {
            "thinking": {"type": "disabled"}
        }
    }
)
FALLBACK_MODEL = init_chat_model(
    "glm-5.1",
    model_provider="openai",
    temperature=1.0,
    base_url=ZHIPU_BASE_URL or settings.zhipu_base_url,
    api_key=ZHIPU_API_KEY or settings.zhipu_api_key,
    profile={
        "max_input_tokens": 128000,
        "max_output_tokens": 8192,
        "tool_calling": True,
        "structured_output": True,
    }
)

# ---------- 沙箱配置 ----------
_sandbox_kwargs = dict(
    domain=settings.sandbox_domain,
    use_server_proxy=settings.sandbox_use_server_proxy,
    request_timeout=timedelta(seconds=settings.sandbox_request_timeout_sec),
    transport=httpx.HTTPTransport(limits=httpx.Limits(max_connections=20)),
)
if settings.sandbox_api_key:
    _sandbox_kwargs["api_key"] = settings.sandbox_api_key

SANDBOX_CONFIG = ConnectionConfigSync(**_sandbox_kwargs)

# ---------- 路径常量 ----------
EXAMPLE_DIR = Path(__file__).parent.parent
print(f'当前代码执行的工作目录为：{EXAMPLE_DIR}')
SANDBOX_SKILLS_ROOT = "/skills"
SANDBOX_MEMORIES_ROOT = "/memories"
SANDBOX_ANALYSIS_ROOT = "/analysis"
SANDBOX_DATA_ROOT = "/data"
LOCAL_SKILLS_DIR = EXAMPLE_DIR / "skills"
DOWNLOAD_DIR = EXAMPLE_DIR / "download"
LOCAL_SUBAGENT_CONFIG_DIR = EXAMPLE_DIR / "agent/subagents"
LOCAL_AGENTS_MD = EXAMPLE_DIR / "agent/memory/AGENTS.md"

AGENTS_MD_FILENAME = "/AGENTS.md"
USER_PREFERENCES_FILENAME = "preferences.md"

PERSISTED_SKILLS_ROOT = "/persisted-skills"
SKILLS_STORE_NAMESPACE = ("skills",)
SCOPE_MAP = {
    "main": "main",
    "procurement-analyst": "procurement",
    "procurement-order": "order",
}

# ---------- MongoDB（鉴权失败时降级到 Async SQLite，再不行才内存）----------
MONGODB_URI = settings.mongodb_uri
MONGODB_DB_NAME = settings.mongodb_db_name
MONGODB_CHECKPOINT_COLLECTION = settings.mongodb_checkpoint_collection

STORE = InMemoryStore()

_CHECKPOINT_SQLITE_PATH = Path(__file__).resolve().parents[2] / "data" / "checkpoints.sqlite"
_mongodb_client = MongoClient(MONGODB_URI)
_sqlite_conn = None  # aiosqlite 连接，保持存活
CHECKPOINTER = None
_checkpoint_init_error: str | None = None

try:
    _mongodb_client[MONGODB_DB_NAME].list_collection_names()
    CHECKPOINTER = MongoDBSaver(
        client=_mongodb_client,
        db_name=MONGODB_DB_NAME,
        checkpoint_collection_name=MONGODB_CHECKPOINT_COLLECTION,
    )
    print(f"[INFO] MongoDB checkpointer 已就绪: {MONGODB_DB_NAME}/{MONGODB_CHECKPOINT_COLLECTION}")
    try:
        from api_view.runtime_status import runtime_status

        runtime_status.checkpoint_backend = "mongo"
    except Exception:
        pass
except Exception as e:
    _checkpoint_init_error = str(e)
    print(f"[WARNING] MongoDB checkpointer 初始化失败: {e}")
    print(
        "[WARNING] 请检查 MONGODB_URI 是否包含账号密码"
        "（例如 mongodb://user:pass@host:27017/?authSource=admin）"
    )
    try:
        from api_view.runtime_status import runtime_status

        runtime_status.checkpoint_backend = "sqlite_pending"
        runtime_status.degraded = True
        runtime_status.warnings.append(
            "Mongo 不可用，将使用本地 SQLite checkpoint（进程重启可保留会话）"
        )
    except Exception:
        pass


async def ensure_checkpointer():
    """确保 CHECKPOINTER 可用；Mongo 失败时异步初始化 AsyncSqliteSaver。"""
    global CHECKPOINTER, _sqlite_conn

    if CHECKPOINTER is not None:
        return CHECKPOINTER

    try:
        import aiosqlite
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        _CHECKPOINT_SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _sqlite_conn = await aiosqlite.connect(str(_CHECKPOINT_SQLITE_PATH))
        CHECKPOINTER = AsyncSqliteSaver(_sqlite_conn)
        await CHECKPOINTER.setup()
        print(f"[INFO] 已降级到 Async SQLite checkpointer: {_CHECKPOINT_SQLITE_PATH}")
        try:
            from api_view.runtime_status import runtime_status

            runtime_status.checkpoint_backend = "sqlite"
            runtime_status.degraded = True
        except Exception:
            pass
        return CHECKPOINTER
    except Exception as sqlite_err:
        from langgraph.checkpoint.memory import InMemorySaver

        print(f"[WARNING] SQLite checkpointer 也失败，降级为内存模式: {sqlite_err}")
        CHECKPOINTER = InMemorySaver()
        try:
            from api_view.runtime_status import runtime_status

            runtime_status.checkpoint_backend = "memory"
            runtime_status.degraded = True
            runtime_status.warnings.append(
                "checkpoint 使用内存模式：进程重启后会话状态会丢失"
                "（请配置 Mongo 或确保 data/ 可写）"
            )
        except Exception:
            pass
        return CHECKPOINTER
