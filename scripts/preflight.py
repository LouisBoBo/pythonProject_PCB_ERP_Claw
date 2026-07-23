#!/usr/bin/env python3
"""启动前预检：依赖健康 + 安全配置告警。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main() -> int:
    from agent.settings import settings
    from api_view.health_deps import collect_dependency_status

    print("=" * 60)
    print(" PCB 采购智能助手 · 预检")
    print("=" * 60)
    print(f"APP_ENV={settings.app_env}  AUTH_ENABLED={settings.auth_enabled}")

    warns = settings.security_warnings()
    if warns:
        print("\n[安全告警]")
        for w in warns:
            print(f"  - {w}")
    else:
        print("\n[安全告警] 无")

    print("\n[依赖探测]")
    status = collect_dependency_status()
    for name, info in status["dependencies"].items():
        mark = "OK" if info.get("ok") else "FAIL"
        extra = info.get("error") or info.get("url") or info.get("db") or ""
        print(f"  [{mark:4}] {name:10} {extra}")
    print(f"\ncritical_ok={status['critical_ok']}  degraded={status['degraded']}")

    # 非 0 仅表示关键依赖失败，便于 CI
    return 0 if status["critical_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
