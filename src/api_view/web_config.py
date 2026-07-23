"""
后端配置文件 — 从统一 settings 读取。
"""

from pathlib import Path

from agent.settings import settings

MONGODB_URI = settings.mongodb_uri
MONGODB_DB_NAME = settings.mongodb_db_name
MONGODB_CHECKPOINT_COLLECTION = settings.mongodb_checkpoint_collection

PROJECT_DIR = Path(__file__).parent.parent
AGENT_DIR = PROJECT_DIR / "src" / "agent"
SKILLS_PATH = "/workspace/skills"
MEMORY_PATH = "/AGENTS.md"
SUBAGENTS_CONFIG = PROJECT_DIR / "src" / "subagents.yaml"
AGENTS_MD_PATH = PROJECT_DIR / "src" / "AGENTS.md"

API_TITLE = settings.api_title
API_VERSION = settings.api_version
API_DESCRIPTION = "江西中软 PCB 元器件采购智能助手 API"
