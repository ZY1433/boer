# 输入、字段与复跑

规格与案例共用 case_id。输入文件相对 input 根目录定位。基于标准库、lxml、Pillow 和 PyMuPDF 的参考环境可通过题目目录的 pyproject.toml 和 uv run 搭建；安装好的评测环境直接运行 Python 脚本。导出后端按 Inkscape、CairoSVG、PyMuPDF 顺序尝试。只有输出合同为 JSON Schema 时，check_result.py 需要 jsonschema。

## 新图

| 字段 | 填法 |
| --- | --- |
| title、width_mm、font | 可见图名、物理宽度（缺省 180 mm）、已安装且覆盖所用字符的字体。标题、流型图例和逐线说明按印刷宽度换行，续行与说明对齐。长英文标识请使用简洁的边 ID，将释义放在 label。指定印刷高宽时按要求调整布局与 SVG 物理尺寸后重新导出。 |
| layout | 仅有步骤依赖时可用 `"layout":"stages"`，省略 box，可选 size 指定宽高。先按 sequence 分层，另画 return 回路。步骤、判定及里程碑图只有这两种流型且未固定 box 或 via 时，程序按印刷宽度折行，转弯处调整常规 W 入、E 出的逻辑端口。窄页放不下并行段时整体纵排，端口随坐标轴转置，保留名称、角色和比例。`"fixed_ports":true` 可固定方向，物理设备请按原图指定 box。输出 recipe.json 保存实际几何。 |
| sources | ID 对应 file 与定位。文本用 1 起始闭区间 lines 和可选 quote。CSV/TSV 用 select 的列名与原始键值。PDF 用 1 起始 page 与唯一的 quote。图上位置可用 locator，脚本记录文件哈希，位置和含义需看原图复核。 |
| nodes | 每项含唯一 id、shape、box、lines、ports、refs。box 是左上角 x、y、宽、高。lines 各行独立可编辑。shape 可选 vessel、pump、filter、sensor、unit、step、decision、milestone、valve、mixer、exchanger。最后三种是带独立可编辑符号的功能块，高度至少 32。条件和数量写入相应节点的实际文字。 |
| flow_colors | 可选颜色表，例如 `{"return":"#783c85"}`。按流型指定六位十六进制色，线段、箭头和对应图例共用。 |
| ports | 简写 `["W","in"]` 使用该侧中点。可写 `{"reject":["E","out",0.25],"filtrate":["E","out",0.75]}` 表示同一右侧的两个出口。N/S 的位置从左向右计，W/E 从上向下计，范围为 0 到 1 的开区间。角色为 in/out/both。同侧端口间至少留 9 个图面单位以容纳箭头。原文有几何约束时按原图定位，仅为示意而选的位置记为布局选择。 |
| edges | 每项包含 id、from、to、kind、refs，可用 label 写物料名、回流条件、数据或状态。from/to 都是 node.port。图上短编号对照下方流线说明。判定框的出口有空间时会就近显示短条件，或从长条件中引用明确的“是、否”等前缀。完整条件保留在图例中。assembly 不绘箭头，material、gas、liquid、solid、energy、signal、sequence、return 绘制方向。主序列拒绝循环，显式回流可成环。 |
| via、legend | 默认按节点边界绕障布线。边上可设 via，内容为端口外侧 14 个单位之后、对端外侧 14 个单位之前的正交中间折点。legend 可重命名各流型，按工单语言填写。 |
| connection_table | 可选原始 CSV/TSV 路径 file 与 columns 映射。必填 from、to、kind，对应原表列；可加 id、label。比较范围默认为全表，可传 where 筛选同一面板或条件。值对齐原始表格；原材料格式不能直接映射时使用引用定位和语义核对。 |
| uncertainty | 每项描述对象、原因、依据与影响。缺材料、连接冲突、视觉未确认、软件失败用不同的说明。human_confirmation 仅填写真实发生的确认。 |

自动校验包括表中行重数、引用行存在性、数值与常见单位在本元素来源中是否出现、端口角色、节点重叠、线段是否穿过设备、成品 SVG 箭头尖端、PDF 标签盒和成品尺寸。科学限定条件、任意外部 SVG 的语义和未识别单位需要人工或执行 Agent 查原材料。数值匹配不验证同一句中的值归属。路径密集时可拆图、移动设备或手工给定折点，交叉处只在材料支持连接时画汇合点。

## 逐线核对原表

从原连接表复查某条线时，在 topology-check.json 的 source_table.bindings 中按边 ID 查 candidate_line_ends（原始 CSV/TSV 的物理结束行，表头计第 1 行）和 matching_refs（能支持此连接的表行引用）。重复记录会列出所有候选行。原表有唯一管线编号时把 id 列纳入映射。若 refs 包含来自该表的 select 引用，其中至少一个应指向该边的实际记录。

查看 topology-check.json 的 route_review。crossing 给出两条正交线内部相交的坐标，shared_length 给出共线段长度，均用 SVG 图面单位。逐项查原图确认是否有汇合点，必要时加 via 或移动框。几何交叉本身不能证明两路连通。

## 局部编辑

编辑规格仍需 case_id 和 sources，用 original 指向输入 SVG。示例如下，假设修订说明在 request.txt 第 1 行，且原图中对应叶文本确实存在。

```json
{
  "case_id": "example-edit",
  "original": "original.svg",
  "sources": {"rev":{"file":"request.txt","lines":[1,1]}},
  "changes": [{"id":"pump.text.1","field":"#text","before":"Loop pump","after":"Feed pump","refs":["rev"]}]
}
```

