# 图稿模型与编辑接口 v1.1

完整的最小模型见 [model.json](../examples/model.json)。输入为 UTF-8 JSON。稳定 ID 以英文字母开头，可含数字、下划线、点和短横线；显示名称可用 Unicode。脚本复制模型至运行产物，额外的物种、别名、证据类型和判断说明字段可保留供复核。

| 对象 | 字段与约定 |
| --- | --- |
| 根对象 | `case_id, title, sources, lanes, nodes, edges`。按需提供 `uncertainty, palette, scale, font, legend_title`。 |
| sources | 每条含 `id, file, locator`。file 为 input-root 下实际相对路径。PDF 建议用从 1 开始的物理 `page` 并在 locator 写分图或表号。可增加 `quote` 校验指定页的提取文字。图像证据写清图示观察并保留定位。文本可以加 `lines:[首行,末行]` 和短引文检查定位。SHA-256 由脚本计算。 |
| lanes | 每条含 `id,label`，由上到下排列。真实区室用 `kind:"compartment"`，膜用 `kind:"membrane"`，两者都须提供 `evidence`。省略 kind 表示排版分组。 |
| nodes | `id,label,kind,lane,column,evidence`。column 从 0 开始，同格节点会纵向排列。kind 为实际类型，在图中显示。label 可含状态或修饰，不要用一个 ID 同时表示转运前后的两种定位。 |
| edges | `id,from,to,kind,evidence`。可加 `label` 写具体动作，`uncertain:true` 改为虚线。结合线的 from/to 仅是绘图句柄。可用 `via:[[x,y],...]` 指定中间折点，`label_at:[x,y]` 移动标签，单位为源 SVG viewBox 坐标。 |
| evidence | 各实体、连线、颜色类及真实区室引用一个或多个 sources.id。多个来源分别说明实验、上下文和解释，文件存在性与引文匹配不能代替科学证据评读。 |

### 关系与方向

| kind | 画法与判断 |
| --- | --- |
| activation / inhibition | 实心箭头 / 终点横杠。对照原文的施动者、靶点和条件。 |
| binding / association | 无箭头实线。用文字区分直接结合与更宽泛的关联。 |
| modification / phosphorylation / ubiquitination | 菱形端点加具体动作名。明确的磷酸化、泛素化各自生成图例，条件允许时标出底物状态。 |
| transport / recruitment | 开口箭头，分别用蓝色 / 褐色和动作标签区分。转运两端都要核对位置。 |
| conversion | 实心箭头加动作标签。多底物或复杂过程可单设 process 节点。 |
| unknown | 无方向虚线，在 uncertainty 中记录哪个信息缺失。 |

