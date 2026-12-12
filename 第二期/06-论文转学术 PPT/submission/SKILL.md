---
name: paper-to-evidence-slides
description: 把论文或研究材料按给定听众、时长和真实 PPT 模板重组为可讲解的学术汇报，生成可编辑演示、逐条证据映射与实际导出预览。适用于论文转学术 PPT、组会和论文成果汇报。Create or adapt a template-bound academic talk from a research paper with editable slides, speaker notes, evidence and rendered previews.
---

## 在原案例上运行

读取 `/input/case.json`、实际的 `task.md`、材料清单和原件。确认听众、演讲语言、时长、页数或上限、必需页、模板、起始稿、目标软件、命名和原始 `output_contract`。先在 `/app/output/result.json` 记录正确 case_id 和真实的部分进度，保留契约要求的字段及类型。科学判断由正在读论文的 Agent 完成。脚本负责定位、排版和复核。

以下假设安装位置为 `/skills/weekly-skill`，工作目录为 `/app/work`。Python 3.11+；先试导入 pptx、fitz 与 jsonschema。已有环境可直接运行；需安装时用 `uv pip install -r "$S/requirements.txt"` 安装到工作虚拟环境。Office 导出用 LibreOffice Impress，需能找到 soffice 或通过 `--office` 指定。输入和脚本均可离线运行。

```sh
S=/skills/weekly-skill
mkdir -p /app/work /app/output
cd /app/work
python "$S/scripts/prepare.py" /input/实际论文.pdf --template /input/实际模板.pptx --out draft
cd draft
```

把命令中的示意路径替换为真实输入。补充材料可紧跟论文传入。若听众、最终页数或时长写在任务说明中，按原要求加 `--audience`、`--slides`、`--seconds`。指定修改起始稿时用 `--template 实际起始稿.pptx --fill`，检查与目标母版的一致性。只需单独检查材料时，可用 `deck.py inspect 文件... --out inventory.json`。

1. **从原件选材。** 先读 brief.json 的交付契约、版式槽位和待处理项。PDF 的 reading.json 按来源给出图表索引 exhibits，以及问题、方法、结果和适用边界的候选短引 passages。每类最多五条，只用来定位。先找作者的核心结果和可能改变解释的一条限制，回查摘要、方法、讨论、图注和补充材料，剔除相关工作、背景数据和跨栏拼接。首次讲数值时交代对象、条件、单位、比较基线或误差。分开说明直接测量、换算和模型推断。

   对照 inventory.json 和原件核准证据位置。PDF 按物理页，DOCX 按段落，文本按行，CSV/TSV 按逻辑记录计数。可复制核准的候选到 plan.evidence 并以短 ID 引用。图注框 caption_box 只标示文字，图像用 crop。多栏顺序错误、无文本层或索引缺漏时，直接查看原页并补录位置。逐幅核对面板、样本、坐标轴、单位和误差定义。
2. **把证据组织成演讲。** 写一句听众应记住的主结论，逆向找支撑它所需的最少证据，然后安排问题、关键设计、主要结果、解释和适用边界。按原案例限制合并或拆分。综述区分不同研究的结论，方法论文交代比较基线，实证论文保留组别、效应量及不确定性。保留原文对相关性、因果性及外推的限定。备注解释读图顺序、条件和到下一页的过渡。若模板要求封面/页脚，使用实际版式与配置值。
3. **补全页计划。** 编辑生成的 `plan.json`，字段见 [页计划](references/plan.md)。按指定必需页重排 role 和时间。标题写成本页可验证的主张，正文保留最有解释力的细节。给标题、要点、表格和讲稿新增事实分别填 refs。讲稿的 emphasis 说明要看哪里，backup 回答最可能的追问，transition 连接下一页或收束讨论。只读一遍全部标题，检查是否能讲通问题、方法、关键结果和适用边界。

   比较数值优先用原生表格。对有文本层的表可执行 `python "$S/scripts/deck.py" locate 论文.pdf 数值1 数值2 --page 物理页 --out hits.json`，逐项看原页行列，选出与条件相符的 cell_box。用 comparisons 记录升降两端的证据。已发表图和公式优先从原 PDF 裁取，保留图号、图例和单位。避免仅凭裁图非空就断定选对了区域。
   当正文和图表报告不同数值时，回看原页确认行列、配置、指标与取整方式。若仍有冲突，在结果页或备注并列两处定位，说明本页采用哪处值，把待确认原因列入 uncertainty。若听众需要修改图中数据，用 `chart` 从有定位的单元格生成原生图及内嵌工作簿。只有图像时使用原图裁区。
   若模板允许强调样式，给单个结论的 text 块加 `"focus":true,"cite":["本块的证据ID"]`，把重点、解释和来源在原占位符内分层显示。优先让结果页直接展示比较条件和数字。对简短表格可加 `"center":true`。限定样式时保留原模板。详细定位仍写进备注与证据表。