直接编辑 SVG 标签时定位到具体 text/tspan，属性填实际 XML 属性名。脚本写原图 SHA-256 和逐项前后值。外链位图从输入目录读取并嵌入。原生绘图代码、外部样式或嵌套复杂资源需按原作者的依赖一起整理。要重新生成修改件，传入修改规格与原始输入；不要再用修订前的生成规格覆盖修改件。

先在原 SVG 内按实际文字核对目标 ID。长名称自动折成多行后，流量值可能从第二行移到第三行。修改本工具生成的图时，脚本按原图核对具名端口的坐标和方向，检查连线标题，并在改字时保留设备标题原有的段落分隔。移动设备或新增接口需用更新后的绘图规格重新布线，重新核对来源表和成图。

## 最小示例

在新目录执行 `python -B scripts/check_result.py --init examples/case.json /tmp/water-loop/result.json` 可先写草稿。run.py 兼容空目录或仍是原样的初始化文件。每次保存都以原文件名原子替换。失败时查看 result.json 和 draft-check.json。审核时显式补齐 pending_fields，未知的数值、真假值保留 null 并说明不确定性。工单若要求确值，须补到实际证据后再确认完成。支持 JSON Schema，也支持字段列表、fields、required、required_fields 和字段字典中的常见类型声明。复杂嵌套约束用 JSON Schema 检查。

PDF 文字测量使用 PyMuPDF。默认低于 7 磅或无法测量时在 layout.warnings 提醒，7 磅是本工具的可读性提示值。原工单要求字体下限时传 `--min-font-pt 7` 或实际指定值，字号不足或无法测量会保留预览并标记 needs_layout_fix。检查生成图时，verify_topology.py 按已核对端口的路径重建绘图元素，核查设备、可见虚线、箭头和图例。该检查针对本工具的 SVG 结构，手工重排请先更新规格。外部样式、遮挡和文字含义仍须看实际预览。

仅给出方法原文与依赖的技术路线示例在 examples/stages。用 `python -B scripts/run.py examples/stages/case.json examples/stages/recipe.json examples/stages /tmp/calibration-route` 重绘。检查中间两步是否并行，以及最终记录是否收到了两个分支的结果。

需要分流、汇合和条件重试时，用 `python -B scripts/run.py examples/retry/case.json examples/retry/recipe.json examples/retry /tmp/retry --min-font-pt 7`。这个合成校准示例包含九条表记录。确认校正图像和曝光记录都进入配对步骤，残差不合格才返回采集。将 width_mm 改为 160 可复核缩小列间距后的三列分支，改为 90 可复核纵排。固定页高时请用报告中的 page_pt 乘 25.4/72 确认实际毫米数，超高可按步骤拆图。

实图复核完成后，写一份本案的 review.json，含同一个 case_id、记录具体核验结论的 checks 数组与 fields 对象。fields 中写工单约定的 status 及需要补充或改成指定类型的字段。执行 `python -B scripts/finish.py /input/case.json /app/work/review.json /app/output`，合并审阅结果并校验合同，通过后原子替换 result.json。自定义原生格式、无法导出的部分结果可直接按原合同整理并说明限制。

finish.py 检查 SVG、PDF、PNG 及 draft-check.json 记录的规格、来源账本、拓扑与导出报告的 SHA-256。若工单指定文件名，保留生成的原件，按要求另存相同内容的副本。editable_source、exports 和 artifacts 中对应成品的路径相对 result.json 填写。脚本会核实路径，防止误交旧版图、把预览当成源图或引用缺失的文件。修改图或规格后须重新生成对应记录。另行核对自定义字段的科学含义及原材料版本。

从提交包根路径运行。输出位置选择空目录。

```sh
python -B scripts/run.py examples/case.json examples/loop.json examples /tmp/water-loop --dpi 300
python -B scripts/verify_topology.py examples/loop.json /tmp/water-loop/figure.svg examples
python -B scripts/check_result.py examples/case.json /tmp/water-loop/result.json figure.svg exports/figure.pdf exports/figure.png provenance.json topology-check.json exports/export-check.json
```

从教学原图另存局部修改版，再独立运行调理单元示例。

```sh
cp examples/change.txt /tmp/water-loop/change.txt
python -B scripts/run.py examples/case.json examples/edit.json /tmp/water-loop /tmp/water-revised
python -B scripts/run.py examples/conditioning/case.json examples/conditioning/recipe.json examples/conditioning /tmp/conditioning
```

第一张示例改名为 Feed pump 并保留 12 mL/min。flow-color 操作只在工单明确要求整类改色时使用，影响该 kind 下所有连接及图例。scope_check 反向撤回记录中的文字、关联标题、颜色、属性和图片嵌入，再将规范化 XML 与原件比较。它验证编辑边界，工单是否授权每项变更仍须核对。重接端口或移动设备时优先更新原始规格再生成，另查未要求修改的区域。第二张示例显示入口阀、混合器和换热器，原文未给出的另一回路记入 uncertainty。

示意输出中 figure.svg 含四个独立设备和四条流线，R1 从过滤器回到进料槽。topology-check.json 应有 checked_edges 等于 4、source_table.rows 等于 4。exports/export-check.json 记录真实字体和像素。示例工单按字段检查通过时，result 的状态仍可为 partial，实际评测需按 SKILL.md 第 5、6 步完成图面与科学复核。重复生成选空目录，复跑所需的源材料、recipe.json 和 Skill 代码版本应一并保留。
