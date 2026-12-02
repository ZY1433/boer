# 文件接口与动态输出契约

## 工作文件

- `state.json`：只读原文账本与原 output_contract，不手改 id/source_hash。
- `glossary.json`：数组，例 `[ {"source":"confidence interval","target":"置信区间","case_sensitive":false,"note":"本文统计语境","provenance":"paper.pdf p.2"} ]`。可传 `--glossary glossary.csv`，UTF-8 CSV 必须含 source,target；两个阶段必须指定同一文件，语言筛选由 Agent 先完成。
- `packet.json` / `batch-001.json`：原文、protected_source、保护映射、上下文、fingerprint。长段不自动截断；超长段应依语义重新建立可溯源分段。
- `review.json`：`scope` 非空；核验覆盖后设 `layout_verified:true`；`resolved_issues` 中每项 `issue_index` 是 state.issues 的零基下标，`evidence` 写实际核对依据；`changes` 是实际变更数组。不能仅删除 issues 来消警。

## 翻译文件（结构示例，值须取自真实 packet）

```json
{
  "fingerprint":"从 packet.json 原样复制",
  "translations":[{
    "id":"当前段落 id",
    "source_hash":"当前段落 source_hash",
    "target":"带原样保护标记的实际译文",
    "basis":"指出原句中的关键关系及译法依据",
    "review":{
      "negation":"verified", "conditions":"verified", "causality":"verified",
      "referents":"verified", "numbers_units":"verified", "formula_citations":"verified", "coverage":"verified"
    },
    "sentence_alignment":[{"source_quote":"完整原句","target_quote":"回填标记之后的完整译句"}],
    "uncertainty":[]
  }]
}
```

不要把所有 review 默认填 verified；先实际核对。只含公式/标识符或已是目标语的段落可附 `unchanged_reason`，枚举 `formula_only`、`identifier_only`、`already_target_language`；仍需来源与复核。不使用“与原文完全相同”代替正常段落翻译。

## 输出

`audit.json` 总是保存规范数据：case_id、status、bilingual、glossary、sources、uncertainty、changes、qa、scope、artifacts、原 output_contract、contract_validation。`qa.coverage_of_extracted_segments` 只衡量提取账本，绝非全文语义准确率。状态 success、partial、unable_to_determine，运行失败记录 failed。段落状态 translated、needs_review、needs_repair、untranslated。

`result.json` 按原契约构建：同名字段取规范数据，其他字段可嵌套映射；未映射的原字段写 null 并列出未完成路径。case_id、status、bilingual、sources、uncertainty、qa 等规范数据及其子字段始终以本次实际运行为准，`--contract-values` 或映射不能覆盖它们，也不能借额外字段改报成功或抹去证据。映射须逐字段指定，不接受空字符串根路径替换整份结果。严格契约禁止额外键时，审计元数据放 audit.json；不要添加未经契约允许的字段。状态降级后重新校验实际写出的结果，校验错误记录对应最终文件。

例如实际契约是：

```json
{"type":"object","properties":{"case_id":{"type":"string"},"translation_result":{"type":"object","properties":{"paragraphs":{"type":"array"}},"required":["paragraphs"]},"evidence":{"type":"array"},"run_status":{"type":"string"}},"required":["case_id","translation_result","evidence","run_status"]}
```

创建 `contract-map.json`（键和值为 JSON Pointer）：

```json
{"/translation_result/paragraphs":"/bilingual","/evidence":"/sources","/run_status":"/status"}
```

并运行：

```bash
python -B scripts/translate.py assemble --translation /app/work/literature-translation/translations-001.json --contract-map /app/work/literature-translation/contract-map.json
```

需要额外成果（如逐句修改建议）时先实际生成，再以 `--contract-values` 提供原字段名称和值，不能通过填空字符串/空数组假装完成。自定义字段的枚举若为中文，可根据 audit 的真实状态填符合枚举的值；不可把 partial 映成成功。同名规范字段不能靠补充值改写，若与契约枚举不兼容，应保留真实状态并报告契约待修复，而非伪造通过。

脚本原生识别 JSON Schema、`{"fields":["field"]}`、`{"fields":[{"name":"field","type":"array"}]}`、`{"required_fields":["field"]}` 及 `{"field":"描述"}`。遇到其他约定，应读清真实结构，再用 `prepare --contract-schema /app/work/normalized-schema.json` 显式转换；原 case.output_contract 仍原样保留，转换依据写 changes。类型、required、enum、const、嵌套布尔 schema、对象、数组元素和范围均实际检查；布尔值与数值在枚举中不同，NaN/Infinity 或溢出的数值不会被当成有效 JSON。不支持的高级关键字会产生待复核错误。
