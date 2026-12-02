# 脚本接口与算法边界

`scripts/manage.py --case CASE_JSON --job JOB_JSON --output EMPTY_DIRECTORY [--online]`

退出码：0=complete（所声明适配任务没有未决项），2=partial（产物已写，需审阅），1=failed。输出目录必须为空，避免旧结果污染。不覆盖输入。Python >=3.10，零第三方运行依赖。路径相对 job.json 所在目录；case 是原始平台输入，不需要改写。

```json
{
  "manuscript_path": "manuscript.md",
  "library_path": "library.json",
  "target_style": "basic-numeric",
  "numeric_map": {"4": "smith2024"},
  "numeric_citations": [{"start": 15, "marker": "[4]"}],
  "insertions": [{"anchor": "A unique exact sentence.", "reference_ids": ["smith2024"]}],
  "evidence": [{
    "reference_id": "smith2024",
    "claim": "A unique exact sentence.",
    "source_path": "source.txt",
    "locator": "page 4, Results, paragraph 2",
    "quote": "An exact excerpt present in source.txt.",
    "assessment": "supports",
    "rationale": "Explain population, quantity and direction match."
  }],
  "require_online_verification": false,
  "online_limit": 20,
  "contract_bindings": {"editable_output": "main_result", "source_map": "citation_mapping"}
}
```

这些均为接口示意，不是正式案例。必填仅 manuscript_path、library_path；其他按真实任务填写。case 必须有 case_id，缺失会 partial。contract_bindings 值只能引用实际结果字段；脚本不凭字段名猜科学结果。需要命名规范时加入 csl_path（具体本地文件）并将 target_style 写为所要求版本。online_limit 默认20、上限50；每次请求最多8秒，不自动重试。在线只发 DOI 到公共 Crossref，不上传稿件。

## 支持范围

- 文献库：CSL-JSON 列表，或 `{"references":[...]}`；BibTeX 支持花括号条目、数字/花括号/双引号字面量字段、嵌套花括号；RIS 支持 TY/ER、常见标签与缩进续行。BibTeX 宏、拼接、preamble、comment、损坏条目会拒绝并说明，先用环境已有解析器转换。未知 TeX 命令和未转换的局部保护组保留原始字段并标记 `unconverted_tex_requires_review`，不能作为已经转换好的普通 CSL 文本。不可据此宣称完整 BibLaTeX/EndNote/CNKI 支持。
- 每条必须有唯一字符串 id，匹配 `[\w:.+/-]+`。CSL 作者为对象列表，`family`、`given` 或 `literal`。身份比较保留 family/given/literal/suffix/particle 的字段边界，因此 Li, Na 和 Lin, A 不等同；缩写差异保守留待审阅。
- 正文支持 `[@id]`、`[@id1; @id2]`，全篇扫描（含 Markdown 表注和附录）。有界 Markdown 扫描器保护围栏代码（含缩进与未闭合围栏）、缩进代码、多反引号代码、HTML 注释、链接/URL 和转义标记。它不是完整 CommonMark AST；复杂列表嵌套/混合 HTML 应由 Agent 或已有解析器审阅。裸 `@id`、`[-@id]`、页码/前后缀、脚注、带可选参数 LaTeX cite 及作者年等语法须先适配；发现时保持原文并 partial。
- 数字引文只有 numeric_citations 中位置与文本均匹配才替换。偏移单位为 Python Unicode 字符数，不是 UTF-8 byte 或 UTF-16；改动正文后必须重算。数值数组默认原样保留，不能只靠 `[1,2]` 的外观推断引文。
- evidence 的 source_path 必须是实际读取的 UTF-8 .txt/.md；PDF 需由实际工具提取，记录 PDF 页码与原 PDF hash 在外围来源表。quote 在文件存在只是可定位性证据；reference_id 与源文件身份/科学支持仍由 Agent 审查。
- 插入 anchor 必须非空、唯一且不与受保护区域相交，每个 reference_id 具有 quote_located + supports 证据。引用默认放在完整句锚之后；需要句内/标点前/上标时由任务格式适配并保留 diff。已有引用的 claim 要匹配引文前同一段的完整句尾文本；段内软换行按空白折叠比较，空行分段不会跨段匹配。

## 去重和格式

自动合并条件：规范 DOI 相同且规范题名相同、类型/作者/年份无冲突；或规范题名+完整作者列表+年份相同，类型兼容且无不同 DOI。规范化仅 Unicode NFKC、大小写、空白和有限装饰标点，以及 DOI URL 前缀；保留比较符、正负号、比值斜线与小数点，不将 `<5`/`>5`、`-1`/`+1` 当成同题，不推断译名同义。相同 DOI 但身份冲突保留；同题异 DOI 也保留。缺 DOI 时不能据泛标题单独合并。字段填补和冲突写日志，原始库快照保存未合并值。

BibTeX 导出将 CSL 文本视为字面量，转义 `% & _ { } # $`、反斜杠等符号；标题增加整字段大小写保护；机构作者使用独立保护括号，内部 `and` 不再拆作者。已导入且未改动的真实 TeX 字段保留原始表示，未知标记另行报告，不静默删除。RIS 每个 AU 只解析为一个作者；本工具用尾逗号表示机构作者（跨工具约定可能不同，应核对接收工具），未标机构时不凭名称猜测。连续页码导出 SP/EP；SN 按号码形态及文献类型区分 ISBN/ISSN；两种交换格式均保留已映射摘要和标识符。

CSL-JSON 是无损审计主格式，外部 BibTeX/RIS 是常用字段的交换格式；未知字段/原 RIS/BibTeX 字段保留在 library.json._import。CSL 驱动的成稿由 Pandoc 生成，基础数字版顺序与引擎版排序可能不同；最终按指定样式选择成稿，不能混用两份编号。

## 输出

- result.json：case_id、status、原始 output_contract、main_result、sources、uncertainty、changes、citation_mapping、metadata_verification、evidence、counts、limitations；合同额外字段原名保留，无法生成则 null + 未完成记录。
- manuscript-keyed.md：稳定 ID 中间稿，也是重跑输入；manuscript.md：基础数字稿与同步文末表；bibliography.md：仅被引列表；library.json / library-csl.json / library.bib / library.ris：完整规范库，未引用记录仍保留。
- citation-map.json、evidence.json、verification.json、merge-log.json、changes.diff、input-snapshot/。输入与来源有 SHA-256。脚本无创建提交或自动上传行为。
- 若设置 CSL 且成功：manuscript-styled.md、renderer.json，包含真实子进程命令与返回码。

`complete` 仅表示适配后的声明范围内无脚本未决项，不表示来源真实性、语义支持或所有外部标准经独立专家证明。Agent 仍需对照实际任务验收，并按实际合同类型修正最终 JSON。
