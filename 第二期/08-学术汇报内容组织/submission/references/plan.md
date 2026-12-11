# plan.json 的可复跑接口

运行 examples/make_example.py 可得到一份完整有效的计划。brief.json 使用原始 case_id、听众 audience、可检验的报告目标 goal、实际选定页数 slide_count、总秒数 duration_seconds、场内留给问答等的 reserve_seconds（默认 0）。只在案例明确包含时计入预留。对上限型任务可选上限内的合理目标并说明。focus 是听众关注点到非负整数权重的映射，权重由读过任务的 Agent 指定。可选 pace 的 words_per_min、han_chars_per_min 是报告人试读语速或明确标出的估计值。

stages 按讲述顺序排列，每项含 role、required 布尔值和 options。必选阶段挑一张卡，可选阶段最多挑一张。一个必须共存的前提和结果应放在两个必选阶段，或并为一张卡。每张卡有全局唯一 id、claim、refs、concerns、min_seconds 和 why。refs 是支撑这句主张的证据 ID；concerns 是此候选最直接回答的已声明关注点；why 写这项内容对报告决策的作用。min_seconds 包括看图、转场所需的最低时间。脚本在总页数、必选阶段和最低用时约束下最大化所覆盖关注点的权重之和（按页相加）。同权优先选择最低用时较短的可行组，再按输入遍历顺序决定。剩余时间按各页最低时间比例分配并取整。检查重复论点，勿用重复标签堆权重。指定死的页序用每阶段一个必选项，指定死的逐页时长可使 min_seconds 之和等于主讲预算。

plan.json 与 brief 的 case_id 相同。slides 依入选顺序写，每页的 id 对应卡片。spoken 为带 text 和 refs 的讲稿，transition 是实际要说的过渡句，pause_seconds 可记录演示或读图用时。运行后 notes 自动含讲稿、过渡、该页追问和原文定位。qa 顶层数组每项用 page_id 指向被追问的主讲页，about 指向该页实际呈现的证据，answer 为带 refs 的回答，另填 question 和 status（supported、limited 或 unknown）。后两者需在 missing 写清缺少哪个实验、比较或条件。答问可引用另一页或只用于备答的原文。原始证据 ID 在 plan.evidence 中统一定义。uncertainty、changes 是列表，可为空。脚本从 plan.json 所在目录解析相对路径。

| 对象 | 字段和含义 |
| --- | --- |
| template | path 和 inspect 返回的 sha256。generate 模式从该文件载入母版、版式、主题和画布，去掉范例页后制作新页。fill 模式在给定起始稿副本上填充，各页数量、次序及版式须一致；输入路径仍写在 template。若起始稿与指定模板为不同文件，先核对其母版与版式，按案例决定能否在指定模板重建。 |
| sources | 以自选短 ID 为键，值为实际路径 path 和 sha256。优先提供所有支撑结论的全文和补充材料。 |
| evidence | 以证据 ID 为键。每条写 source、at、label 与 quote。at 从 1 起；可加 through 指最后一页、段或记录。quote 是该位置连续短引，保留符号、量级和单位。label 写可供人查找的章节、图号、表号等。区分当前论文数据、引述的他人结果与示意图。 |
| crop | 原 PDF 单物理页内的 [左,上,右,下]，均按渲染页宽高归一化。可同时给出标题 quote。扫描图无法取字时，改用 visual_observation，记录肉眼看清的标签和值，再加 crop。脚本会明确记录目读状态。 |
| slides | 每页含 id、layout（[母版索引, 版式索引]，从 0 起）、title、blocks、spoken、transition。用 inspect 的实际编号。标题及带事实的正文都是 claim，即 text 和非空 refs 列表。数值量纲与各自引用核对。有依据的换算或翻译可加 quantity_explanation，写原始值、公式与单位，进入证据表后供人审阅。 |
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
{"kind":"chart","slot":2,"type":"column","unit":"ms","categories":["Before","After"],
 "series":[{"name":"Median error","points":[{"value":18,"ref":"before_cell"},{"value":12,"ref":"after_cell"}]}]}
```

## 由原表生成比较句

遇到「两个值都存在，但对应组别容易交换」的比较，在 plan.comparisons 中定义一次行列，再在标题、正文 lines、表格单元格、spoken 或 qa.answer 中写 `{"comparison":"error_gap"}`。该对象可带 slot 等版式属性。构建器会将原始单元格、精确十进制差值（第二个值减第一个）、单位和指标引用写入 evidence.json。百分数之差用百分点表示。案例选材卡可用定性表述并引用 error_gap；qa.about 可指向正文实际使用的 error_gap。别在其他位置手抄这个比较句。

以下为假设的 PDF 表接口。table_box 归一化到物理页，包住对应行名、列名和数值。metric_ref 指向 plan.evidence 里实际包含指标与单位的同页表头或表注。表头重复时，将区域收窄到目标列组。rows 和 columns 必须固定一维、在另一维按比较顺序给出两个原样标签。支持标签在左、表头在上且每格只有一个数的文本 PDF 表。复核时对照原表检查多层标题、不同实验条件和单位。

```json
{"comparisons":{"error_gap":{"source":"paper","at":2,"table_box":[0.10,0.22,0.88,0.55],
 "rows":["Trial A"],"columns":["Control","Method"],"metric_ref":"caption",
 "metric":"Error","unit":"%","lang":"zh"}}}
```

CSV/TSV 版本将 at 与 table_box 换为 row_key（含唯一行名的表头），metric_ref 可引用表头记录。列的单位需与原文一致；缺失值、重复标签、查无对应格会报告错误。保留扫描图、置信区间或正负误差的原表示意时，沿用 figure/crop 和原文说明。普通自由文本仍需复核组别和比较方向。已绑定 comparison 的对象如同时提供 text，须与生成比较句完全相同。命令输出的 plan.json 可再次编译并从原文件重新取数。

## 成品与检查

构建目录含 presentation.pptx 和 evidence.json。后者保存页序、原生版式、备注、每个内容框及表格单元格的位置、主张到原文的引用、源文件哈希、软件版本和变更记录。PDF 证据图以可替换的图片对象嵌入；表格可逐格改值，标题和正文可逐字编辑。

导出生成 presentation.pdf、逐页 previews 和 render.json。render_checked 表示页数、给定区域的文字、逐格数据和图像存在性检查通过。逐页审阅时尤其要看裁图是否正确、同图中组别和误差条如何解释、母版装饰是否盖住文字。若在 PowerPoint 中做了临时改动，应将改动同步到 plan 再编译、导出，保证复跑时能得到对应版本。
