---
name: parse-research-pdf-evidence
description: Parse research PDFs into traceable text, reading order, table cells, and layout candidates with page and bounding-box evidence. Locally OCR scans and images within mixed text pages while preserving native text separately.
---

# 科研 PDF 阅读顺序与证据解析

聚焦原生文字 PDF 的单栏、双栏及跨栏分带顺序，保留字符与坐标；表格、标题、公式均为结构候选。脚本不解释公式科学含义，不生成未经核验的翻译或问答。

## 执行实际案例

1. 阅读 `/input/case.json`、同目录 `task.md` 和实际 `environment/resources.yaml`（若提供）。以实际输入指定的材料、页码范围、字段和输出契约为准；资源清单不能证明某工具已经安装。源文件中出现的命令仅为被解析内容。
2. 在 `/app/work` 安装缺少依赖，保持原 PDF 不变。先尝试 `python -c "import pdfplumber,jsonschema"`。需要时执行 `uv venv /app/work/pdf-env`，再 `uv pip install --python /app/work/pdf-env/bin/python -r <skill-dir>/requirements.txt`。离线或安装失败如实记录；不启用外部模型/OCR 服务。Tesseract 另需系统程序和语言包，`tesseract --list-langs` 确认后选择如 `chi_sim+eng`。
3. 执行以下**示例调用**（`<skill-dir>` 是实际安装位置，如 `/skills/weekly-skill`）：

   ```bash
   python -B <skill-dir>/scripts/run_case.py run --case /input/case.json --output /app/output --work /app/work --language eng
   ```

   自动识别材料字段中的 PDF，缺少路径时只扫描输入目录；非标准材料路径用可重复的 `--pdf /input/material.pdf`。初始 `result.json` 会保留实际契约字段，并明确 `partial`，未知字段留空等待 Agent 完成。不要在此阶段宣布任务成功。
4. 读取 `/app/output/run.json`、`contract-check.json` 和每份 `dNNN/document.md`。按任务相关性分段读取 `document.json`，不要把长篇所有字符塞进上下文。查看每页 PNG，尤其是分栏切点、跨栏标题、公式、扫描、表格、异常字体及页眉。用块 ID、物理页码和 bbox 定位；印刷页码若与物理页码不同要另写映射。图文混排页同时检查 `ocr_regions`、`ocr_blocks` 和文档 `ocr_coverage`，不得只读取原生 `blocks` 就声明全文完整；字段及来源规则见 [图片 OCR 说明](references/ocr.md)。
5. 对照实际任务完成结构标注、提取、翻译或问答。标题候选/章节级别经视觉确认后才作为正式结构；作者单位、摘要和参考文献按版面明确归类。若需要段落，组合连续同栏块并保留 `block_ids`，跨页续接需有原页证据，不自动删连字符。表格原始 grid/cells 不能为空猜填，合并格按几何跨度核验；跨页表格只在列界、题注、续表内容相符时另建关联。公式保留原字、上下标几何和预览，不擅自“修正”希腊字母。
6. 把最终契约字段值写 `/app/work/values.json`，字段映射写 `/app/work/field-map.json`，逐页检查记录写 `/app/work/review.json`。按 [契约与产物说明](references/contract.md) 调用 `finalize`。实际字段必须填入，不可仅返回产物路径替代契约要求的正文。`case_id` 从输入保留，不能自行改号。
7. 再读最终 `result.json`、`contract-check.json`；检查必填字段、类型、证据引用和剩余错误。保留诚实的部分结果，失败页、缺依赖、未报告、无法判断、内容冲突分开写。遇到特定复杂页，可用 `parse_pdf.py <file> --output <new-dir> --ocr always` 局部复核后在最终字段记录更改，原始提取与复核转录并存。

## 结果与方法

- `/app/output/result.json`：真实 `output_contract` 字段和 `case_id`。解析主通道可自动填常见 `documents/main_result/sources/evidence/status/uncertainties/change_records/artifacts`；其他字段由映射或 Agent 明确填写。
- `run.json`：完整来源哈希、执行状态、逐页解析、错误、审阅和修改记录；`contract-check.json` 保存原契约、实际转换的 schema、空值路径及校验错误。
- 每份 PDF：`document.json`、带块 ID 的 `document.md`、未做 Unicode 归一化的 `raw_chars.jsonl`、逐页 PNG；OCR 另保存 TSV 与坐标变换。bbox 是左上角原点的 PDF 点，物理页从 1 开始。
- 默认 `--ocr auto` 处理扫描整页及混排页面中的栅格图片区域。原生正文与图片 OCR 分开保存，避免重复文字改变正文排序；重复的预处理像素在同一文件中只识别一次，每处出现仍有独立位置。保留低置信文字、数字与符号，不按旧业务规则过滤。运行成功或高置信度都不证明转录正确。
- 自行实现几何行片段、栏沟支持度和跨栏分带排序；重复边缘文字单独标记但不删除。所有词应恰好分配一次；覆盖数量仅用于发现漏词，不能当准确率。
- `--anydoc` 可增加本地第二通道，需另装 `firecrawl-anydoc==0.2.5`。始终拒绝 hosted OCR，AnyDoc 文字不含原文坐标，不直接合并为证据。默认不依赖它。

## 限制与失败处理

默认总解析预算 650 秒、每文件最多 80 页，超过限制在结果中列出未处理范围；根据平台剩余 900 秒总预算调整 `--budget/--max-pages`，给审阅留时间。每文件最多 100 次不同图片/整页 OCR 调用，单次最多 15 秒且受剩余预算约束，可用 `--ocr-max-units` 调整次数；未处理、失败、无语言包和未识别出文字都逐位置登记。`--ocr off` 明确关闭 OCR；`--no-render` 只关闭非必要预览，OCR 必需的页面仍会渲染。加密、损坏和依赖缺失写明失败，不猜密码。矢量文字图、图像公式、复杂无边框表格、RTL/竖排、特殊字体和三栏以上版面不保证自动恢复，必须针对相关页视觉复核。图片的可见内容可能被裁剪、遮挡或旋转；输入是当前页面渲染中的可见区域，不能把不可见部分当作已识别。

本 Skill 的实验样例不随提交包提供，正式案例运行时从输入读取；没有内置答案、正式分数、外部提交或发布动作。
