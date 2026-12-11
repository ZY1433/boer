# 接口与复现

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
