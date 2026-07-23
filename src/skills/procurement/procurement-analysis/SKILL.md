---
name: procurement-analysis
description: >
  PCB 采购分析主技能包。串联：需求拆解 → ERP/外部数据 → 分析 → 图表 → 报告。
  适用于元器件比价、替代料评估、MSL/效期风险、供应商综合评分、采购策略建议。
---

# PCB 采购分析技能（操作手册）

## 语言要求
- 全过程**简体中文**；禁止英文进度句。

## 适用场景
- 同规格多供应商比价、替代料、库存/MSL/效期风险、采购统计、供应商评分、采购策略报告

## 分析流程（5 步）

### 第 1 步：理解需求
提取【任务目标】【用户偏好】【分析需求正文】；明确维度：比价 / 替代 / 库存风险 / 趋势 / 综合评估。

### 第 2 步：收集数据

**2a. ERP 内部（必须）**
- `supplier_query` / `part_search` / `part_query` / `part_by_supplier`
- `part_alternates` / `order_search_details`
- `inventory_warning` / `inventory_lots` / `inventory_msl_warning` / `inventory_expiry_warning`
- `stats_*` / `logistics_by_order`

**2b. 外部数据（深度分析建议有）**
1. 读取 `/skills/procurement/supplier-price-urls/data/url_mapping.yaml`
2. 有 URL → `web-scraper`；无 URL → `web_search`

### 第 3 步：执行分析
价格 / 交期 / MSL·效期·安全库存 / 替代料 / RoHS；可用 `execute` 跑 pandas。

### 第 4 步：生成图表（深度分析 · **必须**）

深度分析报告**至少生成 2 张图**（缺图视为未完成），推荐：
1. 供应商金额/占比对比（柱状或饼图，`bar` / `pie`）
2. 月度采购额或价格走势（**必须折线图 `line`**，禁止用柱状图冒充趋势）

流程：
1. `read_file` → `/skills/procurement/chart_params.md`
2. 调用 `generate_visualization`（可多次，不同 `chart_type`；**趋势一律 `line`**）
3. 把返回的图片 Markdown（`![标题](url)`）**原样粘贴**进报告对应小节；**禁止**只有表没有图  
   - 工具现已直接返回 `![标题](url)`，勿再改写成纯文字「图表已生成」  
   - **禁止**用「采购仪表盘 / 月度采购趋势」短 stub 代替完整比价/分析报告
4. 月度趋势若再附表：表头必须是 `| 月份 | 订单数 | 采购额 |`，禁止「列1 / 列2」无名表

若某图生成失败：在报告中用一句话说明失败原因，仍须尽量给出至少一张成功图。

### 第 5 步：输出报告（两阶段·强制）

**目标：尽快让用户读到一篇完整报告；禁止写表工具与报告正文交替抢输出。**

**阶段A（备料）**  
1. 读报告技能 + 金标准：`procurement-report/SKILL.md`、`gold_sample.md`（必须）  
2. 数据齐后：出图（`generate_visualization`，趋势用折线）+ 用 `write_markdown_table` 写**关键表**（约 2 张即可，不必堆满）  
3. 允许 1～2 句短进度；**禁止**输出「# 📊…采购分析报告」长正文  

**阶段B（成稿）**  
4. 关键表/图返回后尽快调用 `emit_procurement_report(markdown=完整报告)`（嵌入表原文与 `![…](url)`；用户侧会流式看到正文）  
5. **禁止**再堆表 / `write_file`；禁止用多段助手短回复拆开报告  
6. 文末询问是否下载；用户确认后由主 Agent `save_report_locally`

## 输出结构（对用户可见）
1. 【完整报告正文】（必填，格式必须符合 `procurement-report` 技能）
2. 【下载确认】（必填，结尾询问）

## 禁止
- 编造 MPN/价格/库存
- 快速查询场景加载本技能
- 输出报告前 `write_file`
- 未经用户确认就下载/保存
- 表格挤成一行 / 标题粘连（见 procurement-report）
