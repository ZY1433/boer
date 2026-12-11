# 接口与复现

## 复合图、反馈与来源核验

在已有关系图方案中附加以下字段，生成竖向排列、宽度相同的两个可编辑面板。也可用 panels 明列各面板；每个 schematic 子项提供自己的 nodes、edges 和拓扑布局或画布坐标。数据表路径相对本案材料目录。

```json
{
  "panels": [{
    "figure": {"type": "chart", "panel_label": "b"},
    "chart": {"kind": "bar", "data_file": "data.csv", "x": "condition", "y": ["signal"],
              "xlabel": "Mode", "ylabel": "Measured signal"}
  }]
}
```

柱图接受每类一行、单一数值列的 CSV/TSV，支持零和负数。数据行、显示值和柱形都保存在可编辑图与账本中。若需其它统计表达，走自绘流程，保留误差定义与原始数据。单独导出生成图使用 `export.py FIGURE.svg NEW_DIR --recipe RECIPE.json --sources INPUT_DIR`，核对各面板及关系。deliver.py 已传入这两个参数。

同一对节点的 activate 和 inhibit 分别提供不同的 condition，例如 `"condition":"low"` 与 `"condition":"high"`。条件须能在该边的原句、来源行或实看后的记录里定位。视觉引用用 page（物理页从 1 起）和 locator；看过原图后，在对应来源填写 visual_review，其 sha256 为当前原文件的 SHA-256，observation 记录实际看到的对象、方向和范围。仅定位但尚未核对时使用工单允许的阶段状态。

交付文件优先用 `{"$file":"svg"}` 等占位符生成引用。完整结果发布前会实际打开文件，核对常用格式字段及 editable_file 是否指向本次生成的对应文件。若合同给产物路径取了特殊字段名，在 delivery.json 的 artifact_fields 字符串数组中列出。检查失败时保留先前的阶段结果。

无环关系图可加 `"caption":{"text":"仅说明此条件下的输入关系。","refs":["method"]}`，输出可编辑的可见标题与图注。对于原始 TSV/CSV 直接列出关系的工单，在边的 refs 中引用选中行，另加 `"evidence_row":{"ref":"r1","columns":{"from":"source_id","to":"target_id","label":"role"}}`。用原表的实体键作为节点 ID，可显示其它名称。脚本逐字段比较方向和角色。正文或图中读出的关系须回原页检查；在账本中写下为何判定，不要自造表格充当独立证据。

## 按本案合同交付

编辑外部 SVG 时先查看原图声明的字体和原始 PDF 的实际字形。若要保持原字体，在 delivery.json 设置 require_font 和 require_embedded_fonts，核对 export-check.json 的 fonts 和 font_declarations_unconfirmed。字体名在 SVG 的内联 style 中也会被读取。PyMuPDF 可能替换外部字体；有硬性要求时选择环境中能嵌入目标字形的后端，例如 CairoSVG 或 Inkscape。

给 `deliver.py` 的 delivery.json 分别提供首次落盘的部分结果和验收通过后的结果。以下仅演示一份要求 status、figure、summary 的合同；按实际字段和科学材料改写。

```json
{
  "files": {"svg": "editable/panel.svg", "png": "preview/panel.png", "pdf": "print/panel.pdf"},
  "dpi": 300,
  "partial": {"status": "partial", "summary": "已定位材料，尚待核对导出文件。"},
  "result": {
    "status": "complete",
    "figure": {"editable": {"$file":"svg"}, "preview": {"$file":"png"}, "print": {"$file":"pdf"}},
    "summary": "在此填写对本案图中关系及其证据范围的实际判断。"
  }
}
```

case_id 自动使用 case.json 原值。文件占位符可嵌入对象和数组，支持 svg、pdf、png、recipe、provenance、export 六种角色。工单的自定义文件名写入 files；省略时使用默认名。partial 应按当前工单填写真实阶段状态和已知字段；没有依据的结果不要写成通过。可用 require_font、require_embedded_fonts 传递硬性字体限制。若需要真人复核或工单要求其它格式，在完成额外步骤前使用合同允许的阶段状态。工具不会代填科学结论。

