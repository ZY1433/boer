---
name: source-value-chart
description: Generate and revise publication figures from scientific source tables or existing artwork. Preserve editable SVG, exact field and record provenance, verified data geometry, and rendered PNG/PDF.
---

# 科研数据图表生成与编辑

## 读本次工单

在 Harbor 中先读 `/input/case.json`、实际的 `task.md`、材料清单及原文件。辨别本次要新制的图、要在原件上修改的图、每个版本的文件名和验收条件。若有 `environment/resources.yaml`，以实际安装的工具为准。脚本相对本 Skill 根目录，平台默认 `S=/skills/weekly-skill`。

核对工作表、表头、原单位、系列、样本量、误差定义、显著性说明及所需面板顺序。原论文或 PDF 中的图表应回看对应页和图注。记录版本、页/表/单元格和原始字段。单位换算写出倍率。对于部分缺测保留工作副本和排除记录；折线在缺测区间断开。数值、误差含义和科学实体名称须有材料依据。存在冲突时列出两处原文定位和采用依据。

先在 `/app/work` 写可重放配置和一份符合原 `output_contract` 的部分结果，记录已读材料、缺口和待做事项。将其保存到 `/app/output/result.json`，完成一项后更新。按任务的原语言和文件名交付。平台给出 900 秒，每次先跑通主图与导出，再检查和返修。

## 从数据生成图稿

对 CSV、TSV、XLSX 的柱形、折线、散点、热图和多面板图，按 [接口与示例](references/interface.md) 将实际字段写入 spec。在评测中运行：

```sh
python "$S/scripts/chart.py" /app/work/spec.json --input /input --out /app/output/v1
```

输出包括可编辑文字与矢量图元、按行索引的 `mapping.json`、原配置和实际导出检查。逐面板核对数量、极值、符号、单位和图例的颜色。折线沿表内顺序连接，两点之间的连接须符合采样顺序。显著性和样本量只展示工单要求且来源明确的值，必要时用本次的脚本补充图注。

JSON、宽表、PDF 表或正文中的数值先按实际结构读取。若需转换，在工作区生成长表，保留每个派生行到原文件哈希、JSON Pointer、工作表单元格或页/表/行/列的交叉索引。交付转换脚本、交叉索引并将其链接到图元映射。箱线或其他原生脚本未支持的图型，使用实际材料编写并保留专用绘图脚本，读取 [扩展图型与复核](references/review.md)。不要把工单改成示例图型。

## 从原件编辑

已有分层 SVG 的简单样式或文字修订，按接口生成带原值和来源的补丁，然后运行：

```sh
python "$S/scripts/edit_svg.py" /input/original.svg /app/work/edit.json --out /app/output/revised
```

源表配方的期刊样式修订，复制 spec 并修改样式，在新目录运行同一画图命令并加 `--previous /app/output/v1`。命令核对源文件哈希及每行数据编码。工单同时要求初稿和修订稿时交付两套文件。已有原图时从给定原图修改，保留无关图层、ID、样式和版本。若需改数值，更新有依据的数据及对应几何和图例，逐项记录改动。外部依赖的 SVG、Office 或仅有位图的工单按复核指南处理。

## 检查和交付

生成稿可在相同字体和软件环境下执行 `python /app/output/v1/replay/audit_chart.py /app/output/v1 --input /input --report /app/output/replay-check.json`。命令重读原表并独立重绘，逐字节比对 SVG，同时核对原行映射和导出哈希。指定路径按工单调整。局部编辑的 SVG 使用补丁和原件复查。

打开实际 PNG，核对标签遮挡、缺字、图例、显著性、文字大小、面板顺序。查看 PDF 页尺寸、字体和渲染页。逐项确认科学实体、空间关系、数据编码、图例标注、可编辑源、导出格式，附简短证据或不适用理由。记录 PNG 实测像素、DPI、颜色模式，期刊另有要求时实测相应指标。自动检查只覆盖 checks.json 中列出的项目。

在 `/app/work/final.json` 按原契约的字段名、嵌套结构、类型写入真实 case_id、主结果、文件相对路径、输入来源、处理状态、修改记录及不确定性。脚本检查普通契约的顶层字段；对于带 properties 的 JSON Schema，用 jsonschema 验证嵌套字段与类型。为每个交付文件补充 `--artifact`，脚本检查文件存在性并比对绘图检查记录中的哈希。科学含义仍需逐项核对。以下为示例命令。

```sh
python "$S/scripts/result.py" /app/work/final.json --artifact v1/figure.svg --artifact v1/figure.png --artifact v1/figure.pdf --artifact v1/mapping.json
```

若材料缺失，给出文件/字段名和受影响的结果。若科学判断有歧义，注明证据范围与待确认项。若工具失败，保留可打开的部分交付物并记录具体失败步骤。只有完成原工单、实际渲染复核及完整契约后才报告完成。
