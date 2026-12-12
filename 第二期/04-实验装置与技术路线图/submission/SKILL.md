---
name: apparatus-route
description: 从实验装置清单、方法段、连接表或原图生成和局部修改可编辑的装置图、工艺流程图、技术路线图。适用于需要核对具名端口、回流、步骤依赖、条件与原文定位，并交付 SVG、PNG、PDF 的科研绘图工单。
---

## 先保留工单，再读来源

读取原工单后，在全新的输出目录执行 `python -B /skills/weekly-skill/scripts/check_result.py --init /input/case.json /app/output/result.json`。这会先占好原工单字段，保留 partial 状态。载入素材后可直接在此目录运行 run.py。若已手工补写草稿，请另选空子目录出图，合并真实路径和复核结果。空数组、空对象、空串及 null 只为标示待填项。

读 /input/case.json、task.md、实际附件以及可用时的 environment/resources.yaml。记录 case_id、output_contract 的原始字段和类型、目标面板、尺寸、语言、分辨率、修改范围、需要逐项回答的问题。先在 /app/work 写一份规格。结合原图、图注和方法段判断什么是实物连接、操作依赖、检测信号、回流、结构装配。PDF 用 pdftotext -layout 定位，再看相关页的渲染图辨认接口和箭头。初稿和最终稿放 /app/output。按案例要求命名。

- 装置图从进料口沿主路追到每个出口，再逆向追查回流和旁路。区分两个同型号部件，保留真实标签、数量、管路介质、接口和条件。设备清单单独出现只能支持设备存在。连接方向不明时在 uncertainty 说明缺哪段材料。原图要求上下、套接、插入深度或局部放大时，按原几何在源图副本上画出这些关系。
- 流程图按方法段保留原步骤编号、并行与汇合、循环条件及终点。梳理“必须先做什么”再连 sequence。反复执行的条件画成有依据的回路。原文只有偏序时，用并排分支表示。
- 技术路线图把每一阶段的输入、方法和产物放在同一阅读单元里，标明哪个产物进入下一阶段，哪里出现可判定的里程碑。材料只给先后和并行关系时可用 `"layout":"stages"`，省略节点坐标，按原文填写依赖边，参考 examples/stages。需要同时画装置和路线时可交付两个同编号的面板并在图注中互相引用。
- 修改题先打开原生文件，查原对象、样式和关联图例。局部修改走下方 edit 分支。原生格式为 DOT、Draw.io 或绘图代码时，直接改原生副本并用现场工具导出。只有 PDF/位图时保留原件标识与页/区域，区分重建的矢量对象与保留的底图。复杂结构允许专门绘制 SVG，以材料精度和所需表达为准。

## 生成并复查

脚本位于本 Skill 的 scripts/，Harbor 的安装根目录为 /skills/weekly-skill。规格见 [字段与命令](references/interface.md)，可从 examples/loop.json 的结构开始。示例中的装置、数值和连接仅属于教学材料。

1. 为每个实体和每条边写 refs，对到原文件行、表键、PDF 页及引文或图面区域。数量、单位、分支条件和样品状态须归到具体元素。事实冲突时记录两处依据及受影响图元，能确定的部分先出图。简图可用十一种图元和具名端口，valve、mixer、exchanger 见 examples/conditioning。分流、合流优先画实际连接件或真实分支点。需要精细装配图时用原图几何或自定义矢量形状。
2. 新图用 nodes、edges。同一边有多个真实端口时用原名和独立位置分别连线，例如右侧两个出口可用 E 的 0.25、0.75 位置。图例会给出相应的起止端口。原材料有机器可读连接表时映射 connection_table，逐行检查端口、方向、重数和介质，并按边 ID 查 source_table.bindings 对回原表行。只有文字时据原文独立逐条核验，用页码、段落、短引说明为什么这条箭头成立。由同一规格回写的表不能充当独立证据。
3. 修改 SVG 用 original、changes，指定唯一对象 ID 或 XPath、属性、旧值、新值和来源。颜色变化要同步要求更新的图例。端口重接应同时更新可见线、箭头、端口元数据与来源账本。脚本的拓扑验证适用于本工具生成的新图；外来图按其原生几何逐条复核。处理复杂路径、CSS 或新增图元时可直接定点编辑原 SVG 树，并保存可复跑的脚本、原文件哈希和变更对象清单。
4. 运行 `python -B /skills/weekly-skill/scripts/run.py /input/case.json /app/work/recipe.json /input /app/output`。首次使用空输出目录，有其他产物或已有版本时选新的子目录，随后在 /app/output/result.json 使用正确的相对路径。脚本先落盘 partial 结果，再生成原生 SVG、来源账本、PDF、PNG 与验收记录。修正问题后写入新版本。在预算内优先保证读源、首版和一次实图复核。
5. 打开 PNG，沿线追到箭头尖端，核对两台同名设备、每条回流、条件、数值单位、图例及印刷尺寸下的文字。确认字体能显示实际中文和科学符号，检查 export-check.json 的版面问题、物理尺寸、DPI、PDF 字体与嵌入状态。需要自动强制验证字体时传 --require-font 和 --require-embedded-fonts。记录实际检查方式、结论和修正，说明哪些项仍需人工确认。
6. **完成 /app/output/result.json。** 脚本初稿保留 partial。根据真实工单补上原 output_contract 每个字段及指定类型，写入科学解释、证据位置、可编辑源与导出相对路径、此次变更、未解决项及真实状态。可在保持契约的前提下引用 provenance.json。材料缺失、科学判断不确定、执行失败分别说明。当档案与工单相符后依其约定更新状态。用 check_result.py 加所有实际交付件路径复核，文件检查之后再逐条核对工单要求。

带回路的长步骤图可按画幅折行或纵排，分支示例见 examples/retry。对照 topology-check.json 的 route_review 查看交叉和共线位置，查清实际分流、汇合与折返条件。原工单有最小字号时加 `--min-font-pt 数值`。检查导出报告 layout.warnings 与实际 PDF，文字过小时改布局或拆面板。成图复核会按原规格核对可见线条、图例和标注。局部修订本工具生成的图时，按整类流线改色用 flow-color，参考 examples/edit.json。核对 provenance.json 的 scope_check、原件与新图，确认未涉及的文字和对象保持原意。

已渲染的图用 scripts/finish.py 合并本次复核的 fields、验证文件哈希与原始合同，再写最终结果。先查看 draft-check.json 的 pending_fields，逐项补上有依据的内容。调用见 [字段与命令](references/interface.md)。

参考运行环境为 Python 3.10+、lxml、Pillow 和 PyMuPDF。可选 Inkscape 或 CairoSVG 提升复杂 SVG 的渲染兼容性，无 PyMuPDF 时需 Poppler 读取和渲染 PDF。离线时使用现场已有后端，预览失败则保留源图与实际错误。详细记录放在交付目录，正式得分与对照结果由平台提供。
