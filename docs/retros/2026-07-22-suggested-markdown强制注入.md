# 回顾：suggested_markdown 强制注入（根因）

日期：2026-07-22

## 问题

模型把表外说明（「按供应商…」「本月合计…」）粘进表格末格。反复加剥离子治标不治本。

## 根因

工具已返回合法 `suggested_markdown`，但用户可见正文仍依赖模型「照抄」——不可靠。

## 措施

1. `api_view/suggested_markdown_embed.py`：本轮工具若含 `suggested_markdown`，正文未忠实包含则**整段替换为工具原文**。
2. 挂入 `finalize_display_assistant_messages`（保存前）。
3. SSE `done.final_assistants` + 前端覆盖流式脏稿。

## 规则

- 新查询类工具优先返回 `suggested_markdown`，由服务端强制展示。
- **禁止**再为「粘进末格」加场景专用 repair；剥离子仅作旧脏稿兜底。
