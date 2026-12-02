# 契约与人工审阅接口

`run_case.py run` 识别 JSON Schema（含 `properties`、`required`、`additionalProperties` 等）、`schema` 包装、字段名列表、含 name/key/field 的描述列表、`fields` / `required_fields` 包装及字段描述字典。保留原契约到 `contract-check.json`。未识别形式报错，需 Agent 根据实际题面转换，不能删掉它。外部 `$ref` 不联网解析；先将授权本地 schema 展开。

脚本只填语义明确的常见字段，未知字段保留空值。最终嵌套字段用 JSON Pointer 映射，支持 `~0`、`~1` 和源数组索引。例如下面都是**示例**，并非预设正式契约：

```json
{
  "/parsed_sections": "/documents/0/pages/0/blocks",
  "/audit/evidence": "/sources"
}
```

上述目标在 `result.json`；右侧从 `run.json` 读取。多份文档或多页时，先由 Agent 按任务组装所需结构到 values.json，不能用第一份/第一页掩盖其余。values 是最终字段值对象，递归合并会保留原有嵌套字段。case_id 始终恢复为输入值。解析不会把 `answer` 自动填成全文；需要问答时必须由 Agent 根据证据作答。

审阅记录示例：

```json
{
  "reviewed_pages": ["d001-p0001", "d001-p0002"],
  "task_checked": true,
  "notes": [
    {"page": "d001-p0001", "evidence": "d001-p0001-b0003", "check": "预览确认左栏到底后进入右栏"}
  ],
  "uncertainty_assessment": [
    {"page": "d001-p0002", "reason": "OCR transcription requires visual review", "finding": "已逐行对照预览；不确定符号保留在结果说明"}
  ]
}
```

只有实际看过预览才能填写 reviewed_pages。成功退出表示 schema 校验、空值检查、审阅记录检查通过，不证明审阅的科学正确性；不应利用填一个标志绕过真实审阅。若仍存在无法辨认内容，最终 status 应由 values 明确为 `partial`；不要将 assessment 本身当作已解决的证据。

```bash
python -B <skill-dir>/scripts/run_case.py finalize --case /input/case.json --output /app/output --values /app/work/values.json --field-map /app/work/field-map.json --review /app/work/review.json
```

严格 `additionalProperties:false` 时不会塞入未声明的默认元数据，完整状态和来源仍保留在 `run.json`；如果契约不允许 Harbor 必需的 `case_id`，保留 case_id 并报告契约冲突，不能静默删去。JSON Schema 枚举如使用中文状态，由 Agent 显式填写合法且真实的状态；校验器不会猜测状态词。

表格 `grid` 是原始检测行列，`cells` 给出已检测的非空几何格及跨度。`None` 格可能来自合并跨度，不能补造值。正文仍保留表格文字，因此生成最终全文时按 bbox 去重并在修改记录说明；图表/公式只做结构登记，不赋予科学解释。

`run` 退出码 0 表示已生成可审阅结果，仍为 partial；1 表示失败。`finalize` 退出码 0 为完成，2 为待修复/部分完成。每次 finalize 保留此前 result.before-finalize-N.json；重跑解析请使用新输出目录以免覆盖先前记录。
