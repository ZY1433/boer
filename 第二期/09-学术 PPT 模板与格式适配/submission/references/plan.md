# plan.json 的可复跑接口

运行 examples/make_example.py 可得到一份完整有效的计划。case_id 原样取自 case.json；audience、slide_count、duration_seconds 从实际任务确定。上限型任务可在上限内定稿并记录安排。每页 seconds 为正值，其和等于本次演讲预算。uncertainty、changes 是列表，可为空。脚本从 plan.json 所在目录解析相对路径。

| 对象 | 字段和含义 |
| --- | --- |
| template | path 和 inspect 返回的 sha256。generate 模式从该文件载入母版、版式、主题和画布，去掉范例页后制作新页。fill 模式直接填充模板已有页，各页数量、次序及版式须一致。独立起始稿用 starting_deck 指定。 |
| sources | 以自选短 ID 为键，值为实际路径 path 和 sha256。优先提供所有支撑结论的全文和补充材料。 |
| evidence | 以证据 ID 为键。每条写 source、at、label 与 quote。at 从 1 起；可加 through 指最后一页、段或记录。quote 是该位置连续短引，保留符号、量级和单位。label 写可供人查找的章节、图号、表号等。区分当前论文数据、引述的他人结果与示意图。 |
| crop | 原 PDF 单物理页内的 [左,上,右,下]，均按渲染页宽高归一化。可同时给出标题 quote。扫描图无法取字时，改用 visual_observation，记录肉眼看清的标签和值，再加 crop。脚本会明确记录目读状态。 |
| slides | 每页含 layout（[母版索引, 版式索引]，从 0 起）、seconds、title、blocks、notes。用 inspect 的实际编号。标题及带事实的正文都是 claim，即 text 和非空 refs 列表。有换算时加 quantity_explanation，写原始值、公式与单位。程序只接受引文支持的数值和可复算的换算。 |
| 对象位置 | 优先用 slot（模板占位符 idx，包括 0）。已有形状可以用唯一的 shape_name。需要额外框时给 box（英寸的左、上、宽、高）和 placement_reason。位置与尺寸以 inspect 的实际画布为准。 |
| blocks | text 使用 lines（各项均为 claim），figure 使用 evidence（带 crop 的证据 ID），table 使用 rows（非空矩形数组，每格为 claim），native 使用 origin 与 refs 移植原稿对象（见下节），template_text 使用 text 填充模板单位名、页脚、日期等。所有类型按 slot / shape_name / box 定位。 |
| 字号与表格 | 省略 pt 时继承模板样式。模板允许时可显式写 pt，表格可用 row_pt 设期望行高。结果页尽量用可讲的短标题和一张关键图或表。表格若在目标模板内挤不下，先选关键列，剩余移备注或附页。 |

PDF 表格可在证据条目加 `cell_box`，采用与 crop 相同的归一化坐标，框住单个原表单元格。用 inspect 的物理页号，在原页渲染图上核对行头和列头。脚本将该框的完整文本与 quote 比较。该核对适用于有文本层的 PDF；扫描表可保留原图并标注目读。

可编辑表格将第一行和第一列作为表头和组名。翻译表头时在相应的表头 claim 写 `source_label`，如 `{"text":"对照组","source_label":"Control","refs":["design"]}`。每个测量值单独引用一个原值单元格，可另引题注说明单位。单元格为 7.41、题注单独写有 % 时，可注明理由后显示为 7.41%。1800 ms 可解释换算为 1.8 s。数值未获支持时，保留原单位与精度，复杂推导另列计算依据。

cell_context 记录同一 PDF 文字块内推断的行文字与列标题，CSV 默认用首列作为行标识。table_bindings 记录实际匹配的轴，允许转置。发现标签明确指向另一格时会停止构建。多层表头、跨块表格、不同译名和标为 review labels 的行列需要回查。原稿整体移植的 native 表格仍需逐行查看原稿与论文。

双栏论文可在 evidence 条目填写 pdf_block，编号从 1 起，对应 inspect 返回的 pdf_blocks 中该物理页的文字块。程序在指定块内核对跨行引文，避免把邻栏的文字穿插进句子。草案中的 PDF 候选原引自带此定位。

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

## 跨模板迁移已有汇报

一段文字可以改成多条 lines，每条各自引用。prepare 按原段落提出候选，object_matches 的 paragraph 从 1 起。basis 为 reading cue 的读图说明沿用上一条定位，必须核实是否确实解释了同一个图表。无正文或数字缺乏直接支持时按 unresolved 补齐。标题候选同分时会参考本页正文的位置。候选仍需核实是否同一数据集、主张、实验条件与研究对象。

迁移时，prepare 按母版字号和占位符空间估算长标题是否可能超框，同组标题一起调节，调整记录见 changes。模板明定字号时可显式设置 pt。不要用字号代替改稿。导出后检查页标题的实际文字边界。固定页码和页脚会采用个案要求的字号下限。

generate 模式下，程序比对至少两张模板样例页。位置、样式和内容均一致的非占位页边图形、短文字和嵌入图片可随模板带入成品，inheritance.json 的 verified_marks 为逐页重开核对数量。在计划顶层设置 `"preserve_template_marks":false` 可关闭。样例中的固定日期、版权文字等可能需要替换，请先看模板。只出现一次的校徽、页面中央水印、分章节装饰、动态域和交互对象仍需单独处理。fill 模式沿用原有页面。