这是本包的机制图图例。若案例指定 SBGN Process Description，应采用相应过程节点与官方图符。例如催化边应连到过程；本包的简化箭头体系仅用于工单允许的通用机制图。[SBGN 模式定义](https://github.com/sbgn/libsbgn/blob/master/resources/SBGN.xsd)

膜带绘制两条边界。原文明确跨膜时，节点填 `placement:"spanning"` 及 `placement_evidence:["源ID"]`。附着膜面可用 `upper-face` 或 `lower-face`，上下方位按工单确定。仅知与膜有关时省略 placement，图稿保留位置疑问。默认分线会为同一对节点错开端口并尝试绕开第三个节点，标签会避让节点和已放置的标签。强制 via 或 label_at 后仍需复核警告。

转运边从两个节点的物理区室推导图面方向；可附 `from_lane,to_lane` 核对原文所指。若二者与节点区室矛盾，需修正模型。仅有排版分组时保留带问号的虚线并报告待复核。同一区室内已观察到的移动可填写 `location_note` 记录起止位置，证据通过该边的 evidence 绑定。

同一分区内，单节点与相邻列的一组节点形成分支时，按组内节点顺序分配独立端口。脚本按关系标签预留列距，按名称、类型和读数估算统一节点宽度。长读数会增大整图宽度。遇到固定版心，应按目标尺寸复核字号，必要时调整分组。显式 `via` 和 `label_at` 均使用画布绝对坐标，改图后需重新核对。

### 数据编码

节点 `value` 可显示带单位的文字。`palette` 中每个分类项含 `id,label,fill,evidence`，节点以 `class` 引用。下列分箱的数字、单位与阈值均为接口示例。区间左闭右开，边界 1 进入最后一档。填充与图例使用同一组阈值。工单要求连续色标时按原域和单位实现连续映射并记录端点和刻度。

```json
{"scale":{"variable":"signal","unit":"a.u.","bounds":[0,1],"colors":["#d7e6ee","#fcf8ec","#a25438"],"evidence":["table1"]}}
```

CSV/TSV 使用第一条记录作为表头。在来源的 `cell.match` 中按原字符串填写列名和条件值，组合须唯一；同一实体跨时间点或重复测量时把相应条件列也放进 match。`column` 是测量值列，`unit_column` 是同一条记录的单位列。若单位写在数值列表头的末尾，如 `signal [nM]` 或 `signal (nM)`，填 `unit_in_header:true`。单位按原文核对，换算须先在模型中说明并单独核验。

```json
{"id":"r0","file":"readings.tab.txt","locator":"R 对照组，signal 列","cell":{"match":{"entity":"R","condition":"control"},"column":"signal","unit_column":"unit"}}
```

把 `r0` 加入节点 evidence，并设 `measurement_source:"r0"`。脚本从选中的单元格取值，保留有效数字和科学计数法。可另给 `measurement` 作为预期值，数字或单位矛盾会终止本次绘图。审计的 `resolved_cell.record` 从表头计为 1，一条带换行的引号记录仍只计一次。图元以 `data-measurement-source` 指回审计来源。行键和列名由 Agent 根据论文选定，审阅时仍要核对物种、实体和实验条件。

缺测码如 ND、空值以及有量纲但缺少单位证据的读数，使用灰色和 “No bin assigned” 图例，状态为 `review_required`。普通 PDF、图片的测量值仍可按来源定位手工填 `measurement`。仅给 CSV/TSV 的笼统引文且手工填数时，审计会提示复核行列。制表符分隔的纯文本可命名为 `*.tab.txt`。完整示例可并排核对 [原表](../examples/readings.tab.txt) 和 [带测量值的模型](../examples/quantified.json)。

### 保留原图的修订

改图计划含 `case_id,sources,changes`，可选 `uncertainty`。changes 按顺序执行，引用请求和科学依据。用原有 ID 定位。无 ID 的纯文本可省略 id，以 old 精确匹配唯一的 text 或 tspan。重名时给出所在组的 id 限定搜索范围，组内仍重名则停止。属性修改前检查 CSS 或 style 的覆盖关系。

```json
{"op":"text","id":"label-7","old":"S","new":"S (active)","evidence":["caption"]}
```

本工具生成的 `node-b` 可直接用于单行改名或修改底色，分别定位到 `label1-node-b` 和 `shape-node-b`。多行标签逐行指定 `label1-node-b`、`label2-node-b` 等。修改底色填入实际旧色，六位十六进制新色会联动文字对比度。边的显示文字用 `label-edge-ab`，作用端点用 `tip-edge-ab`，无方向关系不设端点。带分箱或分类的底色应随模型和图例一同更新。复合物用双框，小分子用胶囊框，基因用近直角框和斜体，名称上方始终给出实体类型。

在 Skill 根目录用两个新目录重放 [双反馈示例](../examples/feedback.txt)。第二步以当前目录为输入根目录，同时读取初稿与修订依据。

```bash
python scripts/pathway.py draw examples/feedback.json --input-root examples --out initial --dpi 150
python scripts/pathway.py edit examples/relabel.json --input-root . --original initial/figure.svg --out revised --dpi 150
```

在新版 PDF 中查找 B (complex)，并核对两条抑制线仍分别回到 A 和 B。若初稿同目录有匹配 SVG 哈希的审计，修订审计的 `original_sources` 保留原图来源，`sources` 记录修订依据。像素框使用左上原点和右、下开区间。只有本工具生成且所有目标均为节点子元素时才推断局部区域。外部 SVG 报告整幅变化范围，图层及科学含义由审阅者确认。

`attribute` 使用 `name,old,new`。新增属性且没有同名内联样式时，`old` 填 `null`。已有简单内联填色、描边、线宽或透明度时，`old` 填样式中的准确旧值，脚本同步更新内联声明与属性。重复声明请按完整的 `style` 修改。为组改色会保留子元素自己的颜色，`changes[].paint_overrides` 列出要核对的子元素。要改其中某个图元，直接指定它的 ID。

一批 2 到 8 项修改会依次省去一项并重新渲染，与最终预览比较。`comparison.change_checks[].visible` 为 `false` 时该项未引起像素变化，`null` 表示无法单独验证，例如后续操作依赖本项。超过 8 项时只做整图比较并提示逐项复核。像素变化还需对照工单检查位置和内容。

`append` 在目标组中加入 new 中的 SVG 元素片段，新元素必须有独立 ID。改边时同时核对方向、端点、标签和图例。无 ID 的对象可在工作副本中根据唯一的层级路径增加 ID 并记录原稿哈希和定位。复杂图可直接在 DOM 上做有依据的局部修改，保留源格式、定义、层次和文本。按需使用已安装工具处理外部字体、剪裁、滤镜并检查实际预览。

自定义 SVG 可从最终文件导出。下面从 submission 根目录运行，DPI 为示例。

```bash
PYTHONPATH=scripts python -c "from pathlib import Path; from render import export; print(export(Path('/app/output/figure.svg'), 300))"
```

### 审计与恢复

生成的实线关系会回读折线首尾和节点边界，并按末段方向核对端点。`diagram.edges` 下的 `geometry_ok` 为 `false` 时需核对连接位置及变换，为 `null` 时表示虚线未做该位置检查。图例与图中端点的填色和描边分别核对。脚本仅识别词表中的完整关系名。自定义措辞、外部 CSS、复杂变换和证据强度需要人工核验。

`diagram.topology` 汇总实线有向关系。分支按不同靶点计数，同一对节点的平行关系只计一个靶点。`cycle_edges` 列出从靶点能沿有向边走回起点的边。`excluded_edges` 列出未参与计算的无向、待确认或端点异常的边。回路成员只说明图上的连通关系，生物学反馈及其条件须另行对照来源。

`audit.json` 记录输入哈希、来源定位、警告、修改、后端、PDF 点数、PNG 像素、有效 DPI、耗时与产物哈希。成稿回读检查节点与图例填色、绑定读数、关系端点形状、线色与虚实线。图面 ID 对应 `diagram` 中的元素。rendered 表示已导出，review_required 表示存在待复核项，partial 表示源文件可用但后续步骤遇阻，failed 表示当前工序未形成可用主图。科学判断由 Agent 对照原文完成。

新建不同的修订目录可以重复试画。若 PDF 文本层有连字或扫描图，渲染指定物理页复核，使用可辨认的图号、面板和位置作为视觉证据。若渲染器缺少字形，选环境中有目标字符的字体并重导出。图件多且密时优先按工单划分面板，保留跨面板指向并核对最终版面。
