---
name: draw-evidence-pathway
description: 从原论文、图注、数据表与改图工单生成或修订可编辑生物机制与通路图，核对实体、区室、作用方向和证据，导出真实 SVG、PDF、PNG 及案例结果。
---

# 生物机制与通路图

读取当前案例的 `/input/case.json`、随附 `task.md`、资源清单和实际材料。提取交付文件名、画布尺寸、分辨率、目标读者、必画内容、改图要求与原始 `output_contract`。以当次工单为准。脚本位于本 Skill 下的 `scripts/`。新建 `/app/work` 和 `/app/output`。先把实际 case_id、当前可确认的结果和缺口按契约保存到 `/app/output/result.json`，逐步补全。每个案例预算为 900 秒，尽早留下一版可编辑图。

## 从材料决定画什么

1. 打开原始文件。对 PDF 先按工单的图号、实体别名与图注定位，再打开对应页的图像，核对分图、实验条件、正文和图注。提取失败时用页面渲染或 OCR 回看原页。数据表读原值、单位、行列、条件及缺失标记。若有原图，检查 SVG 的 viewBox、图层、ID、文字、端点、已有图例和链接资源。
2. 写 `/app/work/model.json` 或 `edits.json`。每条实体、边和数据编码绑定具体材料与页/行/分图。实体记录类型、物种、状态、异名、定位中有依据的部分；同名基因、蛋白和复合物分别分配 ID。缺定位时用中性分组“定位未报告”。用不同状态节点表示同一分子跨区室转运。
3. 对每条边反读成一句“在该条件下，谁对谁做了什么”。抑制保留终点横杠，结合保留无方向连线；磷酸化、募集、转运写具体动作。表达变化、共定位或相关性不足以单独支持因果方向。论文提议的机制可画虚线并解释证据状态；矛盾证据记录条件和分歧。并行分支与反馈各自保留，反馈回到真实靶点。通用图元词表及 JSON 格式见 [模型与编辑接口](references/model.md)。
4. 真实区室用 `lanes[].kind="compartment"`，有来源的膜带用 `"membrane"`。原文明确跨膜的节点增加 `placement:"spanning"` 和 `placement_evidence`。检查转运前后两端的区室和依据；脚本会把尚无定位依据的转运画为带问号的虚线。核对最终图面上的端点、反馈标签和膜边界。分面、组织形态或指定连续色标等复杂构图可以在工作目录增加专用 SVG 图元，保留 ID、来源与可编辑文字，从最终 SVG 导出预览。

## 生成或就地修订

先对照工单列出必画的实体、关系、分支、反馈、图例项和必交文件。每项写下来源定位与预期图元 ID。初稿后用这份清单逐项检查漏画、方向和条件，尤其留意名称相同但区室、状态不同的实体。把仍需判断的项写进结果。贯穿多层的示例见 [双反馈模型](examples/feedback.json)。

脚本需要 Python 3.10+。优先使用环境已安装的工具。PyMuPDF 和 jsonschema 的本地复现配置见 `requirements.txt`，可用 `uv pip install -r requirements.txt` 安装到已激活环境。图稿导出还支持已有的 Inkscape 或 CairoSVG。运行时无需下载词表或访问外部数据库。

```bash
S=/skills/weekly-skill
python "$S/scripts/pathway.py" draw /app/work/model.json --input-root /input --out /app/output/figure --dpi 300
```

收到现成 SVG 和修改指令时，保留原稿并使用以下入口。脚本用相同后端与 DPI 渲染前后两版，比较实际像素。将路径和 DPI 改成工单的实际值。若要求初稿及修订稿，保留两个版本并分别记录哈希。

```bash
python "$S/scripts/pathway.py" edit /app/work/edits.json --input-root /input --original original.svg --out /app/output/revision --dpi 300
```

输出目录须为空。修订时选择新的目录，保留上次成果直至新版通过检查。非 SVG 的可编辑原稿优先用其原生格式编辑并保留原件，例如在 draw.io XML 内改对应单元格，另外导出 SVG，再从该 SVG 导出预览。若只有栅格原稿，保留原图和对齐的可编辑修订层，说明栅格部分的可编辑边界。外链图像在工作副本中内嵌，并登记原资源哈希。

## 看图、核对并交付

1. 先读 `audit.json`。按工单核对 `diagram.nodes`、`edges` 和 `legend` 中的起终点、关系、虚实线、定位和证据。遇到 `shares` 时查看重合的线，先释放非必要的 `via` 再调整折点。单个节点分流或汇合时，将平行支路放在同一分区的相邻列，按期望顺序列出。检查图宽能否适应目标版面。端点位置、填色或关系文字冲突时，对照来源修正模型并重绘。
2. 改图时按 [修订工单](examples/relabel.json) 核对旧值。若颜色写在内联样式里，填入样式中的旧色。看 `comparison.changed_pixels` 和 `changed_bounds_px`，局部改节点时检查 `outside_node_pixels`。批量修改逐项读 `comparison.change_checks`。遇到 `paint_overrides` 就核对具体子元素，防止只改变文字颜色。沿原稿并排复核指定区域和外围图层，确认改动符合工单。

- 打开最终 PNG 和 PDF，查看实际字号、中文和希腊字母、分图边界、回路、交叉及图例；在原稿上做局部修改时并排检查改动处及外围区域。SVG 中试改一个副本的标签并重新导出。把实际检查过的对象与结果记入案例结果。自动报告只覆盖记录的机器检查。若 `audit.json` 提示边穿过节点，调整列、分组或折点再生成。
- CSV/TSV 中的测量值按实体、条件和必要的重复编号唯一选行，在 `sources[].cell` 指定数值列和单位列，节点用 `measurement_source` 引用。标签与颜色由表中原值生成。检查 `audit.json` 中的实际记录号、列名、值、单位，并抽查阈值处的分箱。保留缺测代码和原因。原图语义与原论文冲突时，以工单指定的依据处理并登记差异。明确写出人工确认是已发生还是待确认。[带原表的示例模型](examples/quantified.json)
- 填写 `/app/work/result-draft.json` 的**实际契约字段与类型**、原 case_id、主结果、要素证据、图稿相对路径、修改记录、状态和未解决项。结果引用输出目录中真实存在的文件。严格 schema 限制附加字段时将详单放在附件并用允许的字段引用。按工单整理最终名称和位置。默认命名可用以下命令校验和写入。

```bash
python "$S/scripts/finish.py" --case /input/case.json --draft /app/work/result-draft.json --audit /app/output/figure/audit.json --output /app/output/result.json
```

编辑模式改用 revision 下的审计文件。校验检查 case_id、契约、成果路径及文件哈希。图稿路径相对于 result.json 所在目录，例如 `revision/figure.svg`。校验失败先修正引用、类型或版本并重跑。自然语言契约与其他工具产物按工单核实后写入并重读 result.json。分别记录材料缺失、科学判断待确认和工具失败。导出失败时保留已有 SVG、模型、审计、失败原因及受影响格式，按契约标记部分完成。

本地最小调用示例见 [示例输入](examples/notes.txt) 和 [示例模型](examples/model.json)。从本 Skill 根目录执行以下命令。示意输出为 `demo/figure.svg` 中的无向结合线和虚线抑制横杠，以及对应 PDF、PNG、模型和审计记录。示例是虚构素材，仅说明接口。

```bash
python scripts/pathway.py draw examples/model.json --input-root examples --out demo --dpi 150
```
