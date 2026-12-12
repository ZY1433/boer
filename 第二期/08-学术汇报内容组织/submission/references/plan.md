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

引用既有 PPTX 时，把原文件也列在 sources。at 为原稿页号，默认查该页文本框、组合中的文字或单个表格单元格。可用 inspect 的 shape_id 限定顶层对象。仅引用原备注时填 `"part":"notes"`，省略 shape_id。原稿页与新稿页分别记录。不要把旧稿里的引文当成对科学事实的独立核实。任务要求全文时回到论文重新核对。原稿图片和图表内的值需另查原材料。

从 CSV 或 TSV 搬运测量值时，在 evidence 条目加 `column` 指定唯一表头，`at` 指实际记录号（表头为第 1 条），`quote` 填完整单元格值。此时会检查具体记录和具体列。同一行其他列也含有这个值时，错列仍会被识别，前提是目标单元格的值不同。单位只在列名出现时，可将表头另作证据并同时引用。

brief 可加 `"must_show":["control","scope"]`。此处填写必须出现在主讲画面的证据 ID，每项需进入至少一张入选卡的 refs，并在成品中由该页可见内容引用。仅在讲稿或备答里提及无法满足这一约束。脚本只能检查引用关系，需对照成品确认数值、对照组与限制确实展示清楚。

omitted 中每张卡的 alternative 表示强制换入该卡、维持其余约束时的最佳组合。replaces 和 adds 列出完整换页清单，minimum_seconds 是该方案的最低讲述用时，weight_loss 是听众偏好权重之差。若无解，time 给出至少还需多少秒，stage_or_evidence_conflict 表示仅增加时长仍无法满足页数、阶段及证据约束。权重只用于方案间取舍。

使用 draft.py 时可在各候选卡中写 layout 覆盖默认 --layout。fill 从实际版式对象取编号，同名版式也按各自的母版区分。默认选标题和面积最大的可写正文占位符。无合适位置时自行指定 shape_id 或带 placement_reason 的 box。草稿的 evidence 需填写物理页、标签和短引，多个来源还需填来源 ID。若某 ID 用作 comparisons 中的派生比较，从 evidence 中移除同名空条目并补充原始表头证据。先检查未自动推断的自然语言要求，特别是字数上限、附页、总时长及问答的计算口径。

内容互相依赖时，给某张卡加 `"requires":["control"]`，要求 control 已在更早的入选卡中展示。报告很短时可以另写一张同页交代对照和结果的候选卡，两项都放入 refs，避免给它设置跨页前提。若只需全场出现一次，用 must_show。选材后逐页看 prerequisite_pages，检查听众能否顺着前提听懂结论。

多个候选反复命中同一关注点时，设 `"priority":"coverage"`。同一关注点全场只计一次，先最大化覆盖权重再选最低用时较短的组合。查看 new_concerns 和 uncovered，找出报告仍没回答的听众问题。需要围绕同一主题连续展开时用原有 sum 方式。权重只代表作者的选材偏好。

以下为页内要点的接口片段（示例）。

```json
{"kind":"text","slot":1,"lines":[{"text":"Median error fell from 18 ms to 12 ms.","refs":["result"]}]}
```

需要可编辑柱形图或折线图时，block 的 kind 为 chart，type 为 column 或 line，unit 为纵轴单位或指标。categories 指定横轴顺序。每个系列的 points 按相同顺序提供数值及证据 ID。每个 ref 应指向原材料里的单个数值，可带与 unit 相同的单位；PDF 表或 CSV 表可分别使用 cell_box 或 column 锁定单元格。引用明确的 NA、N/A、missing、缺测或破折号时允许 value 为 null。图例、轴、数值和内嵌工作簿可在 PowerPoint 内编辑。需要减少密集折线上的标签时可设 show_values 为 false。

```json
{"kind":"chart","slot":2,"type":"column","unit":"ms","categories":["Before","After"],
 "series":[{"name":"Median error","points":[{"value":18,"ref":"before_cell"},{"value":12,"ref":"after_cell"}]}]}
```

## 说明证据支持到哪一步

在核心页加入如下可选字段。kind 取 reported（来源直接报告）、computed（脚本依据原表计算）、interpretation（解释或外推）或 unresolved（尚无定论）。text 写具体限制、成立条件或缺少的对照。至少引用一条该入选卡的证据，可额外引用原文的限制条款。computed 必须引用已绑定的 comparison。作者负责判断证据强度，程序核对引用和数值。此字段写入备注、证据表和彩排稿，默认不计入口播。

```json
{"strength":{"kind":"interpretation","text":"这组读数只支持在当前装置上复测。更换装置后的表现仍需实测。","refs":["result","scope"]}}
```

## 在已有稿上改写

用 fill 时先 inspect 原稿。title 或 block 可用 shape_id 定位该页唯一的顶层对象，尤其适合同名文本框。已改写的对象由脚本记录为 replaced。其余有内容的对象由该页 originals 说明处置，例如下面的示意片段。

```json
{"originals":[
  {"shape_id":5,"action":"keep","reason":"保留原稿中已核对的对照条件","refs":["control"]},
  {"shape_id":6,"action":"decoration","reason":"会徽"},
  {"shape_id":7,"action":"omit","reason":"上轮实验的结论已失效，任务允许删除"}
]}
```

keep 要求证据，原生文本和表格还会核对数字及单位。保留的图片、图表、组合和嵌入对象仍需对照原材料人工核验。decoration 仅适用于非科学内容。omit 只移除输出副本中的对象。未处置的旧内容保留并进入 starting_objects，标为 review，导出后会提示 needs_review。仅核对页内对象，母版、布局和图层遮挡仍需目视确认。旧稿备注会由新讲稿替换，需保留的文字应先从 inspect 结果中读出并整合到新稿。

