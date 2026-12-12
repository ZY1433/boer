# plan.json 的可复跑接口

运行 examples/make_example.py 可得到一份完整有效的计划。case_id 原样取自 case.json；audience、slide_count、duration_seconds 从实际任务确定。上限型任务可在上限内定稿并记录安排。每页 seconds 为正值，其和等于本次演讲预算。uncertainty、changes 是列表，可为空。脚本从 plan.json 所在目录解析相对路径。

优先用 prepare.py 生成初稿。它读取输入顶层或 constraints 内明确的 audience、slide_count、max_slides、duration_seconds 或 duration_minutes。只有页数上限时，请按内容选定实际页数并传入 --slides。其他字段、自然语言约束、必需页、补充材料和命名由阅读者对照 task.md 补全。若案例结构不同，可用 inspect 和下表直接写计划。prepare 会保留原 case 路径与哈希，build 复核时需要能访问原输入。brief.json 中的页角色、页秒数和版式都可在 plan.json 调整，保持总预算和案例要求。留空的科学内容在建稿前必须补齐。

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

## 从比较条件到讲稿

对于原生图表和常规矩形表，首行、首列应有可读的列名、行名。给每个数据格或图表点绑定各自的来源，重复值也要分开。PDF 定位示例为 `python "$S/scripts/deck.py" locate paper.pdf 18 12 --page 2 --out hits.json`。命令查找单个原文字词的所有精确匹配，row_hint 可辅助挑选；补上 source、label 并复看物理页。单元格含多个词时手工扩框，quote 须与整个框相符。查不到某个值时退出码为 1，仍会写出其余候选。

脚本从格子左侧和上方寻找原表标签，也接受把类别转到横轴。改名或翻译时在 table 或 chart 内加 `"source_labels":{"基础版":"Base","大型版":"Big"}`，从展示名映射到原表文字。CSV 默认首列为行名，可用 row_key 指定行名列。图表只引用引句、原表标签不完整、复杂合并表头或名称难以匹配时，查阅 outline.json 的 review 列表，回到原件核对。程序能识别部分明确冲突，无法证明每个译名或比较对象都正确。

有明确基线和比较对象时，在标题或正文 claim 加 comparisons。before 和 after 都必须在该 claim 的 refs 中，指向分别包含单个数值的原文，同单位比较支持 increase、decrease、equal。讲稿的 emphasis、backup 和 transition 都可以是字符串或带独立 refs 的 claim，额外事实优先用后者。最后一页的 transition 可以是下一步决策。普通字符串讲稿仍兼容，引用默认取本页可见证据。以下为接口示例。

```json
{
  "title":{"slot":0,"text":"校准后误差降低","refs":["before_cell","after_cell"],
    "comparisons":[{"before":"before_cell","after":"after_cell","direction":"decrease"}]},
  "notes":{
    "emphasis":"先读校准前后的同一指标。",
    "backup":{"text":"只在室温条件下测过同一个传感器。","refs":["scope"]},
    "transition":"接下来看这项结果能否用于其他传感器。"
  }
}
```

脚本能拦截一部分明确的起止颠倒、前后表格错放和方向矛盾。两系列图表默认沿系列比较各类别，若研究问题是比较两个类别，请在图表中写 `"comparison_axis":"categories"`。复合比较、显著性、因果推断和外推范围须由读者结合全文判定。注明有来源的换算与公式；不可用 quantity_explanation 掩盖缺少证据的陈述。

以下为页内要点的接口片段（示例）。

```json
{"kind":"text","slot":1,"lines":[{"text":"Median error fell from 18 ms to 12 ms.","refs":["result"]}]}
```

模板允许自行突出重点时，可在 text 块中设置 focus、cite。首行用主题强调色，后续一至两行解释比较条件，末行自动显示来源短名、物理页号和图表标签。cite 只能选择当前 lines 引用过的 ID，短名来自 sources 里的 display，省略时使用来源 ID。表格的 center 让表格整体及单元格内文字垂直居中。检查深色主题的强调色对比度和长引文是否溢出，再决定是否采用。

```json
{"kind":"text","slot":1,"focus":true,"cite":["result"],
 "lines":[{"text":"误差中位数从 18 ms 降至 12 ms","refs":["result"]},
          {"text":"比较同一个传感器在校准前后的读数。","refs":["setup"]}]}
```

