---
name: source-value-chart
description: Create or revise editable scientific charts from actual tables or original SVG. Verify visible ticks, values, error bars, sample sizes, legends and journal layout. Export SVG, PNG and PDF with traceable revisions.
---

# 科研数据图表生成与编辑

## 先核对工单与原件

先读 `/input/case.json`、实际 `task.md`、材料清单和原文件。提取初稿与修订稿、图型、面板顺序、命名、尺寸、字体、分辨率、颜色和需要保留的图层。以本次 `output_contract` 和实际安装工具为准。案例编号、语言和文件名沿用原工单。先保存带来源和缺口的部分结果，后续逐步更新 `/app/output/result.json`。

从实际表头或论文页核对单位、实体名称、数据版本、误差与区间含义、n、显著性和缺测说明。原材料矛盾时记录两处定位与选择依据。需要换算时写明倍率并保留转换脚本。不要凭变量名猜统计量、补显著性或连通缺失观测。

## 表格生成与按要求修订

在 `/app/work` 写实际表的 spec。CSV、TSV、XLSX 长表支持柱形、折线、散点、热图和组合图。以下命令使用平台安装目录，路径按工单调整。

```sh
S=/skills/weekly-skill
python "$S/scripts/chart.py" /app/work/spec.json --input /input --out /app/output/v1 --audit
```

```json
{"style":{"size_mm":[145,90],"font_pt":9,"dpi":300,"png_mode":"RGB"},"panels":[{"source":"measurements.csv","kind":"line","x":"time_s","y":"response_mV","series":"batch","error":"sd_mV","error_meaning":"±1 SD","xlabel":"Time (s)","ylabel":"Response (mV)"}]}
```

这是合成示例。实际字段与含义应来自本次材料。源表乱序时，按工单给每个分类面板写 `x_order`，用 `series_order` 统一图例与组内顺序。不要改写原表行号。用 `units` 声明原始单位，非对称区间用 `lower`、`upper` 原始端点，逐点标记用 `label`，样本量来源列用 `n`，按需设置 `show_n`。各面板单独声明 `error_meaning`。实际字段、单双栏示例、双向查表和数据更正见[接口说明](references/interface.md)。

**期刊样式返修**保留初稿，复制配方，仅改变必要的 `style`、`legend_loc`、`rotation` 等。`style.series_colors` 以原表系列名为键，同时改图例、点线和柱形。第二次命令增加 `--previous /app/output/v1` 并使用新输出目录。要求修正原表时，用 `--changes` 和 `--before-input` 逐格验证指定差异。不要用样式覆盖数据变更。

**原始 SVG 返修**从提供的图稿编辑。先按唯一 ID、原值、新值、工单定位写补丁，用 `ids` 关联同系列和图例，再执行以下命令。外部图缺少来源映射时，逐项对照原表和未改图层，记录人工检查范围。

```sh
python "$S/scripts/edit_svg.py" /input/original.svg /app/work/edit.json --out /app/output/revised --dpi 300
```

若工单限定改图区域，先量出允许范围。只许改画布左半边时给上面命令加 `--allow-region 0 0 0.5 1`。查看 `visual_change`，确认修改可见且未波及其他面板。若无可见变化，核对被覆盖的样式、共享定义和引用关系。

宽表、JSON、PDF 或正文数据需要转换时保留可重跑脚本，以及派生行到原文件哈希、工作表单元格、JSON Pointer 或页表行列的索引。Office、位图、箱线图等按[扩展与复核](references/review.md)操作，保留实际图型、原始源文件和专用绘图脚本。

## 检查并交付

1. 看命令摘要和 `checks.json` 的 `warnings`、`layout.issues`、`recovery`、`pdf`、`replay`。按图元 ID 查原值，例如 `python "$S/scripts/provenance.py" /app/output/v1 --id p1-row3`。抽查首尾、极值、负号、缺口、刻度量级与误差端点，比较图例、颜色、分类和系列顺序。几何重放通过仍需核对字段选择和科学含义。
2. 打开实际 PNG、PDF 预览。按成图尺寸检查字体、截断、遮挡、显著性、图例与数据间距。若 PDF 未实测，用可用的渲染器打开并记录。修复后重导到新目录。分别记录科学实体、空间关系、数据编码、图例标注、可编辑源和导出格式的证据或不适用理由。
3. 按原契约写 `/app/work/final.json`。包含真实 case_id、主结果、交付路径、来源定位、修改记录、状态与不确定性。每套生成稿或编辑稿各给一个 `--artifact` 目录，其他文件逐个列出。以下示例只交一套。

```sh
python "$S/scripts/result.py" /app/work/final.json --artifact v1
```

普通契约检查顶层字段，JSON Schema 检查嵌套类型和字段。脚本会核查 `files`、`output_files`、`artifacts` 中常见的交付路径，其他结构请显式列出 `--artifact`。材料缺失、解释存疑和工具失败分别注明，保留可打开的部分交付物，不把未核查项写成通过。
