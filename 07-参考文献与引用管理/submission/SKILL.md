---
name: reference-ledger
description: 整理科研稿件的引用与参考文献，执行可解释去重、引用位置核对、编号同步、格式转换与证据审计；用于有实际稿件和文献库的引用管理任务。
---

# Reference Ledger

围绕实际材料整理引用。先保留可编辑产物与来源链，再完善格式和人工确认项。脚本负责可重复的机械操作，Agent 负责身份歧义、论断支持关系和最终输出合同。

## 平台入口

1. 读取 `/input/case.json`、实际 `task.md`、`environment/resources.yaml`（若提供）和任务引用的真实文件。资源路径相对资源清单目录解析。不要把标签或文件名当成文献内容。记录 `case_id`、全部 `output_contract` 字段、指定格式、原始文件及限制。正式案例不内置于本 Skill。
2. 在 `/app/work` 建独立工作目录；保留输入只读快照。按 [接口与字段](references/interface.md) 写 `job.json`，不要假定平台 case 与脚本 job 同构。用 UTF-8 Markdown 正文和 CSL-JSON/RIS/BibTeX 文献库作为中间输入。
3. 先运行本 Skill 所在路径的 `scripts/manage.py`，产出到 `/app/output`（要求空目录；重试先用新的 work 子目录，审阅后更新最终文件）。缺材料时也写含 case_id、原始合同字段、status 和缺口的 result.json，不能只返回聊天说明。
4. 脚本路径通常为 `/skills/weekly-skill/scripts/manage.py`，不能依赖作者机器路径。Python 3.10+ 标准库即可；若 uv 可用可 `uv run --no-project python ...`。不安装本地未声明依赖。

```bash
python /skills/weekly-skill/scripts/manage.py --case /input/case.json --job /app/work/job.json --output /app/output
```

## 任务判断与引用流程

- 识别任务要求的动作和范围：正文、图表注、附录都要检查。保留原始文末表作为快照，提交脚本的正文中分离旧文末表，避免附加第二份。保留提取映射与实际旧表。未获授权不得删除未引用文献；脚本保留库内记录，并列出 uncited_ids。
- 现有编号须从原文文末列表逐项映射到稳定文献 ID。只给 `numeric_map` 不足以自动替换；每个确认的数字引文还须记录原文 Unicode 字符偏移及原标记到 `numeric_citations`。数组、统计数字、链接及代码不是引用。作者—年份、裸 `@id`、`[-@id]`、上标、脚注、LaTeX 和带页码引用先由实际解析工具/Agent 建立明确映射并留 diff，不能删掉 locator。无法可靠适配则保留原文，标 partial。跨行正文按完整段落核对证据，不将软换行当作论断结束。
- 给每条可疑论断定位到句子。需要新插引文时以唯一原句作 anchor，对每篇所引文献读取实际原文，记录 source_path、locator、quote、assessment、rationale。只在 `supports` 且摘录真实存在时脚本插入。摘要只能支持摘要包含的结论；数量、范围、因果措辞、研究对象必须一致。题名相似、DOI 可解析、领域相近都不能替代支持证据。
- 所有既有引用也要填写 evidence；`contradicts`、`insufficient`、`unassessed` 与文件缺失分开。脚本仅核对摘录存在，Agent 的 supports 是可审阅判断，不是自动语义证明。对多句一引、表格/附录逐条保留范围说明；复杂情况不能靠同段共现宣称已核验。
- 阅读 `merge-log.json` 和 uncertainty。仅强身份依据相容时自动归并；同 DOI 的不同章节、不同 given name、不同年份、不同类型不自动合并。姓名保持字段边界，题名中的数学比较/正负号等有意义符号不能作为装饰标点删除。预印本与正式版、中文译名/英文原题可建立版本关系，未核实前保持独立。合并字段冲突必须检查。没有标识符且题名不同的模糊/跨语言重复由 Agent 使用原文判断，脚本不穷举大库候选。
- 来源核验默认离线。若允许联网且任务需要，可加 `--online` 对 Crossref 做有界 DOI 元数据查询；元数据返回、404、服务失败分别记录，404 不证明伪造（可能属于其他 DOI 注册机构）。核对作者、年份、卷期页与版本，脚本仅自动比较 DOI 和题名；不可自动用远程记录覆盖输入。

## 规范格式与编辑文件

脚本基础数字格式为审阅版本。若指定 APA/GB/T/期刊规范，使用实际匹配版本的 CSL 文件，设置 `csl_path` 和 `target_style`；Pandoc citeproc 会产生 `manuscript-styled.md`。记录 CSL 来源、版本/hash，检查中英文作者、排序、a/b 消歧、标点、页码、DOI。缺引擎/样式返回 partial，不能把基础格式称为符合某标准。交换格式须核对机构作者、特殊符号题名、ISBN/ISSN、摘要和 SP/EP；导入真实 TeX 后出现 `unconverted_tex_requires_review` 时先用实际解析器转换，不能将原始命令当普通正文悄悄交付。

若要求 DOCX、PDF、LaTeX 或保留 Word 引文字段，先检查平台现有软件，选实际支持的转换流程，保留结构和原始引用定位；不要直接 ZIP 改写 Office。Office 成品须实际生成并渲染 PDF/PNG 预览后检查。若做不到，交付可编辑中间稿并明确未满足格式/字段保真；不能虚构预览。本工具直接支持 Markdown/text，所有特殊格式转换均由 Agent 实际执行和审计。

## 验收与返回

1. 核对每个正文标记到唯一规范记录；引用顺序连续；图表注/附录覆盖；未知 ID 不得静默丢失。重新整理应从 `manuscript-keyed.md` 与 `library.json` 开始，保持编号稳定。
2. 检查 `citation-map.json`、`evidence.json`、`verification.json`、`merge-log.json`、`changes.diff` 与原始快照。结果必须能回溯到具体输入，修改需可解释；未知扩展字段保留在 JSON/快照中，BibTeX/RIS 只导出映射字段。
3. 脚本会保留 output_contract 并为未知字段输出 null；Agent 必须按实际合同完成值和类型，必要时用 `contract_bindings` 映射已有产物，额外字段需要真实生成。不能仅字段存在就宣称合同通过。原始合同 schema、字段描述对象、字段名列表都需逐项核对。未完成/不可判断写 partial，运行失败写 failed；不以默认 complete 覆盖未解决项。
4. 最终产物在 `/app/output`，含 `result.json` 与实际可编辑稿、同步库、修改/证据记录。报告实际测试和剩余限制，不捏造平台分数、原生 traces、基线、模型版本或执行时长。64 请求/900秒预算内尽早保存部分结果，剩余预算用于最有价值的核验。