4. **先建稿再导出。** 令 `R=/app/output/revision-1`，运行下面两条命令。模板可直接传 PPTX 或 POTX。时间紧时先把 PPTX 和证据映射表登记到部分结果。每次修订用新目录。同步更新 plan 的 changes，并在最终交付中只指向采纳的版本；若案例指定文件名，应按其要求安放。

```sh
python "$S/scripts/deck.py" build plan.json --out "$R"
python "$S/scripts/render.py" "$R"
```

   **试讲。** 先打开 rehearsal.json，按 spoken 连读每页。它从重新打开的备注取出演讲和过渡，答疑和来源另存。对 over_budget_pages 先缩短讲稿，short_cue 则检查是否缺了解释。读图时给听众留出停顿。全稿有余量且允许调整单页时间时，可用 [试讲与重新分配](references/plan.md#试讲与重新分配) 生成新计划。时长估算、语音试读、真人试讲要明确区分。

5. **检查放映效果。** 对照 outline.json 的主张、讲稿及 review 列表，逐条回到原图或表格，核清异名、重复值、比较方向和单位。打开实际 PNG 或 PDF，逐页读标题、数据、图注，核对模板固定对象、字体替换、图表字号、跨栏、重叠和留白。对图幅太小、裁错面板、长标题溢出等情况，调整内容或换版式，再生成一版。把原文直接支持、依据图像目读、换算及仍待核实的内容分别写清。科学上不能确认的判断须降级表述或移除。
6. **回填原始契约。** 用案例原字段写 `final.json`，引用真实相对路径、页级主张和来源、运行状态、修改记录和剩余不确定性。保存可重放的最终 plan（保留路径相对于原计划的语义，移动时改为实际输入绝对路径）并记录最终模板、字体与软件版本。需要逐页大纲、金标准映射或讲稿时，从 evidence.json 的 pages 与 evidence 输出为案例指定格式。将其称为依据原件整理的核对表。执行下例时替换修订目录；为其他契约附件再加 `--artifact`。

```sh
python "$S/scripts/result.py" final.json --case /input/case.json --out /app/output \
  --artifact revision-1/presentation.pptx --artifact revision-1/presentation.pdf \
  --artifact revision-1/evidence.json --artifact revision-1/outline.json \
  --artifact revision-1/rehearsal.json --artifact revision-1/render.json
```

## 缺失与失败

每次失败先看脚本报出的页码、引文 ID 或单元格。双栏引文仍找不到时，对照原 PDF 修正连字符、页码、拼写和分栏顺序，保留足以支持该主张的上下文。若版式缺少占位符，按原件指定唯一 shape_name 或写明额外文本框的理由。留足时间生成和查看一次最终导出。完成状态要求案例、PPTX、证据映射和 PDF 同版，渲染未通过时先记录 partial 和已验证附件。

缺原件、加密或无法辨认时，在结果中区分材料缺失、科学含义无法判断、运行工具失败；只呈现可支持内容。在扫描页可用目读记录绑定原页裁区；标记目读，复看预览，禁止估造柱高、样本数或显著性。缺模板时先交付可讲大纲与证据表；允许替代模板的案例可制作可编辑稿并标明差异。缺导出器时保留 PPTX、证据表和 render.json 中的错误，登记 partial。字库缺失时看实际 PDF 字体并核对字形。若遇不受支持的材料，可使用环境现有工具读原件，保留转换链、原件哈希和对应页。例子与复现命令见 [合成调用](examples/run.md)。
