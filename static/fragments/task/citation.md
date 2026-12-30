# Task Fragment: 引用 / 导出 / 题录导入

## 触发条件

格式化参考文献、导出 BibTeX/RIS/表格或导入题录。

## 排除条件

凭记忆补写作者、年份、卷期页码、DOI 或其他缺失字段。

## 前置条件

需要有效 session/project 或受支持的 NoteExpress、Refworks、BibTeX 文件。

## 决策流程

| 用户意图 | 命令 |
|----------|------|
| 导入题录 | `import "file"`（NoteExpress/Refworks/BibTeX） |
| 只读读取本机 Zotero | `zotero [词] [--collection 集合] --save --project <课题>` |
| 导出 | `export --format bibtex/ris/markdown/json/excel/gbt7714/gbt7714-author-year/chinese-econ/footnote/apa/mla/chicago` |
| 生成引用与角标重排 | `cite --style gbt7714/gbt7714-author-year/chinese-econ/footnote/apa/mla/chicago [--from-file draft.md --rewrite-output final.md --bibtex-output refs.bib --in-text]` |

题录导入、现有元数据格式化与导出不依赖知网；但 `cite` 遇到缺卷期页码且带 CNKI URL 的记录时会尝试详情页补全。CNKI 不可用时仍可对已有字段生成引用，但必须保留缺失项，不能声称元数据完整。

## 命令

| 命令 | 用途 | 关键参数 |
|------|------|----------|
| `export` | 导出文献列表 | `--format` `--indices` `--output` `--raw` `--project` |
| `cite` | 生成引用、角标重排与离线四向守恒/撤稿核查 | `--style` `--indices` `--from-file` `--audit` `--check-fidelity` `--retraction-csv` `--rewrite-output` `--bibtex-output` `--in-text` `--no-enrich` `--raw` `--project` |
| `import "file"` | 导入知网导出的题录文件 | NoteExpress/Refworks/BibTeX `--append` `--project` |
| `zotero [query]` | 只读快照读取本机 Zotero（绝不写回、不锁库） | `--collection` `--data-dir` `--list-collections` `--save` `--append` `--project` |

## 要点

- **引用格式由脚本生成**：Agent 不手拼 GB/T 7714，由 `cite` 命令统一导出。
- `cite` / `export` 加 `--raw` 输出纯文本（直接展示给用户时使用），否则输出 JSON。
- 引用格式直接完整展示，不截断。
- `cite` 会尝试对缺卷期页码的知网记录走 detail、对 DOI 记录走 Crossref；这些是条件性 live 补全，失败不应由 Agent 凭记忆填字段。
- `import` 成功时覆盖 session（可配合 `--project` 导入到指定课题）。
- BibTeX 导入按 entry/字段结构解析，支持平衡花括号、引号值、`@string` 宏和常见转义；无法形成题名的 entry 不写入 session。它不是 LaTeX 编译器，复杂自定义宏仍应先在文献管理器中展开后导出。
- 缺失元数据时标注"未获取"，不得凭记忆补写作者、年份、DOI。

## 输出合同

返回 JSON 或显式请求的 raw 文本；缺失元数据保持可见，条件性补全失败不改变已有字段。

## 停止与降级

题录解析失败或无 session 时停止；CNKI/Crossref 不可用时仍格式化已有字段，但不得声称完整。

## 附件

- [引用建议](../../../references/workflows/retrieval-and-writing.md#引用建议) — 识别需引用句子 → 搜索匹配 → 区分必须/建议
