# 参考文献与引用管理

当前版本 **0.1.1**，实现可供 Agent 调用的 `reference-ledger` Skill。交付入口为 [submission/SKILL.md](submission/SKILL.md)，只将 `submission/` 内容复制到平台 `/app/submission/`；研究、测试、示例留在外围，避免把示例当成正式答案。公开仓库为 [ZY1433/boer](https://github.com/ZY1433/boer)，Skill 包内的 `GITHUB_URL.txt` 提供同一链接。

先读 [开源调研与方案](开源调研与方案.md)：比较 Zotero 与 JabRef，包含许可证、官方能力、社区具体反馈、修复版本及匹配度。实现采用独立 Python 标准库流水线，未复制两项目代码。

## 本轮效果与修复

初版的 23 项测试覆盖基本流程，但不足以证明交换格式和边界输入保真。针对实际复现的问题，本轮补充 16 项回归，当前 **39 项全部通过**：

- BibTeX 机构作者保留独立括号，不再按机构名中的 `and` 拆分；CSL 字面标题中的 `% & _ { }` 等不再被 TeX 解析吞掉，并保留大小写。用真实 Pandoc 独立回读确认。
- RIS 每个 AU 是一个作者，补齐连续页码 SP/EP、ISBN/ISSN、摘要；BibTeX 同样保留已映射的标识符与摘要。
- 姓名按 family/given/literal 等结构比较；科学题名保留 `< > + - /` 和小数点，避免误合并不同作者或不同科学命题。
- 代码、链接、URL、转义文本不改写；数学比较式不会被当成 HTML。段内跨行 claim 能关联证据，裸 `@id`、`[-@id]`、带页码/脚注等尚不支持的输入显式 partial。
- 未能转换的 TeX 作者/字段保留原始 BibTeX 表示并标记需审阅，避免把重音姓名导出成转义垃圾或宣称 CSL 转换完整。

独立主控另外冻结旧版本，对同一组探针及 APA 7、GB/T 7714—2015 实际 CSL 样式做前后验证，见 [公开验证摘要](验证摘要.md)。这是有范围的合成输入验证；正式平台案例、任意论文的语义支持与全部标准细节尚未验证。实现子智能体未读取或改写独立 `evaluation/` 材料，该目录已忽略，避免以后误随源码提交。

## 本地运行

需要 Python >=3.10；推荐 uv。进入本目录后运行：

```powershell
$env:UV_CACHE_DIR = Join-Path (Get-Location) '.uv-cache'
uv run --no-project python -X utf8 -B submission/scripts/manage.py --case examples/case.json --job examples/job.json --output work/example-new
```

输出目录必须不存在或为空；重跑时换目录。示例为合成接口材料，不是正式案例、论文事实或白板。

输入接口见 [references/interface.md](submission/references/interface.md)。脚本接受原始 case.json 加独立 job.json，路径相对 job。平台字段不可预先猜定：Skill 先读真实 case/task/material，再制作适配输入，最终逐项完成原始 output_contract。

输出包含可编辑 Markdown 稿、同步 CSL-JSON/BibTeX/RIS 库、引文映射、合并依据、来源 SHA-256、原输入快照与 diff。示例输出见 [示意输出](examples/示意输出.md)；实际运行保存在 `work/`，不进入 Skill 包。

## 已实现的题面要求

| 要求 | 实现与可审阅证据 |
|---|---|
| 引用插入与定位 | 唯一句锚 + 原文摘录存在检查 + Agent 支持关系判断；无证据拒绝插入 |
| 编号与交叉引用 | 稳定引用 ID、全文首次出现顺序、同条复引同号；数字引用需精确位置，数组不误替换 |
| 文献去重 | 规范 DOI/题名/作者/年份联合判定；不同 given name、异题同 DOI、不同版本保留 |
| 字段补齐与冲突 | 从已确认重复记录补缺，字段冲突留日志；远程元数据不自动覆盖原值 |
| 格式转换 | CSL-JSON、常用字面量 BibTeX、RIS；Pandoc + 指定 CSL 输出命名规范样式 |
| 来源与一致性 | 引文到记录、原句到摘录、记录到来源文件/hash；可选 Crossref 有界核验，404/网络错误/离线分开 |
| 异常与合同 | complete/partial/failed、case_id、原始合同保留，未知合同字段 null 并列出缺口 |
| Skill 运行约定 | 自包含纯文本包，脚本仅标准库，资源/安装/路径/异常说明齐全 |

## 验证

```powershell
uv run --no-project python -X utf8 -B -m unittest discover -s tests -v
uv run --no-project python -X utf8 -B scripts/check_submission.py
```

Skill 另通过 frontmatter 校验，校验工具不属于运行依赖。测试中 Crossref 错误场景使用 mock，未声称真实网络验证通过；本目录单元套件实际调用 Pandoc 做引擎渲染与 BibTeX 独立回读，使用安装包自带 CSL。具体 APA/GB/T 有限抽查由主控独立执行，不能外推为完整标准认证。详见 [公开验证摘要](验证摘要.md)。

## 适用边界

- 直接支持 UTF-8 Markdown/text。Office/PDF/CNKI/复杂 BibLaTeX 须由 Skill 用实际已有工具适配并审计；本机未验证 Office 引用字段保真或 PDF 预览，不声称已经支持。
- 题名不同且无共同标识符的模糊、跨语言重复，以及预印本与正式版关系，由 Agent 对照材料判断；未依据原文确认不自动合并。
- 脚本检查 quote 在真实文件中存在，科学语义支持来自 Agent 的具名判断与依据，尚未由独立领域专家证明。Crossref 成功也不等于原文支持论断。
- 未传具体 CSL 时只生成基础数字审阅格式，不能声称 APA/GB/T 合规。已对指定 APA/GB/T 样式做有限合成输入抽查；真实文献和任意文献类型仍需核对。正式三案例、白板与 DeepSeek Harness 未由平台提供，未编造正式成绩或收益。
- 支持的 output_contract 字段形态不等于任意 JSON Schema 校验器。Agent 必须确认实际字段语义和类型；无法完成则保持 partial。

本地代码与资料只写入本项目，未读取其他编号项目的实现。交付入口与使用边界以上述说明为准。
