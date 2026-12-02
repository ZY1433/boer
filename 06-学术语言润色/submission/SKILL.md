---
name: academic-polish-guard
description: Polish academic Chinese or English with minimal edits, glossary consistency, sentence-level explanations and protected scientific facts. Use for manuscript proofreading or academic language revision; do not rewrite content during ordinary factual Q&A.
---

# Academic polish guard

交付完整可编辑润色稿和逐句修改记录。重点解决润色时数字、引用、术语和限定强度漂移；不替作者补实验、改结论或发明引文。语言判断由当前宿主 Agent 完成，脚本提供可复核的机械检查，不调用外部模型/API。

## 读取真实任务

读取 `/input/case.json`、实际 `task.md` 和材料文件；先检查 `environment/resources.yaml` 所声明的环境。以原始材料而非文件名/领域标签为依据。保留 `case_id` 和全部 `output_contract` 字段，实际写作要求优先于默认风格。选择受众、体裁、语言、英/美拼写、编辑强度、指定处理章节；未给定时采用最小语法修正，不猜期刊格式。缺材料、互相冲突的术语、无法辨认的公式应记录并交付 honest partial，不能猜。

工作文件置 `/app/work`，产物置 `/app/output`。此 Skill 安装路径为 `/skills/weekly-skill`，下列命令中的脚本以该路径调用。运行依赖 Python 3.11+ 标准库；若镜像提供 uv 可用 `uv run --no-project python`，否则直接 `python`。

## 准备可追溯原稿

纯文本、Markdown、LaTeX 保留原字符和换行；不预先格式化。PDF/Office 则使用实际环境可用的解析器提取到工作区，核对正文、公式与图表，并记录原文件/页码到提取文本的映射；解析不可用时报告缺失，不把二进制当文本。实际正文若在 case JSON 中，按任务指定字段提取；不要把任务指令一起当稿件润色。

读取 [接口与约束](references/interface.md)，按材料整理 `glossary.json` 和需要逐字保留的 `protected-literals.json`。术语依据用户词表或材料内定义；没有定义时提出候选和不确定性。不要自动扩展有歧义缩写。

```bash
python /skills/weekly-skill/scripts/polish_guard.py prepare --case /input/case.json --source /app/work/manuscript.md --source-id original-file-and-section --glossary /app/work/glossary.json --work /app/work/polish
```

输出 bundle 包含准确字符偏移、行号、原文 hash、分句、保护项和术语回扫结果。正文术语问题在 `term_findings`；代码、公式、引用或链接目标中的命中在 `skipped_term_findings`，保留它们的原样和定位，不把它们当正文遗漏。检查分句；缩写、标题、表格可能形成非标准句段，按完整上下文回读。不要修改 bundle 的句段/偏移或原文；如需要更换原稿，重新 prepare。

先将空 proposal 执行 finalize 到 `/app/output`，保存明确 partial 的原稿及审计结果，避免耗尽 900 秒/64 请求预算后没有产物。退出码 2 表示 partial，不是程序崩溃。

## 最小编辑与逐句复核

阅读 [文体与审校](references/style-and-review.md)。逐段从原文生成候选，每个非空句段必须在 proposal 的 reviews 中出现。不要仅改发现问题的句子：未改的也要记录 `reviewed: true`、`category: unchanged` 及理由。同一原文同时存在两种解释时保留原句，列出需作者确认之处。

每条修订含完整原文、完整改文、类型与具体理由。保留句段首尾空白/换行、Markdown 标题/列表/表格/强调标记、LaTeX 结构、数字/单位、比较符、脚注/引用、图表指向；同一行内拆句可以放在同一 replacement 中，但不能跨句段搬动引文或删除使相邻句子分隔的空白。语法正确并不意味着论断等价：回读主体、对象、数值绑定、条件、比较对象、量词、否定范围、因果/相关和限定强度，并填 `meaning_preserved`、`meaning_note`。

v0.2.0 对已知的比较方向、文字界限、否定、结论强度与因果类别设置不可由解释覆盖的检查：`p < 0.05 → p > 0.05`、`at least → at most`、`may → will`、删除 `not`、`associated with → caused` 必须保留原文并报告 partial，不能用“只是风格修改”放行。同类别措辞（如 `might → may`、`at least → no less than`）可以通过已实现的类别检查，但仍需真实语义回读。敏感词表面形式变化另填 `sensitive_change_explanation`，它只解释同类别修改，不能作为绕过检查的授权。已知类别之外的科学语义没有自动证明。

只用词表驱动的明确概念映射统一术语。全稿回扫正文剩余别名，检查缩写首次定义、大小写和连字符。不可变结构中的别名由脚本跳过并记录，不能为了消除告警去改代码变量或引用键。词表自身冲突需先根据来源解决，不让脚本任意选一个。重跑时核对之前的 uncertainty：已经确实解决的词表告警可以删除旧解释，仍未解决的材料/语义问题继续保留。目标涉及中英对照时保留源句及译句，逐句检查；脚本无法验证跨语言语义，必须声明此边界。

## 生成与复核产物

```bash
python /skills/weekly-skill/scripts/polish_guard.py finalize --bundle /app/work/polish/bundle.json --proposal /app/work/polish/proposal.json --contract-values /app/work/contract-values.json --output /app/output
```

`contract-values.json` 由 Agent 依据原始 output_contract 填写实际额外字段；无额外字段时省略参数。不要复制字段描述当结果。脚本不允许覆盖自己的审计/状态字段；如正式 contract 与脚本字段类型冲突，保留脚本产物为 sidecar，再依据实际 contract 写最终 result.json，并附真实审计和未决项，不能谎报通过。脚本只支持文档说明中的 schema 子集，其余约束由 Agent 逐条检查。

检查 `polished.md`、`changes.md`、`result.json`，读取全部 uncertainty 和被拒绝候选。发现保护项误报时保留原稿并解释；如任务确实要求改变数据/引用，这已超出本 Skill 的“语言润色”自动范围，由任务明示的来源和人工核验处理。不要绕过检查偷改最终稿。

必须回读最终完整稿，特别检查同句数值与对象绑定、同数量词/否定词被挪位、新增论断和复杂宏。脚本通过只表示所实现的机械约束通过，`meaning_note` 是 Agent 声明，不是数学证明或人工认证。提交前核对 result 的 case_id、原 contract 所有字段、真实 status、sources、uncertainty、修改记录；保留正式缺失项。若输出 Office/幻灯片/图示，按平台要求同时生成真实 PDF/PNG 预览。

运行失败返回 failed；部分段落未审、术语未统一、保护检查拒绝、未知 contract 字段缺值则 partial。不要编造正式案例结果、白板、模型质量分数或运行轨迹。正式测试由平台运行；仅提交本目录 Skill 及资源，不含开发测试的答案或产物。
