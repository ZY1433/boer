# 工作账本格式（内部辅助格式，不是平台输入规范）

`init`、`index`先消费实际案例和源文件。Agent读完后创建ledger。所有路径与source_id取自index.json；重新运行index必须重查已有账本。

```json
{
  "title": "Methods and experiments",
  "language": "en",
  "reviewed": true,
  "requested_status": "partial",
  "evidence": [
    {"id": "E1", "source_id": "S1", "line_start": 1, "line_end": 1, "quote": "seed = 7"}
  ],
  "sections": [
    {"category": "settings", "heading": "Experimental settings", "paragraphs": [
      {"text": "The supplied configuration sets the random seed to 7.", "evidence": ["E1"]}
    ]}
  ],
  "parameters": [
    {"name": "seed", "value": 7, "unit": "not applicable", "target": "model-A", "phase": "train", "run_id": "run-A", "evidence": ["E1"]}
  ],
  "uncertainty": ["The run log is missing; actual execution has not been verified."],
  "changes": [{"action": "create", "reason": "No previous draft was supplied."}],
  "not_applicable": {}
}
```

示例只演示结构，不是可提交答案。正式账本使用实际原文，quote必须是该行范围内的精确子串。source哈希在compose/check时复核，不能用变更后的源文件冒充先前版本。参数值需出现在对应证据中，Decimal保留大整数和科学计数法；单位/对象/阶段仍由Agent核验。

正文段落同样检查数字，包括紧邻汉字的数字。推导在对应paragraph下写calculations，例如 `[{"operation":"subtract","operands":[64,32],"value":32}]`。两操作数必须出现在该段引用的证据中；支持add/subtract/multiply/divide，结果必须等于精确运算，不执行任意表达式。循环小数的近似、复杂统计或未支持公式需另供可追溯的计算材料并核验，否则保持partial；单位转换和科学解释不是该机械检查能证明的内容。

category只能是steps/settings/parameters/data/controls/reproducibility。所有类别要有段落或not_applicable理由，否则自动partial。每个事实段落至少一条证据；无证据的待确认项放uncertainty，不当作科学事实。reviewed必须为布尔值，仅表示台账语义核对；最终完成还需要--review绑定实际成稿。requested_status=completed仍会被缺口/冲突/合同未完成降级。

可选presentation：`{"title":false,"headings":false,"citations":"none","audit_appendix":false}`生成纯段落；默认保留标题/小标题/脚注，审计附录默认独立于正文。证据始终在evidence-locations.md/provenance.json，参数在parameters.md，问题在questions.json。可选edit：`{"start_byte":10,"end_byte":50}`配合--previous，仅替换原稿UTF-8字节区间，前后BOM/CRLF/汉字字节不变；不得把字符索引当字节索引，边界不能切断UTF-8字符。

首轮compose生成review-template.json。真实审阅后复制为review.json，保留完整binding，填写reviewer、reason并确认semantic_verified/task_verified，再用完全相同参数追加--review重跑compose。binding绑定稿件、参数表、台账、合同映射、全部来源、case/task与原稿；输入或正文变动都必须重新审阅。不得把旧批准字段自动带入新模板。

contract-values.json是平台要求字段到实际值的映射，保留嵌套结构。例如平台要求 `deliverables` 为数组时填入真实文件记录；工具不预设该字段的形状。case_id、status必须与实际状态一致，禁止通过映射覆盖。含高级JSON Schema或自然语言约束时，Agent要手动检查原始合同并如实标记未验证范围。
