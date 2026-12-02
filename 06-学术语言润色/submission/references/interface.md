# 接口与约束

脚本：`scripts/polish_guard.py`。Python >=3.11，无第三方依赖、网络请求、个人配置。版本 0.2.0。UTF-8/UTF-8 BOM 输入，输出 UTF-8 无 BOM，保留原文 CRLF/LF；哈希针对解码后原文 UTF-8 字节。偏移是 Python Unicode code point，零基、右端不含，不能当成 JavaScript UTF-16 偏移。

`prepare --case PATH --source PATH --work DIR [--source-id LABEL] [--glossary PATH] [--protected-literals PATH]` 读取实际文件。case 至少含非空语义的 case_id（字符串或整数）；正文上限 400,000 字符。超过时按章节分批，Agent 保留总稿偏移/来源并最终合并逐章产物；不得截断假装完整。glossary 格式：

```json
[{"canonical":"machine-learning model","aliases":["machine learning model"],"definition":"仅适用于此文定义的预测模型","source":"材料段落1"}]
```

别名大小写敏感，英文按词边界匹配，中文按字面子串匹配。同一词归属不同 canonical 会失败（包括循环）；多义术语应先缩小词条范围，不能配置全局替换。definitions/sources 保留给 Agent 审核，脚本不证明定义正确。protected-literals 是非空字符串列表，例如 `["pH", "AUC", "CO2"]`，用于补充脚本内置保护。

prepare 输出 `bundle.json`、空 `proposal.json`、原稿 `draft.md`、partial `result.json`。工作区的 result 不是最终提交目录；需执行 finalize 生成最终文件。

proposal 例（原文尾部空白也必须完整复制）：

```json
{
  "source_sha256": "复制bundle中的hash",
  "reviews": [{
    "id": "s00001",
    "original": "The results suggests an association. ",
    "replacement": "The results suggest an association. ",
    "category": "grammar",
    "reason": "复数主语 results 使用 suggest。",
    "reviewed": true,
    "meaning_preserved": true,
    "meaning_note": "仅修正主谓一致，主张仍为相关而非因果。"
  }],
  "uncertainty": []
}
```

类型：grammar / terminology / register / clarity / punctuation / translation / unchanged。敏感标记表面形式变化还需 `sensitive_change_explanation`，但已知语义类别变化不允许解释覆盖。脚本比较类别的有序序列：已知可能性、肯定性、否定、显著性、关联/因果、上下界、量词与条件。may/might 属于同一可能性类；at least/no less than 属于同一下界类；删除否定、may→will、关联→因果、at least→at most 会拒绝，不论解释内容。类别相同不代表语义已经证明；同句数值对象绑定、否定范围仍要回读。词表未覆盖的领域术语、任务材料冲突写 uncertainty，不编造解释。

finalize 读取 hash、原句、id，拒绝陈旧/重复/未知句段。逐句比较保护项有序序列；拒绝的修订保留原文并记录候选。全稿并行写 `polished.md`、`changes.md`、`result.json`。返回码：0 completed / prepare成功，2 partial，1 failed。失败可能留下上次运行的可编辑文件，因此 result 为 failed 时不能继续使用旧稿作为本次结果，改用新的输出目录重跑。

保护覆盖：阿拉伯数字（含中文紧邻数字）和常见单位、统计比较符、数字型引用/Pandoc引用/Markdown脚注、含年份括号引文、常见 LaTeX cite/ref/label、常见数学环境/数学定界符、代码、链接目标/URL/DOI、常见图表指向、用户补充的字面串。比较符保持方向与包含性，允许 `<=`/`≤`、`>=`/`≥`、`!=`/`≠` 的对应写法。基础结构检查保留每行标题/列表/引用块标记、表格管道数、强调符、句段首尾空白和换行；标题文字与表格正文仍可修正。

代码/公式/引用/链接目标中命中的词表别名不会计入 `remaining_term_findings`，而是进入 `skipped_term_findings`，附原始保护片段、命中偏移和跳过理由。prepare 中偏移相对 source；finalize 的两类术语偏移相对最终完整 polished 文本。原文位置的事实来源仍由 facts_and_sources 提供。跳过项是保留不可变内容，不产生 partial；proposal.uncertainty 中旧的人工注释不会自动删除，重跑前由审阅者确认是否已解决。

文字界限还覆盖 lower/less/fewer than、higher/greater/more than，以及后接数值的 below/under、above/over；同方向同包含性的措辞可互换，未接数值的 described below 不当作数量界限。not lower than 与 at least 同类，not higher than 与 at most 同类。

这些规则是保守启发式，不是完整 CommonMark 解析器或语义等价证明；复杂嵌套宏、任意单位、无年份姓名引用、文字数字、未知因果同义词、统计解释、同句对象绑定仍需 Agent 审查。列出的词类只覆盖常见中英文表达，可能拒绝部分等价改写；遇到误报保留原文并列待确认，不用通用解释绕过。普通跨语改写可能因语序/标记变化被拒绝，此时交付对照候选并明确 partial。

result 追加来源 hash、所有句段修改记录、原文保护项位置、术语表、剩余术语问题、覆盖率及不确定性。`status=completed` 代表输入范围内已逐段声明审阅且实现的检查通过，不代表人工审稿、正式评测或语义证明。

output_contract 支持字段字符串列表、`[{"name":"field","type":"string"}]`、`{"fields":[...]}`、字段描述映射、或 JSON Schema 的 properties/required。保留原 contract 原样；字段缺值置 null 并 partial。类型、enum、嵌套 required/properties/items 可检查；oneOf/$ref/format/additionalProperties 等不由脚本执行，Agent 必须复核。额外的实际结果字段用 `--contract-values` 提供 JSON object，不可覆盖 case_id/status/sources/change_records 等已有核心字段。附件字段写真实产物位置；绝不将格式说明当值。
