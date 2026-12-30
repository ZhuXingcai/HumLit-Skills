# Task Fragment: 下载 / 全文获取

## 触发条件

下载合法 OA PDF、CNKI 论文、详情、摘要/全文或建立校外认证会话。

## 排除条件

绕过付费墙、验证码、机构认证，或把摘要冒充全文。

## 前置条件

DOI OA 需要网络；CNKI 需要本地浏览器、Driver 和用户合法机构权限。

## 决策流程

| 用户意图 | cnki_feasible: true | cnki_feasible: false |
|----------|--------------------|--------------------|
| 已有 DOI，下载合法 OA PDF | `download --doi <DOI>` | 同左 |
| 下载 CNKI 论文 | `search --download` 或 `download --from-session` | 不可用；不能用普通 API 摘要冒充全文 |
| 获取摘要/全文 | `read-detail --indices ... --fulltext`（单篇直查用 `--url`；长文/本地 PDF 可加 `--toc` / `--section` / `--max-chars`） | API 源用搜索返回的摘要；本地 PDF（含 Zotero 附件）走离线提取 |

## 命令

| 命令 | 用途 | 关键参数 |
|------|------|----------|
| `read-detail` | 获取摘要/全文（支持 `--url` 单篇直查、CNKI 批量、硕博切片与本地 PDF） | `--url` `--top-n` `--indices` `--fulltext` `--toc` `--section` `--max-chars` `--retry-failed` `--project` |
| `auth-cnki` | 校外认证/会话预热 | `--auth-url` `--verify-url` `--institution` `--wait-seconds` `--captcha-timeout` `--direct-domain` `--keep-browser` `--force` `--reuse-session` |
| `download [url1 ...]` | 单篇/批量 CNKI 下载，或 DOI 解析并保存合法 OA PDF | `--doi` `--from-session` `--top-n` `--dir` `--file-format` `--fallback-format` `--citation-style` `--report-output` `--retry-failed` `--project` `--link-only` |

## 搜索与下载联动

当用户意图是"搜索并下载"或"下载文献"时，若用户未明确说明，先追问两个选项：
- 下载文件格式：`pdf` / `caj`（默认推荐 `pdf`）
- 下载清单引用格式：`gbt7714` / `apa` / `mla` / `chicago`（中文论文默认推荐 `gbt7714`）

当用户意图是"搜索并下载"时，优先使用 `search ... --download`（一步完成），避免分两步操作：
- "帮我搜20篇XX的论文并下载" → `search "XX" --pages 2 --download --download-top-n 20`
- "搜几篇关于XX的核心期刊论文下载下来" → `search "XX" --core CSSCI --download`
- 仅当用户需要先看结果再决定下载哪些时，才用两步走：`search` → `download --from-session`

## 下载格式策略

- `download --doi` 先用配置了真实邮箱的 Unpaywall，否则用 OpenAlex OA 记录；响应以流式分块写入，默认上限 100 MiB，只有文件以 `%PDF-` 开头才原子保存到 `<dir>/pdf/`。
- DOI 文件名包含规范化片段和稳定哈希，避免不同 DOI 清洗后碰撞；目标文件已存在且是 PDF 时返回 `cached:true` 并保留原文件，非 PDF 既有文件返回 `OA_OUTPUT_EXISTS`，不覆盖。
- CNKI 直链只接受 `http/https` 且 hostname 为 `cnki.net` 或真实子域；仅在字符串中包含 `cnki.net` 的第三方域名会返回 `UNSUPPORTED_URL`。
- `--link-only` 只返回 OA 链接，输出方法名含 `_link`；不得向用户声称文件已下载。
- DOI 无 OA、OA URL 返回登录页/HTML、网络失败或超限时明确返回 `OA_NOT_FOUND`/`OA_DOWNLOAD_FAILED`/`OA_PDF_TOO_LARGE`；不绕过付费墙。
- 用户明确要求 PDF 时，默认先严格下载 PDF 到 `pdf/` 子目录
- 若用户同意兜底：`search --download` 使用 `--download-fallback-format caj`（也可用别名 `--fallback-format caj`），`download --from-session` 使用 `--fallback-format caj`；只有 PDF 按钮不存在等明确失败项才再次尝试 CAJ，并写入 `caj/` 子目录，避免不同格式混放
- 不要静默把 CAJ 当作 PDF 返回；展示结果时必须标明实际格式、是否降级、保存目录