需要可编辑柱形图或折线图时，block 的 kind 为 chart，type 为 column 或 line，unit 为纵轴单位或指标。categories 指定横轴顺序。每个系列的 points 按相同顺序提供数值及证据 ID。每个 ref 应指向原材料里的单个数值，可带与 unit 相同的单位；PDF 表或 CSV 表可分别使用 cell_box 或 column 锁定单元格。引用明确的 NA、N/A、missing、缺测或破折号时允许 value 为 null。图例、轴、数值和内嵌工作簿可在 PowerPoint 内编辑。需要减少密集折线上的标签时可设 show_values 为 false。

```json
{"kind":"chart","slot":2,"type":"column","unit":"ms","categories":["Before","After"],
 "series":[{"name":"Median error","points":[{"value":18,"ref":"before_cell"},{"value":12,"ref":"after_cell"}]}]}
```

## 选图和分图

reading.json 按 `s1`、`s2` 等来源组织。先核对 `passages.result` 与 `passages.scope` 是否谈论同一对象和条件，再读 `question`、`method` 和原文。引用候选可沿用 source、at、quote，label 改为便于复查的章节或图表名。脚本按词语、数字和物理位置挑选候选，可能漏掉无标点的图号、中文图题或定性结论。遇到缺项直接查全文。多篇论文出现相同图号时还要核对具体论文。

一个图块通常写 `{"kind":"figure","slot":2,"evidence":"signal"}`。原图含左右两张扁宽子图时，若并列后图例难读，可分别定义两个带 crop 的证据，各自保留轴和图例，在同一槽位上下排列。

```json
{"kind":"figure","slot":2,"panels":["first_panel","second_panel"]}
```

两种写法任选其一。上下排时同步改讲稿的指图方向。若源图接近正方形，保留整图或放大关键一幅通常更清楚。检查 outline.review 的局部和矢量图条目。相同样本名和唯一数值的直接陈述会与同页单张原生表比对，简称、多个数值和复杂比较仍需逐条复核。

## 试讲与重新分配

备注含 emphasis、transition 和 backup 时，前两段构成口播，最后一段供答疑。单一字符串备注按全段估算。默认按中文每分钟 225 字、英文每分钟 135 词估时，每页另留 1.5 秒，可用 `--cpm`、`--wpm` 和 `--pause` 调整。公式、缩写、数字、互动和现场读图所需时间以试讲为准。

建稿后把 R 指向同一修订目录。已有逐页试读时，在 measures.json 里按页号列出纯口播秒数，记录对应 PPTX 的 deck_sha256。以下格式以两页为例，哈希和秒数须换成实际值。

```json
{"deck_sha256":"从本版 evidence.json 读取","voice":"试讲者或语音名称","rate":0,
 "pages":[{"slide":1,"speech_seconds":18.2},{"slide":2,"speech_seconds":25.4}]}
```

```sh
python "$S/scripts/rehearse.py" "$R" --measurements measures.json --report run1.json \
  --plan plan.json --write-plan revised.json
```

只核对时间时去掉两个计划参数。没有实测数据时去掉 `--measurements measures.json`，报告会标为 estimate。报告路径和新计划都要用新文件名，两个计划放在同一目录。若单页时间固定，只改稿。若按整秒计仍放不下全部内容，报告的 suggested_seconds 为空，需要精简。采纳后用新计划重新建稿、导出并试读。旧计时记录不能复用于新文件。

## 成品与检查

构建目录含 presentation.pptx、outline.json、rehearsal.json 和 evidence.json。outline 保存逐页主张、讲稿、秒数和待核对项。evidence 保存原生版式、每个内容框及单元格的位置、原文引用、文件哈希、软件版本和变更记录。PDF 证据图以可替换的图片对象嵌入。原生表格可逐格改值，标题和正文可逐字编辑。

导出生成 presentation.pdf、逐页 previews 和 render.json。建稿时对重新打开的图片核对位置和原裁区像素哈希。导出后用 40×24 灰度缩图筛查错图和遮挡，平均灰度绝对差超过 6 时提示复核。render_checked 表示页数、区域文字、逐格数据和图片检查通过。缩图会丢失颜色和细节，错选原裁区也可能通过。逐页核对图例、单位、误差条、字体和母版装饰。在 PowerPoint 中的临时改动应同步到计划并重新构建、导出。
