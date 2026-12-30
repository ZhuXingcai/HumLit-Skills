# Task Fragment: 审稿返修与回复函脚手架

## 触发条件

拆解审稿意见、消化 Word 原生批注线程、定位稿件锚点并起草 Response Letter / 返修补丁模板。

## 排除条件

替代作者做出学术回应承诺、编造实验结果或声称已获得审稿人认可。

## 前置条件

需要审稿意见文件（`.txt/.md/.docx`）或带批注的 `.docx` 稿件；结合原稿定位时提供 `--manuscript`。

## 决策流程

1. **提取与拆解意见** → 独立意见文件跑 `rebuttal comments.txt --manuscript draft.docx --init-patch patch.json`；若审稿/导师批注直接在 Word 内，跑 `rebuttal annotated.docx --from-docx-comments --init-patch patch.json`。
2. **核对锚点与边界** → 检查每条意见匹配到的 `[Pn]` 段落锚点与 `unmatched` 项，确认未漏意见。
3. **协同定稿** → Agent 据原稿证据起草回复要点并标明需作者补充的数据/观点；经作者确认后再用 `patch-docx` 写回修改。

## 命令

| 命令 | 用途 | 关键参数 |
|------|------|----------|
| `rebuttal "file"` | 拆解审稿意见或 Word 批注并生成回复函与补丁模板 | `--manuscript` `--from-docx-comments` `--format` `-o` `--init-patch` `--raw` |

## 要点

- `--from-docx-comments` 直接解析 `word/comments.xml` 与 `commentsExtended.xml` 线程，保留父子回复关系与被批注正文锚点，无需二次拆文。
- `--init-patch` 产出 `patch-docx` 模板 JSON，不直接修改原 `.docx`。
- 生成的回复函是结构化脚手架，涉及研究设计、数据复核或理论辩护的内容必须由作者审核定稿。
- 错误码见 [error-codes.md](../../../references/error-codes.md)。

## 输出合同

返回结构化意见条目、候选正文锚点、Response Letter 脚手架与可选补丁模板路径。

## 停止与降级

未检出有效意见或批注时返回 `NO_COMMENTS_FOUND` 并提示核对输入格式；不得捏造审稿意见或回复承诺。

## 附件

- [错误码](../../../references/error-codes.md)
- [实证报告与盲审合规标准](../../../references/standards/empirical-reporting-and-blind-review.md)
