# 实验装置与技术路线图 · 郑大第二期第 4 题

参赛包在 [submission](submission/SKILL.md)。执行 Agent 读原材料并判断设备、连接与步骤。脚本把规格变成可编辑 SVG、真实 PDF 和 PNG，核对表格、箭头及导出尺寸。已有 SVG 可以按对象 ID 修改，记录旧值、新值与原件哈希。[同题作品比较与评分策略](同题比较与评分策略.md)

![合成水过滤回路，F1、F2 进料，R1 回流，F3 收集](水过滤回路示例.png)

## 本地复跑

在本目录使用以下命令，demo-output 需为空目录。依赖写在 pyproject.toml。Harbor 只需 submission 内的文件，安装和现场调用见 [接口说明](submission/references/interface.md)。

```sh
uv run python -B submission/scripts/run.py submission/examples/case.json submission/examples/loop.json submission/examples demo-output --dpi 300
uv run python -B -m unittest discover -s tests -v
```

## 与玻尔提交 155139 的本地对照

2026-12-12 用上次上传的 23 份资源做基线，对应 [2df076c](https://github.com/ZY1433/boer/commit/2df076cd5c066bfb44ebe6010ac3a0b9471e194a)。平台对该版本的正式总分为 72.6667。本轮比较使用合成材料和本地 PyMuPDF，两个版本分别启动独立的 Python 进程。安装依赖后，从本题目录执行下列命令。第一个参数指向旧版 submission，第二个参数为新输出目录。

```sh
uv run python -B tests/compare_versions.py /path/to/old/submission comparison
```

四条路线均为 180 mm 宽，使用相同的节点名、依赖及字体。脚本从 PDF 读取每个 Phase 编号的实际字号，逐项比较原始依赖及保存的边，保留前后 SVG、PDF、PNG、预览及 comparison.json。

| 步数 | 旧版编号字号 | 新版编号字号 | 新版行数 | 两版核验通过的依赖数 |
| ---: | ---: | ---: | ---: | ---: |
| 3 | 9.60 磅 | 9.60 磅 | 1 | 2 |
| 5 | 5.62 磅 | 9.60 磅 | 2 | 4 |
| 8 | 3.46 磅 | 9.60 磅 | 3 | 7 |
| 10 | 2.76 磅 | 9.60 磅 | 4 | 9 |

两版均接受原始水回路图。对同一张图每次只改一处，旧版检出 4/10，新版检出 10/10。新增检出的六类是设备位移、隐藏进料、可见回流虚线缺失、设备名被替换、颜色错误和图例错误。图面核对适用于工具生成的 SVG，调用时应提供与该版成图对应的规格。对外来图仍须查看预览确认科学含义。

独立修改测试中，新版将可见泵名和 SVG 标题一起更新，并拦截了只剩起点的回流线。两版都接受正确的数组字段，新版拒绝以字符串和 null 冒充数组。脚本使用相同的试验输入，未覆盖官方隐藏案例和 Agent 阅读材料的准确性。

## 同图对照

将正常图及四份各改一处的副本，交给 Xiasts v8 的静态 SVG 检查函数和本实现的 verify_topology。后者同时读取原始连接表与绘图规格。对照针对两个检查器的职责，双方完整 Agent 均未参加这组实验。[Xiasts 固定版本](https://github.com/Xiasts/zzu-p2-04-experimental-workflow-v8-skill/blob/906e2f798dee162bc06016513877b0ff3421a051/scripts/fig_eye.py)

| 合成输入 | Xiasts 静态几何检查 | 本实现 |
| --- | --- | --- |
| 正常图 | 通过 | 通过 |
| 只把 F1 箭头掉头 | 无报警 | 报 F1 箭头尖端偏离目标接口 |
| 只删除 R1 回流连线 | 无报警 | 报成品连接集合与规格有差异 |
| 引用未定义的 SVG 标记 | 报悬空引用 | 报未解析引用 |
| 仅将 SVG 中 F1 的来源改成 F2 | 无报警 | 报 F1 的来源与绘图规格不同 |

可下载上述固定版本的 fig_eye.py 到本地，使用下面的命令重做对照。第三方代码仅用于开发对照，参赛包运行独立。

```sh
uv run python -B tests/compare_checks.py demo-output/figure.svg /path/to/fig_eye.py
```

## 两个同侧出口的成图对照

取同一过滤装置、具名端口和有向管线，约定 R1 回流、F3 收集均从过滤器右侧引出，分别位于距顶边 25% 和 75% 处。将它们适配到两个渲染器各自的接口，并从各自实际生成的 SVG 读取折线起点。Richard-He 的 panel_device 会按拓扑自动排布设备，能在框内列出接口名；其接口信息没有驱动同侧出线的位置。我们初次发布的 e6e1056 则限定每边一个中心端口，无法表达这份工单。[公开渲染器固定版本](https://github.com/Richard-He-happy/bohr-p3-week3-portfolio/blob/4d3a7be662c7269a029c8ac7be9d1c17e31db322/graphics-04/scripts/svg_export.py)

| 读自成品的起点 | Richard-He | 本次实现 |
| --- | --- | --- |
| R1 距设备顶边 | 50% | 25% |
| F3 距设备顶边 | 50% | 75% |

两图采用各自的尺寸和布局。上述比例以各自过滤器高度归一化。本实现的成品图例列明两条流线的源、目标端口；独立重读 SVG 能定位出口互换。可将固定版本的 svg_export.py 保存在本机，用 `uv run python -B tests/compare_outlets.py /path/to/svg_export.py` 复跑。[对照脚本](tests/compare_outlets.py)

## 无坐标的技术路线

使用 [校准路线示例](submission/examples/stages/recipe.json) 的四个节点与四条原文依赖，e6e1056 在节点缺少 box 时停止。本次使用 layout=stages，自动排成三列，同列呈现两条独立分支，最后汇入一个里程碑。执行 Agent 可直接填写依赖及真实条件，输出规格保存生成的框位置。装置方位、原图局部修改等有物理约束的任务可继续指定坐标。[调用说明](submission/references/interface.md)

## 验证记录

- 水过滤教学例实际导出 180 mm 宽 PDF 和 2126 × 1449 像素、300 dpi 的 RGB PNG。PDF 的 Helvetica 与 Helvetica-Bold 均已嵌入。确认了 4 个部件、4 条连线、回流方向、不同线型及图例。包外的预览来自本次导出。
- 独立试用从英文方法段绘制校准技术路线。捕获参考图像后，平场校正与曝光日志提取并行；两者都有输出才发布记录。试用暴露长标签需要手工拆行，修复后重新运行，原长句自动换行，导出 2126 × 1074 像素、300 dpi PNG，4 条依赖连线与 PDF 文本均通过布局检查。
- 21 项自动测试通过。覆盖双出口错接、曲面端口、错引表行、成图来源漂移、无坐标的并行路线及固定节点、长路线折行、实体可见性、编辑范围、原始工单草稿、类型校验和包限制。
- 本地能验证输入表和成品几何。仅凭方法段或论文图注判读方向、判定分支条件，以及异构原图的编辑质量，仍取决于执行 Agent 对材料的理解。官方增益与排名须由平台固定案例决定。
- 2026-12-11 发布 e6e1056 后，参赛目录与 SKILL.md 匿名访问均返回 HTTP 200。
