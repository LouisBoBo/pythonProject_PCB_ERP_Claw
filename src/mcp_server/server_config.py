"""MCP Server 配置 — 从统一 settings 读取。"""

from agent.settings import settings

JAVA_API_BASE_URL = settings.java_api_base_url
MCP_HOST = settings.mcp_host
MCP_PORT = settings.mcp_port
MCP_PATH = settings.mcp_path
