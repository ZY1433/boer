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
| 公开作品链接 | 额外 5 | 发布本题目录后，将匿名可打开的真实地址写入提交根目录 GITHUB_URL.txt 第一行。当前交付为本地实现。 |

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

本地复现使用 Python 3.14、PyMuPDF 1.27.2.3 和 jsonschema 4.26.0。图中三种线条特征在预览可见。150 DPI 示例得到 1560 × 577 像素 PNG 和 748.5 × 276.75 点的单页 PDF。示例通过契约校验并写入 result.json。5 项回归测试通过；它们覆盖图稿生成、原图修订、错误证据和引用、分箱边界，以及契约和文件变动检查。

维护关系词表时同时检查主图和图例，修改布局时复测回路、分支和多区室。更新测试重点是可见行为、原图保真、证据定位及实际交付契约。复杂膜拓扑和连续数据映射需按当次工单扩展图元。PDF 引文自动核验依赖文本层，扫描图需要查看源页。科学判断、字体和密集图的标签遮挡仍需在实际预览中复核。
