# 脚本接口

脚本标准库运行，无模型密钥。所有子命令均支持 `--help`。`init` 要求新建或空 output，输入工程与 output 不可包含彼此。`case_id` 从 case 原值保留，未知合同原文保存在 input/case.json。stdout 输出结构化命令摘要；退出码 0 成功、2 诚实 partial/需要处理、1 输入错误。

`patch --output O --spec patch.json` 的 JSON：

```json
{
  "file": "main.tex",
  "before": "old exact text",
  "after": "new exact text",
  "reason": "Explain the scientific or syntax basis",
  "evidence": [{"file": "input/task.md", "quote": "actual exact text present in the file", "locator": "line 4"}]
}
```

file 必须是 editable 内相对路径；before 必须恰好出现一次。证据 file 相对 output，须真实存在且 quote 存在。原始材料未复制时先保留到 output/evidence，再引用；证据不是授权，Agent 仍负责判断修改语义。自动写 changes.json，包含前后文本哈希、行号、理由和来源。支持后续多次 patch；脚本不会自行生成内容。

`build --output O --backend latexmk --engine pdflatex` 或 `--backend tectonic [--bundle path] [--allow-network]`。默认 timeout 180 秒，范围 1–600。每次创建新的 builds/attempt-NNN，旧日志不覆盖；失败不复用旧 PDF。顶层 result 在开始新构建时立即退回 partial，防止新失败仍显示旧成功。TeX 构建始终针对 editable。latexmk 自动轮次由日志统计，Tectonic 轮次按实际 chatter 统计（未能提取则 null）。

`finalize --output O [--fields fields.json] [--review review.json]`：fields 必须是对象，将实际原合同字段写入此文件。脚本支持合同为字段映射、字段名列表、包含 fields 列表的对象或 JSON Schema 的常见 type/required/properties/items/enum 约束。复杂 JSON Schema 不作完整认证，出现未支持约束会要求人工检查，不宣称通过。自然语言合同只保留并要求人工核对，不能由脚本“推断正式 schema”。

先不带--review执行finalize取得output/review-template.json，保留完整binding再实际审阅。以下只展示批准字段，不能替代binding或自动填写true：

```json
{
  "science_checked": true,
  "template_checked": true,
  "layout_checked": true,
  "contract_checked": true,
  "requirements_checked": true,
  "notes": "Actual pages/lines checked and findings",
  "sources": [{"output": "editable/main.tex:12", "source": "input/task.md:4", "scope": "equation preserved"}],
  "uncertainty": []
}
```

review 是 Agent 的审阅声明，`audit.json` 明确区分声明与工具证据。仍有任何 uncertainty 或编译/合同错误时返回 partial。无法自动识别合同时，Agent 必须直接检查 result 与原合同，并保持诚实边界。result 中保留 case_id 及原合同所有顶层字段；旁路 audit 存工具诊断与强制事实状态，即使合同使用自定义 status 枚举也不会覆盖工具证据。若无合同，生成 case_id/status/artifacts/sources/changes/uncertainty。

binding覆盖原始输入副本、当前源码、构建、PDF/预览、fields、changes及evidence目录。重新构建或修改任一输入均需重审。原始case/task及复制的input变化会阻断，须重新init。新构建先登记当前轮并保存partial；复制或编译异常不会恢复旧build.json。最终验收JSON错误也不能遗留旧成功。

`validate-package --path submission` 只验证 UTF-8 文本、YAML frontmatter 必需字段、文件数和体积、无符号链接，不等同于平台验收。
