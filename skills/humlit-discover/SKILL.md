---
name: humlit-discover
description: >-
  Auditable academic discovery Skill for 文献/论文检索 (CNKI高级/专业检索, OpenAlex, Semantic
  Scholar, arXiv, NSSD, DBLP), 离线SCI/SSCI/A&HCI/ESCI/CCF与中科院预警刊筛查, 引文追踪/趋势,
  OA与合法CNKI下载/全文获取, and 环境自检/工作流. Public APIs are conditional live; CNKI needs desktop
  browser and lawful access. Do not use for general web search, news/weather, code
  docs, or paywall bypass.
license: MIT
compatibility: >-
  Python >=3.9 on Windows/macOS/Linux with `humlit` CLI (`humlit-skills`). Live APIs
  need network access; CNKI commands need desktop Chrome/Edge, WebDriver, and lawful
  institutional access.
metadata:
  author: "ZhuXingcai"
  version: "2.0.0rc1"
  repository: "https://github.com/ZhuXingcai/HumLit-Skills"
  stage: "humlit-discover"
  openclaw: '{"requires":{"bins":["humlit"]}}'
---

# HumLit Discover

学术文献检索、国际核心与预警筛选、引文追踪、OA/合法CNKI全文获取与环境运维。底层统一调用 `humlit` 命令行工具，与其余阶段子 Skill 共享 `.humlit/` 课题底账（跨阶段接力先看 `humlit library --head`）。

## 首次执行前

1. 读 [`python-discovery.md`](references/core/python-discovery.md) 与 [`output-rules.md`](references/core/output-rules.md)，确认 `humlit` 可用与单 JSON / 证据边界。
2. 只读当前任务映射的 `references/tasks/*.md`；遇错或需规范细节再读 `references/docs/*.md`。

<!-- BEGIN GENERATED ROUTES -->
## 本阶段路由（由 manifest.yaml 自动物化）

| 任务 | 触发信号 | 排除信号 | 命令 | 按需读取 |
|------|----------|----------|------|----------|
| `search` | 学术文献检索、研究趋势或引文追踪 | 通用网页、新闻、天气或代码文档搜索 | `search`<br>`batch-search`<br>`citations`<br>`trends` | `references/tasks/search.md` |
| `download` | OA 或合法 CNKI 全文、详情与单篇/批量下载 | 绕过付费墙、验证码或机构认证 | `download`<br>`auth-cnki`<br>`read-detail` | `references/tasks/download.md` |
| `operations` | 环境自检、缓存清理或预定义工作流 | 把连接器存在解释为 live 服务已验证 | `check`<br>`clean-cache`<br>`workflows` | `references/core/python-discovery.md` |
<!-- END GENERATED ROUTES -->

## 边界与接力

- 禁止凭记忆编造书目、页码、统计值或把网络错误写成无结果；所有辅助信号均需核对原文。
- 跨阶段切换无需重复导入：检索获取用 `humlit-discover`，课题库/综述/引用用 `humlit-library`，文稿/制表/格式/润色用 `humlit-manuscript`，盲审/投稿/返修/质性/理论用 `humlit-review-submit`。
