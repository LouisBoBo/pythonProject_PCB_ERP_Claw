"""运行时状态（降级标记、沙箱 ID 等），供 /health 查询。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class RuntimeStatus:
    ready: bool = False
    degraded: bool = False
    sandbox_id: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    mcp_erp_ok: bool = False
    mcp_chart_ok: bool = False
    sandbox_ok: bool = False
    # mongo | memory
    checkpoint_backend: str = "unknown"
    # 沙箱失败后是否落到本机 Shell
    local_shell_fallback: bool = False


runtime_status = RuntimeStatus()