## 下载清单

下载完成后必须展示或引用脚本生成的下载清单：
- `download_report.path` 是 Markdown 清单文件，包含"已下载"与"未下载"两节
- 两节中的条目使用用户选择的引用格式，便于直接放入论文参考文献
- 若某篇缺少完整元数据，清单会用已知题名/URL 降级生成引用；Agent 应标注"元数据待补全"，不得凭记忆补写作者、年份、DOI
- 未下载项必须说明脚本返回的失败原因，例如无 PDF/CAJ 按钮、超时、知网不可达或权限不足

## 校外访问知网

用户在校外、VPN/CARSI/学校统一认证环境下要使用知网时，优先运行 `auth-cnki` 预热会话，而不是让用户自己猜浏览器状态：
- 不绑定具体学校。`--auth-url` 可传 CNKI FSSO、学校图书馆入口、VPN 入口或 CARSI 入口；`--institution` 只有用户明确提供时才使用，不传则让用户手动选择。Agent 不得从论文、路径、历史对话或本地文档推断学校并代填该参数
- `auth-cnki` 默认不复用已有认证，首次使用或更换用户时会要求在浏览器中手动选择机构并登录；只有用户明确传入 `--reuse-session` 才检查并复用本机已有会话。成功认证后，后续 `search` / `read-detail` / `download` 可复用本地 `.humlit/` 状态
- 运行前向用户明示：浏览器会打开；需要手动登录、扫码、短信、滑块等验证；不要关闭浏览器窗口；安全验证期间窗口保持可见，脚本会等待并自动保存 cookies/profile
- 如果用户使用 Clash/Mihomo/Surge/Quantumult X/PAC/系统代理等，询问或识别需要直连的学校认证域名，用 `--direct-domain` 传入；脚本会追加 CNKI/CARSI 直连域名，但 TUN/全局接管仍需要用户在代理软件里配置 DIRECT 规则
- 如果 `auth-cnki` 返回 `already_authenticated: true`，说明用户明确选择了 `--reuse-session`；如果返回 `access_confirmed: true`，说明本次手动认证成功。两种情况下，同一项目后续 `search` / `read-detail` / `download` 可复用 `.humlit/browser-profile` 和 cookies
- 认证只是前置步骤，不是用户“检索/下载”任务的完成条件。认证成功后必须在同一轮继续执行用户原先要求的 `search` / `batch-search` / `read-detail` / `download`，除非用户明确只要求测试登录
- 已经完成过本机认证后，不得再次使用 `--force` 或重新运行默认 `auth-cnki`。后续命令直接复用 `.humlit/` 状态；只有检索明确报告认证失效，才请求用户重新登录
- 如果 `auth-cnki` 返回安全验证超时，但用户确认可见浏览器已登录且窗口仍保留，先直接执行一次原定检索，让检索页状态作最终判定；不得循环启动新的认证窗口。只有检索也明确返回认证/安全门错误时才再次人工介入
- 如果返回 `warning` 且 `access_confirmed: false`，展示脱敏后的 `diagnostics.page.url/title`。若用户尚未完成登录，继续等待现有窗口；若用户已确认登录，则直接尝试原定检索，不要重启认证

## 超时设置

- `read-detail --fulltext` 按 top_n×40s，批量 `download` 按 篇数×45s（含冷却）
- 命令超时转后台时，必须轮询终端文件直到出现 exit_code

沙盒/提权问题详见 [sandbox-escalation.md](../../core/sandbox-escalation.md)。

## 输出合同

JSON 明确实际文件格式、保存路径、字节数、缓存/降级和逐项失败；只有签名验证通过的 PDF 才算已下载。

## 停止与降级

无 OA、HTML 响应、超限或权限失败时不得声称下载成功；CNKI 全文失败可降级为明确标注的摘要，不能用公开 API 摘要冒充全文。

## 附件

- [环境与校外认证](../../../references/environment.md)
- [错误码](../../../references/error-codes.md)
- [检索与下载工作流](../../../references/workflows/retrieval-and-writing.md#文献检索)
