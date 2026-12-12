# 从原表到成图

需要 Python 3.10+、Matplotlib、Pillow，XLSX 另需 openpyxl。外部 SVG 编辑用 CairoSVG、defusedxml 和系统 Cairo 库。PyMuPDF 1.24+ 可选，用于渲染 PDF 并实测页面与字体。系统未安装时，脚本保留 PDF 并报告只检查了文件头。字体按请求字体、Noto Sans CJK SC、Microsoft YaHei、SimHei、DejaVu Sans 选用系统已有字体。查看实际字体和缺字警告。

## 运行示例

以下命令从 Skill 根目录执行。评测时优先使用已有环境，读 `environment/resources.yaml` 核对。独立试用可以用 `uv venv`、`uv pip install -r requirements.txt pymupdf` 准备环境。每次指定一个新的输出目录。

```sh
python scripts/chart.py examples/spec.json --input examples --out demo --audit
python scripts/provenance.py demo --id p1-row3
python scripts/provenance.py demo --source measurements.csv --row 3 --field response_mV
python demo/replay/audit_chart.py demo --input examples
```

以上均为合成示例。两种查询都会找到 Ref 在 2 秒时的 1.4 mV、标准差 0.2 mV。每个图元在 SVG 有稳定 ID、数据来源、版本哈希和行列属性，`mapping.json` 保留原字段值、图元几何、图例及缺测记录。多面板复用同一来源行时返回全部对应项。CSV 表头计为第 1 条记录，引号内换行仍属于同一记录。XLSX 用实际行号，查询时可加 `--sheet`。

| 合成配方 | 演示用途 |
| --- | --- |
| `examples/spec.json` | 两批次误差折线，6 个观测点 |
| `examples/single-column.json` | 85 × 85 mm 单栏、长分类名、8 根柱、RGB 和 300 DPI |
| `examples/two-panel.json` | 178 × 88 mm 双面板、同系列同色，分别显示 SD、SEM 与 n |

模板仅提供排版起点。根据目标刊物原文选择参数，保留工单中的原始数值和命名。

## 数据与样式

- spec 顶层填 `panels` 列表及可选 `style`。每个面板必须有 `kind`（bar、line、scatter、heatmap）、`source`（输入根目录下的 CSV、TSV 或 XLSX）、`x`、`y`、`xlabel`、`ylabel`。可选 `sheet`、`series`、`title`、`where`（按原字段精确筛选，CSV 值为字符串）。首行应为唯一非空表头。XLSX 公式仅读取已缓存值。缓存缺失时在副本上重算并确认。
- `error` 是对称幅度。非对称上下界用 `lower` 和 `upper` 两列绝对端点。两种方式均需原始依据和完整的 `error_meaning`。程序核对常见 SD、SE/SEM、CI 字段名及部分中英文描述。含糊的统计定义需核对原图注。
- `units` 示例为 `{"x":"s","y":"mV"}`，热图用 `value`。明确声明的单位必须出现在图面。程序检查表头后缀与标签中括号内或末尾的常见单位，兼容微前缀 u、μ、µ。明确冲突时停止，表头可识别但图面无法确认时给出警告。复杂复合单位、未识别的后缀和实体名称应另行核对。
- `label` 指向逐行标注原文，例如已提供的显著性。`n` 指向正整数样本量列。`show_n: true` 时，固定值进入本面板图注，变化值跟随各观测。面板标题等位置声明的 `n=数字` 必须与映射值相符。汇总样本数与分组样本数应单独说明。
- 柱图每个系列每类只接受一条记录。折线或散点设 `categorical_x` 可用分类横轴。`xscale`、`yscale` 可用 linear 或 log，对数轴要求观测及区间端点为正。`ylim` 指定纵轴范围，柱图须包含零。
- 柱图和分类轴面板支持 `"x_order":["Initial","Pulse","Recovery"]`。柱、散点、折线可用 `"series_order":["Probe A","Probe B"]` 排列图例和分组柱。两个列表分别要求覆盖本面板筛选出的全部类别和系列，不能重复或添入未观测的类别。缺省时用首次出现顺序。分类折线按显式顺序连接，其他折线按原表顺序。缺测 y 处断开，写入 `gaps`。完全缺行时，须先按材料确认采样计划，才能标记缺口。误差缺失的观测不补造误差。
- 热图 `x`、`y` 是列与行类别，`value` 指向数值。可设 `x_order`、`y_order`、`vmin`、`vmax`、`cmap`、`color_label`、`missing_color`、`missing_label` 和 `annotate`。原表空值保留原行，缺少整条记录的组合列入 `absent_cells`。格内标注保留原写法。
- `style` 支持 `size_mm`、`dpi`、`png_mode`（RGB 或 RGBA）、`font`、`font_pt`、`min_font_pt`（预警阈值，默认 7）、`columns`、`colors` 及按系列名指定的 `series_colors`。各面板 `legend_loc` 用 Matplotlib 位置名称或 `outside right`。省略 `rotation` 时，分类名重叠会先尝试词间换行，仍放不下才旋转。明确写出角度时仅检查。单个面板按实际字号和标签数量留足空间。

