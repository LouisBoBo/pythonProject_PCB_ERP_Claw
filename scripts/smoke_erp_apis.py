#!/usr/bin/env python3
"""冒烟：直接打 PCB Java ERP 关键查询接口，确认 MCP 依赖的后端可用。"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request

BASE = os.getenv("JAVA_API_BASE_URL", "http://127.0.0.1:8081/api")


def get(path: str, params: dict | None = None):
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    cases = [
        ("供应商-立创", "/suppliers/search", {"name": "立创"}),
        ("物料-电阻", "/parts/search", {"name": "电阻"}),
        ("物料-半固化片", "/parts/search", {"name": "半固化片"}),
        ("库存预警", "/inventory/warning", None),
        ("MSL预警", "/inventory/msl-warning", None),
        ("近效期预警", "/inventory/expiry-warning", {"withinDays": 30}),
        ("仪表盘", "/statistics/dashboard", None),
        ("采购分析", "/statistics/procurement", None),
        ("月度趋势", "/statistics/monthly-trend", None),
        ("供应商统计", "/statistics/suppliers", None),
        ("分类统计", "/statistics/parts", None),
        ("库存统计", "/statistics/inventory", None),
        ("订单明细-电阻", "/orders/search-details", {"partName": "电阻"}),
        ("替代料-partId1", "/parts/1/alternates", None),
        ("批次-partId1", "/inventory/lots", {"partId": 1}),
    ]
    ok = True
    for title, path, params in cases:
        try:
            data = get(path, params)
            code = data.get("code")
            payload = data.get("data")
            if isinstance(payload, list):
                n = len(payload)
            elif isinstance(payload, dict):
                n = len(payload.get("records", payload))
            else:
                n = "?"
            status = "OK" if code == 200 else "FAIL"
            if code != 200:
                ok = False
            print(f"[{status}] {title}: code={code}, count={n}")
        except Exception as e:
            ok = False
            print(f"[FAIL] {title}: {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
