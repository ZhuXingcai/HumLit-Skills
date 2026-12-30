---
name: humlit-library
description: >-
  Auditable academic library & bibliography Skill for 课题文献库(LOD 0 HEAD/漏斗筛选/SSOT),
  文献综述证据脚手架/选题假设/词项校验, 本机只读Zotero接入, GB/T 7714/BibTeX/RIS引用重排与离线撤稿守恒核查, and
  古籍/档案/方志/碑刻史料引用. Requires source-text verification. Do not fabricate bibliographic
  metadata, skip full-text checks, or write back to Zotero.
license: MIT
compatibility: >-
  Python >=3.9 on Windows/macOS/Linux with `humlit` CLI (`humlit-skills`). Works
  offline on saved `.humlit/` project sessions, local BibTeX/RIS/NoteExpress exports,
  and read-only Zotero snapshots.
metadata:
  author: "ZhuXingcai"
  version: "2.0.0rc1"
  repository: "https://github.com/ZhuXingcai/HumLit-Skills"
  stage: "humlit-library"
  openclaw: '{"requires":{"bins":["humlit"]}}'
---

# HumLit Library

课题底账与LOD 0快照、文献综述证据脚手架、选题校验、GB/T 7714引用、Zotero与史料引注。底层统一调用 `humlit` 命令行工具，与其余阶段子 Skill 共享 `.humlit/` 课题底账（跨阶段接力先看 `humlit library --head`）。

## 首次执行前

1. 读 [`python-discovery.md`](references/core/python-discovery.md) 与 [`output-rules.md`](references/core/output-rules.md)，确认 `humlit` 可用与单 JSON / 证据边界。
2. 只读当前任务映射的 `references/tasks/*.md`；遇错或需规范细节再读 `references/docs/*.md`。

<!-- BEGIN GENERATED ROUTES -->
## 本阶段路由（由 manifest.yaml 自动物化）

| 任务 | 触发信号 | 排除信号 | 命令 | 按需读取 |
|------|----------|----------|------|----------|
| `review-write` | 课题库、LOD 0 快照、综述证据、选题假设与证据校验 | 不核对原文的出版级综述或研究空白结论 | `library`<br>`review`<br>`write`<br>`validate`<br>`topics` | `references/tasks/review-write.md` |
| `citation` | 参考文献、BibTeX、RIS、本机 Zotero 与题录导入导出 | 凭记忆补造缺失书目信息 | `cite`<br>`export`<br>`import`<br>`zotero` | `references/tasks/citation.md` |
| `source-citation` | 古籍、档案、方志、碑刻、报刊等史料引用与模板 | 推断用户未提供的版本、卷次或档号 | `cite-source` | `references/tasks/source-citation.md` |
<!-- END GENERATED ROUTES -->

## 边界与接力

- 禁止凭记忆编造书目、页码、统计值或把网络错误写成无结果；所有辅助信号均需核对原文。
- 跨阶段切换无需重复导入：检索获取用 `humlit-discover`，课题库/综述/引用用 `humlit-library`，文稿/制表/格式/润色用 `humlit-manuscript`，盲审/投稿/返修/质性/理论用 `humlit-review-submit`。
