# 06 · 学术语言润色

已实现可安装的 `academic-polish-guard` Skill（v0.2.0）：宿主 Agent 完成最小语言编辑，Python 工具生成全文与逐句审计，保护科研数字、单位、比较关系、引用、公式和明确词表。

源码仓库：[ZY1433/boer](https://github.com/ZY1433/boer)。本项目位于 `06-学术语言润色/`；平台安装材料仅为 `submission/`。实际验证结果与能力边界见 [验证摘要](验证摘要.md)。

## 审阅入口

- `submission/SKILL.md`：正式 Skill 入口，只有 `submission/` 属于待打包内容。
- `开源调研与选型.md`：LanguageTool 与 textlint 的官方来源、具体社区反馈、许可证和匹配度对比。
- `submission/scripts/polish_guard.py`：标准库 prepare/finalize 工具。
- `submission/references/interface.md`：完整输入、proposal、result、异常与契约适配说明。
- `submission/references/style-and-review.md`：体裁选择、限定强度、数值绑定、双语审校规则。
- `examples/`：自编的演示材料与可运行示例，明确不是正式测试案例。
- `tests/`：行为回归验证。

## 本地使用

在本项目目录中运行，需要 Python 3.11+ 和 uv（或直接用 `python` 替代 uv 前缀）。工具无第三方依赖，运行不会联网。

```powershell
uv --no-cache run --offline --no-project python -B examples/run_example.py
uv --no-cache run --offline --no-project python -B -m unittest discover -s tests -v
```

示例的 `run_example.py` 用人工编写的确定性修订演示接口，**不是自动通用润色引擎，也不是模型效果评测**。运行后可审阅 `.test-output/example/output/polished.md`、`changes.md` 和 `result.json`；`.test-output/example/work/proposal.json` 展示真实完整接口。示例输出：

> The results suggest that the treatment may reduce the response by 5 mg [1]. The machine-learning model was evaluated on 20 samples.
>
> 结果表明该方法可能改善预测性能。

真实任务先读取材料，再执行以下命令；根据 bundle 全部非空句段写 proposal，不能用演示程序替代语言审阅：

```powershell
python -B submission/scripts/polish_guard.py prepare --case examples/case.json --source examples/manuscript.md --glossary examples/glossary.json --work .test-output/manual/work
# 宿主 Agent 阅读 bundle.json，填写同目录 proposal.json。
python -B submission/scripts/polish_guard.py finalize --bundle .test-output/manual/work/bundle.json --proposal .test-output/manual/work/proposal.json --output .test-output/manual/output
```

空 proposal 会生成原文并返回 partial（退出码 2）；补齐审阅后重新运行。0 表示完成或 prepare 成功，1 表示输入/运行失败。所有待确认项见 result.uncertainty。如果出现系统写目录权限错误，选择自己有写权限的目录；无需修改源稿。

## 平台交付

将 `submission/` **内的文件**放至 `/app/submission/`；评测平台将其安装在 `/skills/weekly-skill`。Skill 指令读取 `/input/case.json`、task.md 和真实材料，工作区为 `/app/work`，最终产物为 `/app/output`，并保留原 output_contract 字段和 case_id。提交包不包括此 README、题面归档、研究记录、测试、examples 或本地输出。

代码和说明独立编写，没有复制 LanguageTool/textlint 代码，没有将二者列为实际依赖；调研结论及上游许可见研究文档。后续维护应先运行行为测试，再调整词表/保护规则，保留版本号及接口兼容性。

## 需求与实现对应

| 题面要求 | 本次实现 | 验证方式 |
|---|---|---|
| 完整改稿＋逐句解释 | polished.md 与 changes.md；全部句段都有审计行 | 示例、覆盖率测试、未审句 partial |
| 数字/单位/引用/公式保真 | 每句保护项有序比对；拒绝修订保留原文 | mg/kg、浓度分母、单位指数、引文移位、数值交换回归 |
| 比较关系与已知论断强度 | 统计比较符及语义类别序列；通用解释不能覆盖拒绝 | 上下界翻转、否定删除、may→will、关联→因果回归 |
| 稿件基本结构 | 标题/列表/表格/强调标记、脚注、句段边界 | 标记/管道/句尾空白/终止标点丢失回归 |
| 术语全稿一致性 | 作者词表、冲突/循环拒绝、全稿剩余别名回扫 | 中文别名、英文词边界、剩余词条测试 |
| 结构内词表命中 | 代码/公式/引用/链接目标保留并单列跳过证据 | 正文NN→neural network而代码变量NN保持不变 |
| 事实来源和版本 | SHA-256、源文件标识、行号、Unicode偏移、完整原文/改文 | 陈旧hash、篡改偏移、原文不匹配拒绝 |
| 异常诚实可恢复 | partial/failed，保留未确认项，先存原文草稿 | 缺失文件、乱码、空输入、超长输入、日文提醒 |
| Harbor运行约定 | 标准库、自包含Skill；contract保留并检查支持子集 | 嵌套类型、额外required字段、禁止覆盖审计 |
| 语义与文体 | 宿主 Agent 逐句声明审阅，文体规则与敏感词变化说明 | 限定词/否定改动阻断；语义质量仍需正式案例验证 |

## 验证记录与边界

2026-12-02 实际验证：

- `uv --no-cache run --offline --no-project python -B -X utf8 -m unittest discover -s tests -v`：60 项通过，包含原33项和本轮27项回归。
- 示例实际生成 `status: completed`，包含全文、逐句记录、来源和术语回扫结果。
- 官方 `skill-creator/scripts/quick_validate.py`：`Skill is valid!`。Windows 上使用 `python -X utf8` 读取中文；通过 uv 临时提供 PyYAML，PyYAML 不属于 Skill 运行依赖。
- `submission/` 为 5 个 UTF-8 文本文件（含公开源码链接），无符号链接，满足 <=50 文件、每文件 <=500KB、总大小 <=2MB；精确字节数与 SHA-256 可用 `python -B tests/check_package.py` 对当前文件重新取得。

本轮先用原版复现了统计符号/文字界限漏检、敏感词可由泛化解释放行、Markdown结构变化漏检，以及代码内词表告警误报，再新增保护。修订后“might→may”“at least→no less than”“<=→≤”、中文赘余删除、正常标题文字修改仍能通过。失败候选会记录在 changes/result 中，最终稿保留原文。`skipped_term_findings` 记录不可改结构中的词表命中；已解决的旧人工 uncertainty 注释由审阅者确认后清理，不自动删除作者担忧。这些都是定点工程回归，不代表隐藏案例效果或总体语义准确率。

本地只有公开题面和资源名称，未获得平台的三个固定案例、白板或 official DeepSeek Harness 运行结果，未声称任何正式得分/增益。语言质量由宿主 Agent 负责；脚本通过不证明语义等价。已知类别检查只覆盖代码列出的常见中英文表达，未知同义词、数字不变但对象交换、复杂否定范围、任意单位、复杂 LaTeX 宏和跨语言表达需要回读；保守检查也可能拒绝部分等价修订。基础Markdown检查不是完整CommonMark解析器。400,000 字符以上按章节分批并由 Agent 保留合并来源。PDF/Office 的提取与预览依赖平台真实工具，不在本轻量包内伪造解析器。output_contract 的完整 JSON Schema 约束需 Agent 复核，脚本仅检查接口文档列出的子集。
