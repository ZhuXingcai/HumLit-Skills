---
name: humlit-review-submit
description: >-
  Auditable peer-review & submission Skill for 有边界模拟盲审信号,
  C刊/国际期刊硬性规范与OOXML匿名防泄自查(含预警刊信号), 审稿意见与Word批注返修回复函(rebuttal), 质性编码簿命中与共现底稿, and
  社科理论框架关键词候选. Agent-assisted outputs require author/source verification. Do not
  predict acceptance, issue official decisions, or claim grounded-theory saturation.
license: MIT
compatibility: >-
  Python >=3.9 on Windows/macOS/Linux with `humlit` CLI (`humlit-skills`).
  Deterministic offline signals and scaffolding; requires human/agent reading of
  actual manuscript text for qualitative judgments.
metadata:
  author: "ZhuXingcai"
  version: "2.0.0rc1"
  repository: "https://github.com/ZhuXingcai/HumLit-Skills"
  stage: "humlit-review-submit"
  openclaw: '{"requires":{"bins":["humlit"]}}'
---

# HumLit Review & Submit

有边界模拟盲审、C刊投稿适配与匿名防泄、审稿返修回复函脚手架、质性编码与理论框架候选。底层统一调用 `humlit` 命令行工具，与其余阶段子 Skill 共享 `.humlit/` 课题底账（跨阶段接力先看 `humlit library --head`）。

## 首次执行前

1. 读 [`python-discovery.md`](references/core/python-discovery.md) 与 [`output-rules.md`](references/core/output-rules.md)，确认 `humlit` 可用与单 JSON / 证据边界。
2. 只读当前任务映射的 `references/tasks/*.md`；遇错或需规范细节再读 `references/docs/*.md`。

<!-- BEGIN GENERATED ROUTES -->
## 本阶段路由（由 manifest.yaml 自动物化）

| 任务 | 触发信号 | 排除信号 | 命令 | 按需读取 |
|------|----------|----------|------|----------|
| `blind-review` | 有边界的模拟盲审、rubric 初始化/校验与送审信号 | 官方盲审、答辩或学术不端结论 | `review-signals` | `references/tasks/blind-review.md` |
| `journal-fit` | 期刊硬性规则、预警信号与匿名泄露自查 | 录用概率、期刊质量或编辑部决定 | `journal-check` | `references/tasks/journal-fit.md` |
| `rebuttal` | 审稿意见拆解、Word 原生批注提取与返修回复函脚手架 | 替代作者做出学术回应承诺或编造实验结论 | `rebuttal` | `references/tasks/rebuttal.md` |
| `qual-coding` | 编码簿模板、关键词或正则命中与共现统计 | 把规则命中冒充语义开放编码或理论饱和 | `qual-code` | `references/tasks/qual-coding.md` |
| `theory-framework` | 社会科学理论目录浏览与关键词候选匹配 | 把关键词重叠分数当作理论适配结论 | `theory-match` | `references/tasks/theory-framework.md` |
<!-- END GENERATED ROUTES -->

## 边界与接力

- 禁止凭记忆编造书目、页码、统计值或把网络错误写成无结果；所有辅助信号均需核对原文。
- 跨阶段切换无需重复导入：检索获取用 `humlit-discover`，课题库/综述/引用用 `humlit-library`，文稿/制表/格式/润色用 `humlit-manuscript`，盲审/投稿/返修/质性/理论用 `humlit-review-submit`。
