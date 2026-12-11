---
name: revise-academic-slides
description: 按论文、数据和模板生成可编辑学术 PPT，或定点修订给定起始稿中的文字、表格、图和备注，交付页级证据、逐页渲染与版本差异。适用于组会、答辩和评审汇报。
---

读取实际的 `/input/case.json`、task.md、材料原件和环境资源表。记下 case_id、原始 output_contract、听众、时长、页数、必需页、模板、起始稿和允许改动的范围。先在 `/app/output/result.json` 写入已有字段和真实的部分进度。案例给定文件名和字段类型优先。以下令 `S=/skills/weekly-skill`，在 `/app/work` 内执行，最终版本放在 `/app/output`。Python 3.11+，可先试现有环境，缺包时用工作区虚拟环境和 `uv pip install -r "$S/requirements.txt"`。导出需要 LibreOffice Impress，可用 `--office` 指定可执行文件。

**从实际材料决定每页讲什么。** 用 inspect 扫描整篇论文、模板和数据，再读图注、方法、结果及限制。按听众写一句要解决的问题和一句有证据支持的回答；按时间决定哪些条件必须上屏、哪些进备注。对照实验保留比较组和误差定义，综述保留不同研究的归属，理论推导说明假设。父稿中的旧数字只用于定位。对同一结论检查方向、分母、适用条件及原文措辞；把冲突或仅凭目读的判断写进 uncertainty。

```sh
python "$S/scripts/deck.py" inspect PAPER.pdf TEMPLATE.pptx DATA.csv --out inventory.json
```

**编辑已有稿。** 用真实起始稿做父版本，比较指定模板与父稿的母版、版式和字体。局部修改沿用已有对象；如果任务另要求整体换模板，应按指定模板生成，并逐页核对和记录迁移。先生成对象清单，按页码、形状 ID 和旧值制作 [修订计划](references/edit.md)。对只需压缩措辞、纠正数值、翻译、换受众或更新备注的页，定位受影响的段落。结果页需要插图时，用实际槽位放原 PDF 裁区、原生表格或有原始数据的原生图表。每条改动附来源与理由，每页记录讲解角色、主张、证据和秒数。已有备注可局部修改；缺备注时补写读图顺序、解释和过渡。

```sh
python "$S/scripts/revise.py" inspect START.pptx --out objects.json
python "$S/scripts/revise.py" apply edit.json --out /app/output/r1
python "$S/scripts/render.py" /app/output/r1
```

**按模板新建。** 无起始稿且要求生成时，按 [生成计划](references/plan.md) 选择真实 master/layout/slot，编写每页 role、标题主张、要点、图表、notes 和 seconds。表格按真实单元格绑定，按要求在页面或讲稿保留图表编号；只有位图可读时保留原图，不估算原始数据。执行 `python "$S/scripts/deck.py" build plan.json --out /app/output/r1`，然后同样运行 render.py。生成示例和完整的修订示例在 [examples/run.md](examples/run.md)。

**输出检查与回填。** 可编辑稿一旦生成就登记到部分结果。打开 PDF 或逐页 PNG，读一遍主张、关键数、原图图例、表头与单位，检查裁切、漏字和字体替换，确认讲解能在时限内完成。编辑模式的 render.json 给出父版与修订版逐页像素差异范围；仅改备注时投影应一致。evidence.json 保存逐页证据和实际修改的包内部件，replay.json 可用于重放。第二轮以采纳版本为新的 parent，重新 inspect 并绑定哈希。回退时选择前一目录的整套 PPTX、映射和 PDF。

从 CSV/TSV 插入图表时，用 category_column 指定原表组名列，用系列的 value_column 指定测量列。对照 chart_points 逐点确认图中的组名、图例、数值及原始记录。使用翻译标签时检查译名与材料组别是否一致。遇到 category_check 为 review 或 value_column_matched 为 false，回原表或论文图注复核相应的组名或指标，将仍有疑问的项写入 uncertainty。[图表接口与示例](references/plan.md)

缺原件、材料无法判读和工具运行失败分别说明。遇到受保护或合并的特殊对象、组合内图形、混合公式或超出脚本能力的改动，保留可核实的部分，说明哪一页需要原生编辑。导出失败保留 PPTX、evidence.json 和 render.json 中的错误；渲染有问题先改实际来源或版式再生成新版本。根据剩余时间先完成要求的交付，不循环做无变化的导出。

依实际契约填写 final.json，包括原 case_id、主结果、相对产物路径、来源、状态、版本记录和不确定性。所需页级核对表可从 evidence.json 的 pages 与 evidence 展开。将实际存在的文件逐一传入最终检查；只有实际通过且经目视复核的版本可标为完成。

```sh
python "$S/scripts/result.py" final.json --case /input/case.json --out /app/output \
  --artifact r1/presentation.pptx --artifact r1/evidence.json --artifact r1/replay.json \
  --artifact r1/presentation.pdf --artifact r1/render.json
```
