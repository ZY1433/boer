---
name: paper-to-evidence-slides
description: 把论文或研究材料按给定听众、时长和真实 PPT 模板重组为可讲解的学术汇报，生成可编辑演示、逐条证据映射与实际导出预览。适用于论文转学术 PPT、组会和论文成果汇报。
---

## 在原案例上运行

读取 `/input/case.json`、实际的 `task.md`、材料清单和原件。确认听众、演讲语言、时长、页数或上限、必需页、模板、起始稿、目标软件、命名和原始 `output_contract`。先在 `/app/output/result.json` 记录正确 case_id 和真实的部分进度，保留契约要求的字段及类型。科学判断由正在读论文的 Agent 完成。脚本负责定位、排版和复核。

以下假设安装位置为 `/skills/weekly-skill`，工作目录为 `/app/work`。Python 3.11+；先试导入 pptx、fitz 与 jsonschema。已有环境可直接运行；需安装时用 `uv pip install -r "$S/requirements.txt"` 安装到工作虚拟环境。Office 导出用 LibreOffice Impress，需能找到 soffice 或通过 `--office` 指定。输入和脚本均可离线运行。

```sh
S=/skills/weekly-skill
mkdir -p /app/work /app/output
cd /app/work
python "$S/scripts/deck.py" inspect /input/实际论文.pdf /input/实际模板.pptx --out inventory.json
```

1. **读完整材料。** inventory 中每篇 PDF 按物理页、一篇 DOCX 按正文段落（含表格内段落）、文本按行、CSV/TSV 按逻辑记录定位。先浏览摘要、方法、结果、讨论和补充材料，回到图表核对图注、轴、单位、误差定义、样本数和比较条件。多栏文字顺序错误或无文本页时，直接渲染原页看图，记录实际辨认到的内容和区域。必要时用 pdftotext / pdftoppm / tesseract 辅助定位。
2. **把证据组织成演讲。** 写一句听众应记住的主结论，逆向找支撑它所需的最少证据，然后安排问题、关键设计、主要结果、解释和适用边界。按原案例限制合并或拆分。综述区分不同研究的结论，方法论文交代比较基线，实证论文保留组别、效应量及不确定性。保留原文对相关性、因果性及外推的限定。备注解释读图顺序、条件和到下一页的过渡。若模板要求封面/页脚，使用实际版式与配置值。
3. **制定页计划。** 写 `plan.json`，接口见 [页计划](references/plan.md)。为每个标题、正文要点和表格单元格绑定证据；备注里的额外事实也应能在本页证据中查到。给实证结果留足视觉面积。比较数值优先用原生表格；已发表图和公式可从原 PDF 裁取，保留图号、图例和文字说明。审核各页秒数总和及页数限制。
   当正文和图表报告不同数值时，回看原页确认行列、配置、指标与取整方式。若仍有冲突，在结果页或备注并列两处定位，说明本页采用哪处值，把待确认原因列入 uncertainty。若听众需要修改图中数据，用 `chart` 从有定位的单元格生成原生图及内嵌工作簿。只有图像时使用原图裁区。
4. **先建稿再导出。** 令 `R=/app/output/revision-1`，运行下面两条命令。模板可直接传 PPTX 或 POTX。时间紧时先把 PPTX 和证据映射表登记到部分结果。每次修订用新目录。同步更新 plan 的 changes，并在最终交付中只指向采纳的版本；若案例指定文件名，应按其要求安放。

```sh
python "$S/scripts/deck.py" build plan.json --out "$R"
python "$S/scripts/render.py" "$R"
```

5. **检查放映效果。** 打开实际 PNG 或 PDF，逐页读标题、数据、图注，核对模板固定对象、字体替换、图表字号、跨栏、重叠和留白。脚本会从导出件指定区域找正文、按单元格定位表格数据并探测图像。图例、轴标和真实读图含义仍需看图。发现问题优先改措辞、拆分或换版式，再生成一版。把原文直接支持、依据图像目读、换算及仍待核实的内容分别写清。
6. **回填原始契约。** 用案例原字段写 `final.json`，引用真实相对路径、页级主张和来源、运行状态、修改记录和剩余不确定性。保存可重放的最终 plan（保留路径相对于原计划的语义，移动时改为实际输入绝对路径）并记录最终模板、字体与软件版本。需要逐页大纲、金标准映射或讲稿时，从 evidence.json 的 pages 与 evidence 输出为案例指定格式。将其称为依据原件整理的核对表。执行下例时替换修订目录；为其他契约附件再加 `--artifact`。

```sh
python "$S/scripts/result.py" final.json --case /input/case.json --out /app/output \
  --artifact revision-1/presentation.pptx --artifact revision-1/presentation.pdf \
  --artifact revision-1/evidence.json --artifact revision-1/render.json
```

## 缺失与失败

缺原件、加密或无法辨认时，在结果中区分材料缺失、科学含义无法判断、运行工具失败；只呈现可支持内容。在扫描页可用目读记录绑定原页裁区；标记目读，复看预览，禁止估造柱高、样本数或显著性。缺模板时先交付可讲大纲与证据表；允许替代模板的案例可制作可编辑稿并标明差异。缺导出器时保留 PPTX、证据表和 render.json 中的错误，登记 partial。字库缺失时看实际 PDF 字体并核对字形。若遇不受支持的材料，可使用环境现有工具读原件，保留转换链、原件哈希和对应页。例子与复现命令见 [合成调用](examples/run.md)。
