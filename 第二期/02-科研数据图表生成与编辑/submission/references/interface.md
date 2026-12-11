# 绘图接口

常规图表用 Python 3.10+、Matplotlib 3.8+ 与 Pillow，XLSX 另用 openpyxl。局部 SVG 编辑使用 CairoSVG、其依赖 defusedxml，以及系统 Cairo 库；Linux 常见库名为 libcairo2。优先使用运行环境已有工具。本地可在 Skill 根目录运行 `uv venv` 和 `uv pip install -r requirements.txt`，下文的 python 使用该环境解释器。字体使用系统实际安装的字体，不随包分发。默认优先查找 Noto Sans CJK SC、Microsoft YaHei、SimHei、DejaVu Sans。阅读 checks.json 中的实际字体与缺字警告。

## 最小调用示例

以下是合成测量示例。以 Skill 根目录为当前目录，在一个尚不存在的输出目录运行：

```sh
python scripts/chart.py examples/spec.json --input examples --out demo
```

输出目录下的 replay/ 附有可重跑的绘图脚本和校验器。以同一字体与依赖复查示例可运行 `python demo/replay/audit_chart.py demo --input examples`。

示意输出是 `demo/figure.svg`、`figure.png`、`figure.pdf`、`spec.json`、`mapping.json`、`checks.json`。图中 Ref 在 2 秒的点应为 1.4 mV，误差为 0.2 mV，定位到文件 measurements.csv、记录 3、字段 response_mV 与 sd_mV、图元 p1-row3。表头计为记录 1，CSV 引号内的换行仍属于同一逻辑记录，XLSX 按实际工作表行号记录。以 SVG id 在 mapping 中查数值，或以文件、sheet、row、fields 反查图元。点击示例文件可查看完整配置。

## 配置

- 每项 panel 指定 kind（bar、scatter、line、heatmap）、source（相对输入根路径）、x、y、xlabel、ylabel。轴标题由工单确定，含单位或无量纲说明。
- 可选 sheet、series、error（对称误差幅度）、error_meaning（图中呈现的完整解释）、label（原表标注列）、n（映射取证列）、title、rotation、where（源字段和精确值）、ylim、categorical_x。需要图上显示 n 时，另按要求编排样本量图注。xlsx 数式取已有缓存值，若缺值先用可用 Office 引擎在副本上重算并核验。
- 使用 lower、upper 指向来源给出的区间下界和上界，两列均为与 y 同单位的端点。必须提供 error_meaning。对称幅度沿用 error。折线和散点的 xscale、yscale 支持 linear 或 log；对数坐标上的观测和误差端点均须为正。
- 默认每个表首行是唯一非空表头。列名与大小写保持原义，where 直接与原表数据类型比较，示例 CSV 中的值按字符串处理。每个系列的折线按原记录顺序连接。每系列每类别一根柱，重复值需明确展示个体还是使用已有统计量。
- 折线的 y 缺测时保留原行于 mapping.json 的 gaps 并中断该系列，已有 y 但误差值缺测时只画该点并在 marks 中说明。散点和柱形遇到缺少坐标时报告具体行，按工单决定如何处置。
- 总体 style 可设 size_mm（宽、高）、dpi、font、font_pt、columns（面板列数）、colors（整张图按系列名首现顺序分配，同名系列跨面板同色）。线性图默认白底、SVG 活文字、PDF TrueType。图型、目标色彩空间、背景或模板不匹配时按工单编写导出逻辑。
- `--previous <旧目录>` 检查编辑前后输入哈希、字段、筛选得到的记录、数值、类别和系列编码一致，保存新旧配置与原图哈希。每版使用新目录。checks.json 记录图元中心或柱顶和基线检查；有误差线时也检查两端坐标。渲染原点坐标以 SVG 的 pt 为单位。

热图接受长表。x 和 y 是列与行类别，value 指定原表数值列。可指定 x_order、y_order、vmin、vmax、cmap、color_label、missing_color 与 missing_label。需要在格内显示原表数值时设 annotate 为 true，文字保留单元格原写法。每格是独立矢量图元，缺测值保留原行，缺少整条记录的组合另列于 absent_cells。导出后核对格的位置、数值对应的颜色、行列标签以及矢量色条。

新图的 mapping.json 中，每个面板的 svg_series 记录系列名、实际色值、折线与图例的 SVG ID。导出检查会回读实际图元、图例符号、图例文字及轴标题，检出系列颜色或单位文字错配。

## 已有 SVG

对自包含 SVG 使用 edit_svg.py。patch 是一个 JSON 数组，以下仅说明结构。以真实原件的已有 id 和原值替换示例：

```json
[{"id":"y-axis-label","field":"text","before":"Voltage","after":"Voltage (mV)","evidence":"工单第 2 行及源表 voltage_mV 表头"}]
```

可用 child 在 id 内选择唯一后代标签，如 text 或 path。支持单个 text/tspan 文本节点及 fill、stroke、stroke-width、font-size、font-family、font-style、font-weight、opacity、stroke-dasharray。样式的 before 是当前局部 inline 声明或直接属性，缺省用 JSON null。先核对继承和样式表，再检查导出图中修改可见。工具保留其他节点，revision.json 记录补丁、前后哈希、渲染器和 DPI。无 ID 的图在副本上用唯一标签、图层路径或原始属性定位，保留该操作脚本和原件哈希。复杂 CSS、嵌入字体、外部链接及滤镜应使用原应用或 Inkscape，在保持有关资源相对路径的工作副本上编辑与渲染。