Python 3.10+。优先使用评测环境已有的 Python 和工具。核心依赖 lxml，导出另需 Pillow；安装 PyMuPDF 即可完成 PDF/PNG 渲染与检查。机器已有 Inkscape 或 CairoSVG 时优先使用它们处理复杂 SVG。缺少 PyMuPDF 时提供 Poppler 的 pdfinfo、pdftoppm、pdffonts 也能检查并渲染 PDF，仍需一个 SVG→PDF 后端。JSON Schema 校验另需 jsonschema。图中文字涉及中文、希腊字母时以实际 glyph 覆盖和 PDF 预览选字体，可用 fc-list、fc-match 发现字体。需要安装指定字体时按该字体许可将文件安装到用户字体目录，再刷新 fc-cache。

本地可用 uv venv 创建环境，执行 `uv pip install lxml pillow pymupdf jsonschema`。本地验证版本为 Python 3.14.4、lxml 6.1.1、Pillow 12.2.0、PyMuPDF 1.27.2.3。脚本导出次序为 Inkscape、CairoSVG、PyMuPDF；用 --backend 选择已安装的后端。每次命令写入新版本目录，已存在同名目录时报错，换目录后重试。Harbor 里无需联网下载示例或访问 GitHub。

## 可运行的最小示例

以下例子是虚构的光学装置。输入 plan.txt 两行说明光路和外壳，components.csv 定义三个组件及其分类。以下命令在 Skill 根目录执行，使用新的 demo 目录。

```sh
python scripts/figure.py build examples/bench.json examples demo/v1
python scripts/export.py demo/v1/figure.svg demo/print --dpi 300
cp examples/edit-request.txt demo/
python scripts/figure.py edit examples/revision.json demo demo/v2
python scripts/export.py demo/v2/figure.svg demo/revised-print --dpi 300
```

Windows 可用 Copy-Item 完成第三行。示意输出为 demo/v1/figure.svg、recipe.json、provenance.json 和 demo/print 下的 figure.pdf、figure.png、export-check.json。图中光源指向样品，随后光线抵达探测器；外壳包围样品和探测器。示例宽 170 mm，300 DPI 对应约 2008 像素。v2 将样品组透明度改为 0.75，记录其旧值与请求所在行。实际工单改用真实材料根目录、目标输出路径、字体和尺寸。

## 绘图配方

以 examples/bench.json 作结构参考。case_id 从实际输入复制，title 写图的科学主题。canvas 为 SVG 用户坐标的宽高，width_mm 是印刷宽度，高度按比例计算。font 是绘图字体。图片中需要的子图编号、条件说明和图注由工单决定。

| 字段 | 约定 |
| --- | --- |
| sources | 每个证据键含 file，相对材料根目录。UTF-8 文本用 lines 的 1 起始闭区间，可加 quote 核实原句。CSV/TSV 用 select 的列名、主键值，两者都是字符串，且只能匹配一行。PDF、Office、图片用 locator 指明页、面板、单元格、图层或区域，由 Agent 打开核对。 |
| groups | 可选分区对象，含 id、label、box、refs。box 为左上角 x、y 和宽、高。嵌套结构复杂时用原生 SVG 组；科学依据写到账本。 |
| nodes | 含唯一 id、box、lines、refs。每一行可用文本或绑定对象 {"source":"证据键","column":"列名"}。group 指向可选外框，size 控制字号。保留单位和上下标，不足宽度时调整框或换行。 |
| edges | from、to 指向已有节点，id、kind、refs 必填。flow、sequence、activate 画方向箭头，inhibit 画 T 形端，associate 画无向线。用 label 和 label_xy 明示不同有向语义、条件和推测程度，via 可指定一串中间坐标绕开第三节点。多个不同语义共用箭头时逐条标词。 |
| palette、legend_xy | 节点 category 支持表格列绑定。palette 将类别原文映射为颜色，legend_xy 为纵排图例的首行位置。类别名同时标注颜色的含义。新类别缺配色时补充映射后重绘。 |
| uncertainty | 逐项记录未确定的内容及受影响图元。 |

