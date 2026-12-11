# plan.json 的可复跑接口

运行 examples/make_example.py 可得到一份完整有效的计划。case_id 原样取自 case.json；audience、slide_count、duration_seconds 从实际任务确定。上限型任务可在上限内定稿并记录安排。每页 seconds 为正值，其和等于本次演讲预算。uncertainty、changes 是列表，可为空。脚本从 plan.json 所在目录解析相对路径。

| 对象 | 字段和含义 |
| --- | --- |
| template | path 和 inspect 返回的 sha256。generate 模式从该文件载入母版、版式、主题和画布，去掉范例页后制作新页。fill 模式在给定起始稿副本上填充，各页数量、次序及版式须一致；输入路径仍写在 template。若起始稿与指定模板为不同文件，先核对其母版与版式，按案例决定能否在指定模板重建。 |
| sources | 以自选短 ID 为键，值为实际路径 path 和 sha256。优先提供所有支撑结论的全文和补充材料。 |
| evidence | 以证据 ID 为键。每条写 source、at、label 与 quote。at 从 1 起；可加 through 指最后一页、段或记录。quote 是该位置连续短引，保留符号、量级和单位。label 写可供人查找的章节、图号、表号等。区分当前论文数据、引述的他人结果与示意图。 |
| crop | 原 PDF 单物理页内的 [左,上,右,下]，均按渲染页宽高归一化。可同时给出标题 quote。扫描图无法取字时，改用 visual_observation，记录肉眼看清的标签和值，再加 crop。脚本会明确记录目读状态。 |
| slides | 每页含 layout（[母版索引, 版式索引]，从 0 起）、seconds、title、blocks、notes。用 inspect 的实际编号。标题及带事实的正文都是 claim，即 text 和非空 refs 列表。数值量纲与各自引用核对；有依据的换算或翻译可加 quantity_explanation，写原始值、公式与单位，进入证据表后供人审阅。 |
| 对象位置 | 优先用 slot（模板占位符 idx，包括 0）。已有形状可以用唯一的 shape_name。需要额外框时给 box（英寸的左、上、宽、高）和 placement_reason。位置与尺寸以 inspect 的实际画布为准。 |
| blocks | text 使用 lines（各项均为 claim）；figure 使用 evidence（带 crop 的证据 ID）；table 使用 rows（非空矩形数组，每格为 claim）；template_text 使用 text，仅承载模板的单位名、页脚、日期、页码等。所有类型按 slot / shape_name / box 定位。 |
| 字号与表格 | 省略 pt 时继承模板样式。模板允许时可显式写 pt，表格可用 row_pt 设期望行高。结果页尽量用可讲的短标题和一张关键图或表。表格若在目标模板内挤不下，先选关键列，剩余移备注或附页。 |

PDF 表格可在证据条目加 `cell_box`，采用与 crop 相同的归一化坐标，框住单个原表单元格。用 inspect 的物理页号，在原页渲染图上核对行头和列头。脚本将该框的完整文本与 quote 比较。该核对适用于有文本层的 PDF；扫描表可保留原图并标注目读。

从 CSV 或 TSV 搬运测量值时，在 evidence 条目加 `column` 指定唯一表头，`at` 指实际记录号（表头为第 1 条），`quote` 填完整单元格值。此时会检查具体记录和具体列。同一行其他列也含有这个值时，错列仍会被识别，前提是目标单元格的值不同。单位只在列名出现时，可将表头另作证据并同时引用。

以下为页内要点的接口片段（示例）。

```json
{"kind":"text","slot":1,"lines":[{"text":"Median error fell from 18 ms to 12 ms.","refs":["result"]}]}
```

需要可编辑柱形图或折线图时，block 的 kind 为 chart，type 为 column 或 line，unit 为纵轴单位或指标。categories 指定横轴顺序。每个系列的 points 按相同顺序提供数值及证据 ID。每个 ref 应指向原材料里的单个数值，可带与 unit 相同的单位；PDF 表或 CSV 表可分别使用 cell_box 或 column 锁定单元格。引用明确的 NA、N/A、missing、缺测或破折号时允许 value 为 null。图例、轴、数值和内嵌工作簿可在 PowerPoint 内编辑。需要减少密集折线上的标签时可设 show_values 为 false。

```json
{"kind":"chart","slot":2,"type":"column","unit":"ms","categories":["校准后","校准前"],
 "category_column":"Condition","category_aliases":{"校准后":"After","校准前":"Before"},
 "series":[{"name":"中位误差","value_column":"Median","points":[{"value":12,"ref":"after_cell"},{"value":18,"ref":"before_cell"}]}]}
```

本例原表头为 Condition、Median，记录依次为 Before / 18 和 After / 12。每个数值证据都含真实记录号 at 和列名 column。建稿和局部插图共用同一校验流程。

- 从 CSV/TSV 作图，填 category_column 指向组名表头，每个系列填 value_column 指向测量列表头。点的位置决定展示顺序，点的 ref 决定回查哪一行；组名、测量列和值都须吻合。
- 组名直接上屏时省略 category_aliases。翻译或缩写时写明「展示标签 → 原表标签」，并在交付前复核译名。核验匹配区分大小写，忽略两端空白。
- 旧计划未写 category_column 时，脚本在数值列之外查找包含全部相关组名的列；只有唯一匹配才按该列核验。含重名列、多个可用列、跨表头的转置数据或 PDF 原图时，查看 evidence.json 各图对象的 chart_points。category_check 为 review 的点需要作者对照原件，填清楚列名或记录复核结论；declared 和 inferred 分别对应显式选列和唯一匹配。value_column_matched 标明是否核对了系列与数值列的对应关系。

## 成品与检查

科研材料本身为 PPTX/POTX 时，按原放映页码引用文本、表格或备注。若同页有多组相近数值，在证据条目内填 `"slide_cell":[形状ID,行号,列号]` 并给出该单元格的原文短引，三个数均从 1 起。图像中的读数须另查原论文或从真实导出图中目读；说明引用的是原稿陈述还是已有论文证据。

构建目录含 presentation.pptx 和 evidence.json。后者保存页序、原生版式、备注、每个内容框及表格单元格的位置、主张到原文的引用、源文件哈希、软件版本和变更记录。PDF 证据图以可替换的图片对象嵌入；表格可逐格改值，标题和正文可逐字编辑。

导出生成 presentation.pdf、逐页 previews 和 render.json。render_checked 表示页数、给定区域的文字、逐格数据和图像存在性检查通过。逐页审阅时尤其要看裁图是否正确、同图中组别和误差条如何解释、母版装饰是否盖住文字。若在 PowerPoint 中做了临时改动，应将改动同步到 plan 再编译、导出，保证复跑时能得到对应版本。
