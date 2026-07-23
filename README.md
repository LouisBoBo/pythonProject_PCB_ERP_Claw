# 江西中软 PCB 采购智能助手（PCB ERP OpenClaw）

面向 **PCB / 电子元器件及原材料** 的采购分析与下单助手，对接本机 PCB Java ERP（`:8081`）。

默认端口：**前端 3001 / API 8091 / MCP 8001 / Java ERP 8081**。

## 架构

```
浏览器 (Vue :3001)
    │
FastAPI (:8091)
    ├── Agent (DeepAgents) ── OpenSandbox (:18080) ── Skills
    ├── MCP Client ────────── ERP MCP (:8001) ──── PCB Java ERP (:8081)
    └── MongoDB (pcb_langchain_db)
```

## 快速启动

1. 确认 PCB ERP 已启动：<http://localhost:8081/swagger-ui.html>
2. 配置环境：`cp .env.example .env` 并填写 API Key
3. 依赖检查与启动：

```bash
cd /Users/hebo/ai_projects/PCB_ERP_OPENCLAW
python3 scripts/preflight.py
python3 scripts/smoke_erp_apis.py
python3 start_all.py --with-mcp
```

或分步：

```bash
# MCP
PYTHONPATH=src python3 -m mcp_server.server_main

# 后端
PYTHONPATH=src python3 -m uvicorn api_view.web_main:app --reload --host 0.0.0.0 --port 8091

# 前端
cd frontend && npm install && npm run dev
```

| 服务 | 地址 |
|------|------|
| 前端 | http://localhost:3001 |
| API / Docs | http://localhost:8091/docs |
| 健康检查 | http://localhost:8091/health |
| ERP MCP | http://127.0.0.1:8001/mcp |
| PCB Java ERP | http://localhost:8081 |

默认登录：`Louis` / `Louis123`

## PCB 能力亮点

- 供应商/物料查询（MPN、封装、MSL、MOQ、交期）
- 替代料、安全库存 / MSL 开封 / 近效期预警
- 采购仪表盘与统计报表（ERP `/statistics/*`）
- 深度分析报告 + 图表；下单 HITL 审批

## 示例问题

- 「查一下立创相关供应商」
- 「搜索 0402 电阻 / 半固化片」
- 「这个料有没有替代料」
- 「库存预警和 MSL、近效期」
- 「本月采购仪表盘」
- 「对比立创和 Digi-Key 的 LDO 采购价，给出建议」
- 「下一单：某电阻 1000 个，供应商立创」