每一 refs 指向 sources 中的证据键。表格绑定键也要列入该图元 refs。关系标签应对应边的证据。groups 和 edges 的 label 是字面文本。需要从数值列绘制连续比例时，编写本案的尺度变换，在账本写明公式、单位、范围和源列。

## 编辑、导出与交付

edit 读取 recipe.original 指定的原 SVG。changes 中每项指定 id（或唯一 xpath，s 表示 SVG 命名空间）、field、before、after 和 refs。#text 修改叶文本，属性名修改属性，before 为 null 表示原属性不存在。生成器给节点第 1 行文字的 ID 为“节点ID.text.1”。指定实际源的图元，不依赖模板中的名称。局部编辑保留原有 XML 树，普通外接栅格图嵌入原始字节，并在账本记录哈希。复杂链接、字体 CSS 和不可拆的栅格文字需另行处理。失败时输出错误位置，可以修正来源、旧值或定位后重试。

export-check.json 保存成功后端、尝试失败原因、图宽高、像素数、DPI、颜色模式和字体记录。--require-font 按 PDF 字体名称检查，--require-embedded-fonts 检查枚举到的所有字体是否嵌入。需要混合字体时逐字体查看清单，再复核预览中的字符。RGB 是像素模式；严格色彩配置另查 ICC。脚本可查到纯色空白图，局部漏画要靠预览与原图对照。

```sh
python /skills/weekly-skill/scripts/check_result.py /input/case.json /app/output/result.json v1/figure.svg print/figure.pdf print/figure.png v1/provenance.json
```

用本案实际路径替换以上文件名，并逐个列出本案交付物。脚本识别 JSON Schema、扁平字段映射和字段名列表。若工单使用文字性约定或其他结构，读原始约定并按字段与类型自行验证。运行状态、科学含义、视觉质量和来源定位需要独立核查。

## 数值定位与版式修复

- **引文粒度。** 文本可用 `{"file":"notes.txt","lines":[3,3],"quote":"The lamp operates at 520 nm."}`，PDF 可用 `{"file":"paper.pdf","page":3,"quote":"…"}`。PDF 页码从 1 起，引句在所标页经空白归一化后须唯一。表格支持自带单位的单元格、列头里的单位（如 wavelength_nm、value (nm)）及所选行的 value/unit 列。给不同条件分配不同证据键。
- **读数核对。** 拒绝无法在图元引用中找到的数值或常用单位组合。程序支持科学计数法、千分位和常见长度、时间、质量、体积、摩尔浓度的等值换算。换算记录同时保留原读数。原文仅有图像区域时，报告标为 review。复杂推导、自定义单位、一个引句里的多个量与变量的对应关系，需要作者核对并给出依据。
- **其他编辑器的 SVG。** 准备映射文件，例如 `{"case_id":"example","original":"rev.svg","sources":{"s":{"file":"notes.txt","lines":[3,3]}},"elements":{"lamp":["s"]}}`。执行 `python scripts/audit_svg.py map.json materials reports/quantity-audit.json`。elements 使用 SVG 中真实的文字或父级 ID；已有 data-sources 的元素可沿层级继承。脚本检查原生文字（含 tspan），输出 checked、review 或 issues。遇到后两者时会返回非零。位图或转曲文字须在原始图层或原文中核对。
- **字框与连线。** build 为长节点标签选择换行及字号，min_font_pt 设置自动缩字号的下限（默认 6.5 pt，以初始字号为上限）。图元 ID 和排版后各行记在账本或 SVG。若空间不足，命令会指出应扩宽的节点。export 使用 PyMuPDF 字形范围或 Poppler 的 pdftotext -bbox-layout，核对文字与页面边界及文字间重叠。对本生成器的简单节点框和折线路径，还检查文字超框与连线穿字。带变换的复杂对象需要查看最终渲染图。非零退出时仍保留已渲染的预览和问题坐标。缺少 PyMuPDF 的环境也需安装 pdftotext。
