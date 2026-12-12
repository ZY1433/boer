# 第二期第 3 题 · 生物机制与通路图

可提交目录为 [submission](submission/)，入口为 [SKILL.md](submission/SKILL.md)。在 Harbor 中将该目录的内容置于 `/app/submission/`，由平台安装为 `/skills/weekly-skill/`。每次正式运行读取当次材料、生成可编辑源稿、PDF、PNG、要素证据、修改记录和 `result.json`。[官方题面](https://play.bohrium.com/challenge/challenge-83d4f050/guide)

## 分数应花在哪里

| 维度 | 分值 | 针对评测的实现与证据 |
| --- | ---: | --- |
| 实际效果 | 40 | 完成度和正确性各占 15。优先核对原论文分图、条件、靶点和方向；为每个图元绑定定位。检查 SVG、PNG 和 PDF，原稿修订保留原有图层。完整性和可核验性各占 5。 |
| 使用增益 | 25 | 其中质量占 15。相同材料下，端点词表、原值检查、分箱和图例共用的规则可减少改错和重画。可复核指标包括错边数、遗漏请求数、导出次数和改图耗时。实际差值须由平台同输入对照取得。 |
| 创新增益 | 15 | 科学判断由 Agent 完成。脚本将判断落实为带证据的对象，检查无效引用和穿过节点的路线，保留原 SVG 并校验修改前值。通过针对同一源图的局部修改验证保真性。 |
| 可靠体验 | 10 | 分别处理材料缺失、证据不确定和渲染失败。渲染失败后保存已生成的源图和错误，检测到旧值失效时阻止误改。 |
| 生态贡献 | 10 | 提供可复用的 [模型与修订接口](submission/references/model.md)、最小调用示例、依赖及行为测试。 |
| 公开作品链接 | 额外最多 5 | 提交根目录的 GITHUB_URL.txt 指向本题的[公开 Skill 目录](https://github.com/ZY1433/boer/tree/main/%E7%AC%AC%E4%BA%8C%E6%9C%9F/03-%E7%94%9F%E7%89%A9%E6%9C%BA%E5%88%B6%E5%9B%BE%E4%B8%8E%E9%80%9A%E8%B7%AF%E5%9B%BE/submission)，第二行指定 SKILL.md。附加分由平台核定。 |

最高可计 105 分。正式案例、基础 Agent 对照、跨重复表现由组织方生成；本地合成示例只检验行为。评测包含三例，每例每种条件运行三次，单次预算为 64 次模型请求、900 秒。先保存部分结果再做视觉和科学复核。[评分与运行约定](https://play.bohrium.com/api/challenges/challenge-83d4f050)

## GitHub 实现参考

- LibSBGN 的 schema 分别表达图元、弧及区室引用。本实现借鉴这种分离，增加原文定位、条件、不确定性和修订记录，输出可编辑 SVG。当前模板使用自己明示的作用图例。[LibSBGN / SBGN.xsd](https://github.com/sbgn/libsbgn/blob/master/resources/SBGN.xsd)
- CairoSVG 提供 SVG 到 PDF 和 PNG 的导出入口。保留矢量源与物理版面，只按指定 DPI 放大位图；本包随后重新打开产物检查。环境缺少 Cairo 时可使用 PyMuPDF。[CairoSVG 导出实现](https://github.com/Kozea/CairoSVG/blob/main/cairosvg/__init__.py) · [PyMuPDF](https://github.com/pymupdf/PyMuPDF)

## 本地复现与维护

在本题目录执行。需要 Python 3.10 或更新版本。

```bash
uv venv
uv pip install -r submission/requirements.txt
uv run --no-project python submission/scripts/pathway.py draw submission/examples/model.json --input-root submission/examples --out demo --dpi 150
uv run --no-project python -m unittest discover -s tests -v
```

示例图仅使用虚构实体，输出位于 demo。审核时打开图，沿 R 到 B 的无向结合线、B 到 S 的虚线抑制端点核对真实预览。打开 SVG 可修改文字与几何，audit.json 给出来源、尺寸、导出后端与状态。案例执行与本地环境应使用新输出目录。

![虚构示例的实际 PNG 导出，R 与 B 结合，B 对 S 的抑制作用待确认](示例预览.png)

本地复现使用 Python 3.14、PyMuPDF 1.27.2.3 和 jsonschema 4.26.0。150 DPI 简例得到 1560 × 577 像素 PNG 和 748.5 × 276.75 点的单页 PDF，并通过结果契约校验。

## 与 72 分提交版的同工单对照

[玻尔 155141](https://play.bohrium.com/api/attempts/155141) 正式得分 72。下表使用虚构的 [双反馈工单](submission/examples/feedback.txt)，在相同输入、150 DPI 和 PyMuPDF 后端下比较该版与当前本地版。旧脚本的 Git 树与归档提交包的 8 个脚本逐字节一致。

| 复核项 | 155141 版 | 当前本地版 |
| --- | --- | --- |
| 两条反馈线共享的水平线段 | 572 个 SVG 坐标单位 | 0 |
| 有独立 ID 的文本 | 0 / 32 | 32 / 32 |
| 用节点 ID 将 B 改名为 B (complex) | 编辑失败 | PDF 中可检索到新标签 |
| 修订图与原图像素差异 | 无修订图 | 1,357 个像素变化，节点范围外 0 个 |

从本题目录运行下列命令，使用一个新输出目录。对照需要含历史脚本的 Git 仓库。输出包括原稿、修改后的 SVG、PDF、PNG、审计文件及 comparison.json。字体和渲染后端可能影响像素总数。验收检查改动实际发生且局限于目标节点。

```bash
uv run --no-project python tests/revision_replay.py --out local-edit
```

## 密集分支与改图验收

以本地候选版 `fe6e596` 为基线，使用相同的虚构输入和 PyMuPDF 实际导出。下列指标只衡量本地绘图与修订行为。验收代码见 [test_pathway.py](tests/test_pathway.py)。

| 检查 | 改动前 | 改动后 |
| --- | --- | --- |
| 2 至 5 路分流再汇合，共 32 个关系标签 | PDF 文字框与节点相交 10 处 | 32 个均可检索，0 处相交 |
| 五路图宽度，96 DPI | 998 像素 | 1,173 像素 |
| 长标识和读数，96 DPI | 每侧分别越界约 14 和 8 像素 | 保持字号，均在节点内 |
| 组颜色被子图元覆盖 | 只有文字颜色改变，仍报告成功 | 列出覆盖组颜色的子图元，提示复核 |
| 激活箭头填错色或文字改成抑制 | 两者均未报告冲突 | 分别报告填色与关系文字冲突 |

局部修订工单要求把左侧标签由 Stage I 改为 Stage II，并把蓝色色块改成绿色。重新打开 SVG、PDF 和 PNG，确认色块为 `#337744`，右侧面板的 XML 和实际像素均保持原样。字体替换、复杂样式和跨分区分支仍需检查最终版面。

## 早期基线与公开论文验收

2026 年 12 月 11 日核对同一题号的公开记录，两次已知最高分均为 83.00，均来自 11 月 13 日。这是跨分站同题参照。这里的旧版为本仓库 `d59ffa9`，新版绘图器为 `1ee3f03`；下列对照只度量本地工单。[官方记录 73244](https://play.bohrium.com/api/attempts/73244) · [官方记录 73876](https://play.bohrium.com/api/attempts/73876)

固定模型、原始文件、渲染后端及 150 DPI，每个版本各跑两份合成工单及一份论文工单。每次均经 `draw` 导出 SVG、PNG、PDF，再用 `finish` 生成并校验结果。下面是直接从 SVG 的几何和 PDF 的文字框测得的差异。

| 检查 | 旧版 | 新版 |
| --- | --- | --- |
| 同一对节点的结合与修饰 | 两条路径重合 | 两条路径分开 |
| 上述两个 PDF 标签框的重叠面积 | 380.42 平方点 | 0 平方点 |
| 第三个节点挡住分支 | 穿过中间节点 | 自动绕开 |
| 论文图中转运线是否穿过其 PDF 标签 | 穿过 | 避开 |
| 转运缺少起止区室依据 | 导出后显示 rendered | 无方向虚线加问号，交付状态为 review_required |

论文工单取自 Yamaguchi 等的拟南芥 phyB-GFP 研究，只画连续红光下的核内累积。对照原版 PDF 第 6 页（印刷页 442）的图 8a–f 及正文，输入定位分别记录初始和光照后的观察；两个版本均打开同一文件、通过分页引文核验并输出 1188 × 971 像素 PNG。材料支持的科学结论在两版中一致。[原论文与图 8](https://pmc.ncbi.nlm.nih.gov/articles/PMC2185089/#F8) · [本地工单](tests/fixtures/phyb-fig8.json)

在本题目录，从 [PMC 开放存储](https://pmc-oa-opendata.s3.amazonaws.com/PMC2185089.1/PMC2185089.1.pdf) 获取 PDF，可用以下命令重放。输出包含 before、after、输入材料副本及 comparison.json。需要本仓库包含旧版提交的 Git 历史。单元回归共 9 项，另覆盖膜带两条边界与跨膜节点的实际位置、定位矛盾的失败路径及原图保真。

```bash
uv run --no-project python tests/acceptance.py --pdf source.pdf --out local-replay
```

维护关系词表时同时检查主图和图例，修改布局时复测回路、分支和多区室。复杂膜拓扑和连续数据映射需要按工单复核。PDF 引文自动核验依赖文本层，扫描图需要查看源页。自动避让使用近似文字框，最终字号、字体替换和密集图仍需在导出件中查看。

### 表格测量值验收

同一张合成表中，R 对照组为 0.25 nM，处理组为 2.50 nM。调整前，将处理组数值和 uM 单位误用于对照组时也能成功导出。当前版本通过实体与条件列定位唯一记录，缺列、重复匹配、抄错值和单位矛盾都会在写图前报错。原表中的 ND 保留为待复核，图例单独标识。可对照 [原始数据](submission/examples/readings.tab.txt) 和 [绘图工单](submission/examples/quantified.json)。

```bash
uv run --no-project python submission/scripts/pathway.py draw submission/examples/quantified.json --input-root submission/examples --out quantified-demo --dpi 150
```

回归测试还覆盖记录定位、数值与单位冲突、缺测、带引号的 CSV、阈值分箱、嵌套反馈、无编号文字修订、图例偏差与交付文件校验。