## 核验和返修

`checks.json` 记录导出哈希、PNG 实测、PDF 渲染情况、字体、警告与实际耗时。`layout` 以最终尺寸下的 Agg 文字边界框检查碰撞、越界与最小字号，按白底对系列色低于 3 的对比度发出提示。标签与数据遮挡、跨平台字体替代、透明背景和出版规范需实看成品。

`recovery` 从 SVG 可见刻度坐标和数值反算点、柱顶、基线与误差端点，坐标残差阈值 0.03 pt。可用刻度不足的轴单独列出。热图单独核对每格和色条。`--audit` 重新读取原表和配方，比较行映射、SVG 字节与整套产物哈希。`replay.status` 仅表示可重现性。

生成的折线保留各顶点的源记录 ID 及缺测位置。脚本逐段核对 SVG 路径是否经过指定点并在正确位置断开。返修时还会检查常见的行内隐藏样式，例如祖先组完全透明、误差线没有笔画或线宽为零。重叠遮挡、滤镜和外部 CSS 需要检查渲染结果。

**期刊样式修订**保留原输入和科学字段。以下 v2 配方可以修改 `style.series_colors` 为 `{"Ref":"#245579","New":"#b4491b"}`。改动标题、定义或源数据的请求需单独核对依据。

```sh
python scripts/chart.py v2.json --input examples --previous demo --out v2 --audit
```

**源数据修正**保留修改前后两份输入，各自在输入根下用相同相对文件名。只在有更正依据时建立 changes.json。示例假设原表记录 3 已正式更正，CSV 原值与新值均为字符串，XLSX 需给出 `sheet` 并保留实际值类型。

```json
[{"source":"measurements.csv","row":3,"field":"response_mV","before":"1.4","after":"1.5","evidence":"合成更正示例，测量表第 3 行"}]
```

```sh
python scripts/chart.py examples/spec.json --previous demo --before-input examples --input corrected --changes changes.json --out corrected-v2 --audit
```

逐格检查本次选用工作表的非空记录，包括筛选掉的行。未声明的差异、无效更正或记录身份改变会中止。`revision.json` 列出受影响图元、未改动的图元数及版本哈希。未选工作表、公式表达式、单元格格式和插删行不在逐格核验范围内。

## 编辑已有 SVG

```sh
python scripts/edit_svg.py original.svg patch.json --out revised --dpi 300
```

原件和返修稿均用相同 CairoSVG、同一分辨率渲染，`checks.json` 的 `visual_change` 记录差异像素数和外接框。参照图是由原 SVG 重新渲染的结果，可能与其他软件先前导出的 PNG 有字体或抗锯齿差异。默认在画面完全没变时发出警告。

局部改动可追加 `--allow-region 左 上 右 下`。从左上角开始，横坐标除以画布宽，纵坐标除以高，均取 0 到 1。可多次给出，允许区域取并集。例如只改左上角 50% 宽、10% 高的标题，用 `--allow-region 0 0 0.5 0.1`。提供范围后，若没有任何可见变化或有像素落在范围外，脚本会拒绝该次导出。共享定义改动可能影响多个引用，优先修改工单指明的实例。正常字距和抗锯齿边缘也计入差异，请按实际版面留足空间。

补丁使用已有 ID 和局部原值。`child` 在目标内选择唯一后代标签。`ids` 同时处理原值相同的多个图元和图例。以下是结构示例。

```json
[
  {"id":"y-axis-label","field":"text","before":"Voltage","after":"Voltage (mV)","evidence":"工单第 2 行和表头 voltage_mV"},
  {"ids":["bar-a","key-a"],"field":"fill","before":"#112233","after":"#245579","evidence":"工单第 3 行的系列 A 配色"}
]
```

支持单一 text/tspan 文本和 fill、stroke、stroke-width、font-size、font-family、font-style、font-weight、opacity、stroke-dasharray。`before` 是当前行内声明或直接属性，未设置写 JSON null。复核继承、CSS 优先级和最终呈现。脚本记录原件哈希、补丁、受改 ID 和导出哈希。带完整映射的图稿修改后会重新核对，系列改色优先走配方修订。单独保留新版 SVG 时，仍会验证带关联属性的图例键与数据。外部 SVG 未携带关联时，`mapping_verified` 为 false，需要原表和人工复核。无 ID 或复杂依赖的图按[复核指南](review.md)处理。

## 结果清单

按工单写原始结构。顶层 `files`、`output_files`、`artifacts` 中的本地文件名、文件名列表、以角色为键的路径字典或带 `path` 的对象按输出目录解析。源材料定位放在契约对应的来源字段。标注 `status` 为 missing、failed、unavailable 或 not_applicable 的条目单列原因。额外的嵌套格式、网络链接和自定义字段仍需按原契约复核。生成目录和局部修订目录可分别用 `--artifact v1 --artifact v2` 核对，文件检查失败会保留已有的 result.json。