## 由原表生成比较句

遇到「两个值都存在，但对应组别容易交换」的比较，在 plan.comparisons 中定义一次行列，再在标题、正文 lines、表格单元格、spoken 或 qa.answer 中写 `{"comparison":"error_gap"}`。该对象可带 slot 等版式属性。构建器会将原始单元格、精确十进制差值（第二个值减第一个）、单位和指标引用写入 evidence.json。百分数之差用百分点表示。案例选材卡可用定性表述并引用 error_gap；qa.about 可指向正文实际使用的 error_gap。别在其他位置手抄这个比较句。

以下为假设的 PDF 表接口。table_box 归一化到物理页，包住对应行名、列名和数值。metric_ref 指向 plan.evidence 里实际包含指标与单位的同页表头或表注。表头重复时，将区域收窄到目标列组。rows 和 columns 必须固定一维、在另一维按比较顺序给出两个原样标签。支持标签在左、表头在上且每格只有一个数的文本 PDF 表。复核时对照原表检查多层标题、不同实验条件和单位。

```json
{"comparisons":{"error_gap":{"source":"paper","at":2,"table_box":[0.10,0.22,0.88,0.55],
 "rows":["Trial A"],"columns":["Control","Method"],"metric_ref":"caption",
 "metric":"Error","unit":"%","lang":"zh"}}}
```

CSV/TSV 版本将 at 与 table_box 换为 row_key（含唯一行名的表头），metric_ref 可引用表头记录。列的单位需与原文一致；缺失值、重复标签、查无对应格会报告错误。保留扫描图、置信区间或正负误差的原表示意时，沿用 figure/crop 和原文说明。普通自由文本仍需复核组别和比较方向。已绑定 comparison 的对象如同时提供 text，须与生成比较句完全相同。命令输出的 plan.json 可再次编译并从原文件重新取数。

同一比较跨页使用时，给 brief 的 claim 写中性的研究问题。在 plan 的 title 用 `{"slot":0,"comparison":"gap","form":"headline"}`，正文用 `{"comparison":"gap"}`，spoken 用 `{"comparison":"gap","form":"reading"}`。表格单元格可用 first 和 second 分别取两组读数。qa 中用 `"about":"gap","question":{"comparison":"gap"},"answer":{"comparison":"gap"}`。在结果页保留实验条件、对照与限制，比较方向不代表因果或统计显著性。数据修订后重新检查来源、更新哈希并从原计划重建。脚本只会拒绝少数方向明确相反的自由标题，其他口播、转场和解释仍应逐句复核。

### 多个条件下读同一对组别

同一指标、单位和对照组在不同条件下的排序可能相反。若每行是一个条件，两列是同一对组别，在 comparison 的定义里设置 `"across":"rows"`，rows 给出至少两个不同条件的原始行名，columns 给出两个组名，按前组、后组排列。若条件在列，用 `"across":"columns"`，给出两个行名和至少两个列名。PDF 仍需同页的表头证据和 table_box。选择哪些条件须交代，避免只保留支持结论的行。

compose 中只需在卡上指定 comparison，默认创建可编辑的四列表。展示各条件的两项原值和后组减前组的差，百分比按百分点相减。标题和口播会区分方向相反、同向、部分持平和全部持平。detail 作为备答逐项读回。证据中保留各自的 cells、conditions 和 pattern。表中只有取整值时，持平仅指显示精度。不合并组别，不判断显著性、因果或最优方案。过长的表可用 blocks 另排，或拆成多张投影。

## 成品与检查

模板允许时，短的正文 text 块可以用 `"vertical":"middle"` 在原框垂直居中，或设 `"gap_pt":14` 调整相邻段落间隔。compose 的 outline 顶层可以用 `"body_style":{"vertical":"middle","gap_pt":14}` 统一设置，单个文本块优先。另可在顶层用 citation 指定一个真实可用的空闲占位符或带理由的页脚区域，例如 `{"slot":10,"pt":11}`。脚本会写出该页卡片的原文定位，表格比较用表头来源。请让表头 label 精确到表号。不要覆盖模板页脚，信息过长时缩短标签并重看导出件。未设置时沿用原版式。

brief.lang 可取 zh（默认）或 en，控制彩排稿和备注的提示语。原文引句保留原语言。evidence.json 的 evidence_usage 对每项证据分别列出可见对象引用页 slides、讲稿引用页 spoken、被追问的题号 questions、备答引用的题号 answers 和落选卡 ID omitted。页码和题号均从 1 开始，题号按 qa 输入顺序排列。提问页由 page_id 指定，答题时按各自的证据去找投影页。口播专用和备答专用的引用没有投影页。彩排稿另列核对过的短引、人工目读或参与计算的单元格，便于回答追问。证据能支持多强的结论须由报告人根据原文判断。

构建目录含 presentation.pptx 和 evidence.json。后者保存页序、原生版式、备注、每个内容框及表格单元格的位置、主张到原文的引用、源文件哈希、软件版本和变更记录。PDF 证据图以可替换的图片对象嵌入；表格可逐格改值，标题和正文可逐字编辑。

导出生成 presentation.pdf、逐页 previews 和 render.json。render_checked 表示页数、给定区域的文字、逐格数据和图像存在性检查通过。逐页审阅时尤其要看裁图是否正确、同图中组别和误差条如何解释、母版装饰是否盖住文字。若在 PowerPoint 中做了临时改动，应将改动同步到 plan 再编译、导出，保证复跑时能得到对应版本。