starting_deck 与 template 均写 path、sha256。inspect 返回原稿每页 shapes 的 id、类型、文字、单元格、图表标签和备注。图表、表格、图片使用下列块。origin 的两个整数依次为从 1 起的原页号和原稿图形 ID；目标布局的 slot 值来自模板 inspect。refs 引用原论文证据；若原稿本身就是指定材料，可将其作为 sources 中的 PPTX，以物理页和简短原引定位。render_labels 选取投影中应能读到的轴标题、类别或图例。

```json
{"kind":"native","slot":2,"origin":[1,3],"refs":["result"],"render_labels":["Before","After"],"min_render_pt":11}
```

标题或文字块若承接原稿内容，在块级加 origin 和 change_reason。一个对象允许分到多页；应在语义层说明如何保留原意。确需移除时在计划顶层 omitted 中写 {"origin":[页号,ID],"reason":"具体原因"}。该表覆盖实际对象，程序不能判断删减理由是否合理。页级 keep_notes_from 是要随新页保留的原页号数组；完全改讲稿时，在 replaced_notes 用原页号字符串作键说明替换理由。新增口播主张用 speaking_refs 补充证据。完整跨模板调用见 ../examples/make_transfer.py。

## 成品与检查

当原稿的原生表格或分类图能引用带 pdf_block 的原文数据块，程序尝试按组名和上方列标题核对。支持单个文字块内整齐排列的数值行，允许按不同顺序展示试验组。每个命中的列在 table_checks.columns 或 chart_checks.grid.columns 里记录原文位置、表头、数据列序号、组名、原值和 PDF 点坐标。若列名歧义，先确认原表单位与列头。多级表头、跨块行列、缩写或译名未能对应、扫描表与复杂图形须人工查验。

在匹配到唯一指标列时，title_check 可核对标题中两组分数高低或用时快慢的部分明确措辞。没有该字段时，自行判断方向。因果、显著性、百分比基数和图表的定性含义仍需作者确认。

组内节点和连线整体迁移时沿用 native 块。将整个组放入一个目标槽位，程序保留组内坐标、方向和已连接的端点，逐个重编号后按槽位等比安放。重开后核对整组及其资源，可以用 render_labels 指定投影中应可见的文字。含跨组端点、依赖源页的跳转或特殊嵌入对象时，按报错位置回到原件处理。

需要动态页码时，在计划顶层写 `"page_numbers": true`；个案 constraints 中相同的布尔要求也会生效。程序优先使用实际页码占位符，每页只写一个 slidenum 域。模板没有页码槽位时，在该页 blocks 写 `{"kind":"page_number","box":[9,6.8,0.5,0.3],"placement_reason":"该版式没有页码槽"}`，将示意坐标换成实际位置。现有计划在 SLIDE_NUMBER 槽写入纯数字 template_text 也会生成动态页码。固定页脚继续用 template_text。

新增口播使用 speaking_refs 指定本段实际依据，省略时用本页主张引用。程序逐句比对引文中的数字、常见计量单位与样本等计数。对于明确写出的同单位起止值或干预前后值，还会检查端点和升降方向。数值或方向有冲突时，口播原句从讲稿移入相应页的 notes_issues，成品标为 partial。修正该句或补正原文定位后重新导出。多组实验、区间、因果归属、定性解释与原稿保留的备注仍需作者对照原文。

prepare 的 draft_review.source_candidates 记录各角色短引和全文图表候选。requested_visuals 按任务说明中的图表号列出命中项。visual_options 建议模板槽位，由作者确认面板和裁切。constraints.slide_roles 显式列出每页角色时沿用原顺序。每页秒数为试讲起点。遇到重复编号、扫描版或任务指定子图时，要打开原页辨认。检查 object_matches 的 basis，original slide only 表示只有起始稿可供对照。空的 unresolved 列表只说明程序未检出待补项。

在 run.py 中，个案 footer 为固定非空文本时会尝试用唯一且空闲的页脚槽补写，并逐页从 PDF 核对。有冲突的版式请明确设置 template_text。纯色裁图会被拦截。非空图仍需核实面板、坐标和清晰度。chart_checks 在重开 PPTX 后比较单系列原生图的类别缓存、标题和引文中的明确数值。多系列、百分数比例、图内误差定义和缺少数值的说明需看原件。核对时同时检查导出状态和最终 result.json 的状态。

全册最低字号用数值 min_font_pt，来自 case.constraints 或计划，两者同时给出时取较高值。render.json 的 below_min_font 含文字、实测磅值和 PDF 坐标。每块的 min_render_pt 可设置额外要求。主结果对象可按契约含 pptx 与 pdf。来源数组可为路径或含 id、path、sha256 的对象；page_map 的 locators 含源文件、单位、位置和引文。--draft 的 `{"$run":"/page_map/0/claim"}` 取本次成品的首张标题，可嵌入个案字段。具体结果仍通过个案的原 JSON Schema 校验。

构建目录含 presentation.pptx 和 evidence.json。后者保存页序、原生版式、备注、每个内容框及表格单元格的位置、主张到原文的引用、源文件哈希、软件版本和变更记录。PDF 证据图以可替换的图片对象嵌入；表格可逐格改值，标题和正文可逐字编辑。

导出生成 presentation.pdf、逐页 previews 和 render.json。render_checked 表示页数、给定区域的文字、逐格数据和图像存在性检查通过。逐页审阅时尤其要看裁图是否正确、同图中组别和误差条如何解释、母版装饰是否盖住文字。若在 PowerPoint 中做了临时改动，应将改动同步到 plan 再编译、导出，保证复跑时能得到对应版本。
