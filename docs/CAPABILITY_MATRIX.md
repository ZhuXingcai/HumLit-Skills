# HumLit Skills Capability Claim Ceiling Matrix

> Auto-generated from `evals/capability-contract.json` (schema v2) by `scripts/verify_invariants.py --render-capability-matrix`. Do not edit manually.

| Capability | Maturity | Commands | Behavioral Evidence | Maximum Licensed Claim | Key Exclusions |
| --- | --- | --- | --- | --- | --- |
| `public_api_search` | `conditional_live` | `search` | `conditional_live_fixture_only` | 可聚合 5 个公开学术源并返回带 source_statuses 的可追溯题录，不保证实时上游全通。 | 不宣称穷尽学科覆盖，遇 source_statuses.error 必须报告缺口; 不替代全文阅读与同行评议 |
| `base_search` | `experimental` | `search` | `conditional_live_fixture_only` | 仅供显式探索性检索，不作为稳定覆盖承诺。 | 默认不进入 api/all 聚合与自动回退; 不承诺实时可用性 |
| `cnki_research` | `conditional_desktop` | `search`, `batch-search`, `read-detail`, `auth-cnki`, `download` | `manual_desktop_canary_required` | 可在合法权限与桌面环境下辅助 CNKI 检索与获取，不做无头或绕墙承诺。 | 绝不绕过付费墙、验证码或机构认证; 不把摘要冒充全文 |
| `oa_doi_download` | `conditional_live` | `download` | `conditional_live_fixture_only` | 仅下载经 %PDF- 魔数验证的合法 OA 文件，失败时如实报错。 | 不下载闭源付费论文; 拒绝把 HTML 落地页冒充 PDF |
| `citation_network` | `conditional_live` | `citations` | `conditional_live_fixture_only` | 返回上游真实前后向引文节点与状态，不承诺全网完整度。 | Semantic Scholar 缺录或限流时不推断完整引文网 |
| `session_analysis` | `stable_offline` | `trends`, `library` | `offline_smoke_verified` | 提供可追溯课题底账、LOD 0 快照与描述统计，不做全学科推论。 | 描述统计不代表因果趋势或学科全貌; 损坏 session 不按空库覆盖 |
| `evidence_scaffolding` | `agent_assisted` | `review`, `write`, `validate`, `topics` | `offline_smoke_verified` | 生成带证据编号与边界标注的综述脚手架与核查底稿，严禁宣称为出版级全自动综述。 | 不做语义蕴含判定（词项重叠 != 语义支撑）; 不把局部库稀疏宣称为真实研究空白 |
| `bibliography` | `stable_offline` | `cite`, `export`, `import`, `zotero` | `offline_smoke_verified` | 提供确定性 GB/T 7714/BibTeX/RIS 格式化、只读 Zotero 导入与离线引用守恒审计。 | 绝不凭记忆补造缺失作者/年份/卷期页码; 绝不写回本机 zotero.sqlite |
| `document_io` | `stable_offline` | `write-docx`, `patch-docx`, `read-paper` | `offline_smoke_verified` | 提供可观测边界的论文切片读取、安全补丁与 PDF 元数据/文本质量诊断。 | 不对无文本层扫描 PDF 做 OCR 或臆测全文; 默认保护 Word 动态引文域不被破坏 |
| `empirical_tables` | `stable_offline` | `data-table` | `offline_and_unit_verified` | 产出确定性三线表、相关/回归与问卷质控基线，不替代专业统计软件终审。 | 严禁捏造原始样本或显著性; 正式 CFA/复杂中介需交 R/Mplus 复核 |
| `peer_review_rebuttal` | `agent_assisted` | `rebuttal` | `offline_smoke_verified` | 提供意见拆解、段落锚点与回复函/补丁脚手架，须由作者审核定稿。 | 不替代作者做出学术回应承诺; 不自动修改原 .docx 稿件 |
| `thesis_format` | `stable_offline` | `format-check`, `format-apply` | `offline_smoke_verified` | 提供基于显式 profile 的格式检查、渲染 PDF 审计与非破坏性脱敏套用。 | 不捏造未提供的高校格式规范; 不宣称未观测视觉维度全部合格 |
| `blind_review` | `agent_assisted` | `review-signals` | `offline_smoke_verified` | 产出可审计的送审就绪度信号与人工复核清单，不做官方录用/答辩预测。 | 绝不冒充官方盲审/答辩结论; 不将规则信号定性为学术不端 |
| `historical_source_citation` | `stable_offline` | `cite-source` | `offline_smoke_verified` | 提供七类人文史料脚注与 GB/T 7714 确定性著录，不自动补造史料元数据。 | 绝不推断用户未提供的版本/卷次/全宗/档号 |
| `academic_polishing` | `agent_assisted` | `polish-signals` | `offline_smoke_verified` | 产出带段落定位的中文学术表达诊断信号，保原意改写须由人/Agent 核对。 | 不提供查重率百分比或降重承诺; 不自动改写破坏作者原意 |
| `journal_preflight` | `stable_offline` | `journal-check` | `offline_smoke_verified` | 提供期刊硬性规范、离线核心/预警刊风险信号与多层 OOXML 匿名防泄自查。 | 不预测期刊录用概率或编辑部隐性偏好; 不经确认不自动删改原稿身份信息 |
| `qualitative_coding` | `agent_assisted` | `qual-code` | `offline_smoke_verified` | 提供可复现、可审计的关键词/正则命中与共现底稿，不做理论饱和结论。 | 不冒充语义开放编码、主题发现或理论饱和 |
| `theory_framework` | `agent_assisted` | `theory-match` | `offline_smoke_verified` | 提供有来源边界的候选理论目录检索与关键词初筛，须回原典核验。 | 不把关键词重叠分当作理论适配度或原创性结论; 内置目录非穷举 |
| `operations` | `stable_offline` | `check`, `clean-cache`, `workflows` | `offline_smoke_verified` | 提供只读环境自检、安全缓存清理与可 dry-run 预定义工作流。 | 连接器存在不等于 live 服务验证通过; check --fix 不擅自装包或改配置 |

## Evidence Boundary Notes

- `offline_smoke_verified` / `offline_and_unit_verified` denote deterministic local verification only; they do not claim cross-family LLM Judge scores unless `measured_snapshot.date` and `model_family` are populated.
- `conditional_live_fixture_only` and `manual_desktop_canary_required` depend on live upstream services or local desktop browser + lawful institutional access.
