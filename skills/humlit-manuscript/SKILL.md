---
name: humlit-manuscript
description: >-
  Auditable academic manuscript Skill for 学术Word/PDF长文目录切片与元数据质量诊断, Word读写与引文域保护补丁,
  实证统计/相关/回归/问卷质控三线表(data-table), 学位论文格式检查/渲染PDF审计/盲审元数据脱敏, and 中文润色/学术表达诊断(保原意). Do
  not use for general office docs, translation alone, plagiarism percentages, or
  automated rewrite guarantees.
license: MIT
compatibility: >-
  Python >=3.9 on Windows/macOS/Linux with `humlit` CLI (`humlit-skills`, locked
  python-docx, pypdf, openpyxl, pdfplumber). Offline manuscript processing; optional
  Crossref lookup only when `--meta` detects a DOI.
metadata:
  author: "ZhuXingcai"
  version: "2.0.0rc1"
  repository: "https://github.com/ZhuXingcai/HumLit-Skills"
  stage: "humlit-manuscript"
  openclaw: '{"requires":{"bins":["humlit"]}}'
---

# HumLit Manuscript

学术Word/PDF长文切片与原生批注、实证三线表与问卷质控、学位论文格式脱敏与中文学术润色。底层统一调用 `humlit` 命令行工具，与其余阶段子 Skill 共享 `.humlit/` 课题底账（跨阶段接力先看 `humlit library --head`）。

## 首次执行前

1. 读 [`python-discovery.md`](references/core/python-discovery.md) 与 [`output-rules.md`](references/core/output-rules.md)，确认 `humlit` 可用与单 JSON / 证据边界。
2. 只读当前任务映射的 `references/tasks/*.md`；遇错或需规范细节再读 `references/docs/*.md`。

<!-- BEGIN GENERATED ROUTES -->
## 本阶段路由（由 manifest.yaml 自动物化）

| 任务 | 触发信号 | 排除信号 | 命令 | 按需读取 |
|------|----------|----------|------|----------|
| `docx` | 学术 Word、长文切片、PDF 元数据/质量诊断、实证三线表与文档补丁 | 合同、通知、简历等普通办公文档 | `read-paper`<br>`write-docx`<br>`patch-docx`<br>`data-table` | `references/tasks/docx.md` |
| `format` | 论文格式 profile 初始化/校验、检查、渲染 PDF 审计与脱敏套用 | 捏造学校或期刊未提供的格式要求 | `format-check`<br>`format-apply` | `references/tasks/format.md` |
| `polish` | 中文学术表达诊断与保原意润色 | 查重百分比、规避检测或自动改写承诺 | `polish-signals` | `references/tasks/polish.md` |
<!-- END GENERATED ROUTES -->

## 边界与接力

- 禁止凭记忆编造书目、页码、统计值或把网络错误写成无结果；所有辅助信号均需核对原文。
- 跨阶段切换无需重复导入：检索获取用 `humlit-discover`，课题库/综述/引用用 `humlit-library`，文稿/制表/格式/润色用 `humlit-manuscript`，盲审/投稿/返修/质性/理论用 `humlit-review-submit`。
