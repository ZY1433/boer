---
name: adapt-research-slides
description: 将论文、研究图表或已有学术汇报迁移到指定的 PowerPoint 模板。适合固定页数和时长、要求真实母版继承、原生图表保全、逐页溯源和可编辑交付的任务。
---

# 学术汇报模板适配

## 从原件建立页计划

读取 `/input/task.md`、`/input/case.json`、实际材料以及环境提供的资源清单。将 case_id、交付文件名、听众、时长、页数、保留项和 output_contract 从原任务抄到工作记录。按内容识别模板与起始稿，标明两个文件各自的路径。工作目录用 /app/work，最终结果用 /app/output。平台给每案 900 秒、64 次模型请求，先留存指出已取得证据和缺件的 partial 结果，优先完成整册，然后做局部修订。

从真实文件直接生成可编辑草案。多个研究材料各用一次 --source；无起始稿时省略 --start；直接填已有模板页时加 --fill。命令只创建新文件。

```bash
S=/skills/weekly-skill
python -B "$S/scripts/prepare.py" --case /input/case.json --template <实际模板> --start <实际原稿> --source <实际研究材料> --out /app/work/plan.json
```

prepare 自动读 case.json 同目录的 task.md，其他位置用 --task 指定。先确认任务要求的是哪些图表。若任务里还列了示例或排除项，可传 --focus "表 3 图 5" 限定本次候选排序，仍要覆盖原任务的全部要求。先检查 draft_review.unresolved，再核对 requested_visuals 中的题注。discussion_refs 单列正文讨论。图表缺失、重号、分面不清时，回原件消歧后再引用。

有原稿时，逐项核对 draft_review.object_matches 中的原对象和候选短引。关键词相似只帮助找位置。用原文确认实验组、数据集、单位、分母、精度和比较方向。仅有原稿时标明缺少独立核验材料。保留有用的原备注，补写遗漏的讲稿。仅有论文时，先将正文短引改写成主张，再补标题、方法条件和限制。有 visual_options 时打开对应 PDF 页，核对图号、面板、轴和图例后填写 crop。结合听众和时长调整每页 seconds。

需要详查多母版、槽位几何、主题字体或来源全文时，用 `python -B "$S/scripts/deck.py" inspect <待检查文件> --out /app/work/inventory.json`。逐页对照模板样例核对标识、分隔线、页脚和页码。程序可保留所有样例页共有的静态页边元素。只在个别页出现的标识须单独处理。若要求严格沿用特定字号，请核对草案的 pt 和 changes。布局较窄时优先选宽栏、缩短标题或将细节移入备注。

## 写入真实模板

把全册标题连读一次，应能讲清研究问题、方法如何回答问题、比较得到什么结果，以及结论适用到哪里。标题写了比较结果，正文就补充比较条件、如何读图或适用范围。结果页在正文或图注标明原图表号，完整定位放在备注和 page_map。双栏 PDF 的跨行原引可用页内 pdf_block 核对，表格测量值可直接核对 cell_box。每页填 title、refs 和口播，在备注讲清限制或下一页的转折。核对听众、总页数、各页 seconds 与演讲总时长。把改写或删减理由写到对应原对象。字段与可运行样例见 [计划接口](references/plan.md) 和 [原稿迁移示例](examples/make_transfer.py)。

- **有独立起始稿**。填写 starting_deck 和 template 的实际路径及哈希。每个原生图、表或图片用 native block 指向原页和 shape id，选择目标槽位并引用原始研究证据。复制图表部件、嵌入工作簿、误差线、图像裁切或合并格。将改写的文字与原对象配对并写明原因，标明原备注去向。确认原稿中每个有意义的对象都有去向。判断科学正确性时按原论文核实原稿中的数字，发现冲突先记录并按案例要求更正。
- **由论文新建**。模板载入后从其 master/layout 创建新页，正文用原生占位符。已有真实数据表可按具名列和组别画可编辑图。原图缺少底层数据时，使用 PDF 中含轴、图号与图例的等比裁图。支撑结论的数字或换算在页级证据表列明。
- **沿用同一套已排版的稿件**。可选 fill 并按 shape_name 或 slot 更新。只有需编辑的形状才写入计划。若冻结对象含动画、内部跳转、SmartArt、OLE 或自定义表格样式，请核对原生软件或 OOXML 中的依赖，保留经验证的对象；未能迁移应交付部分结果并指明页和原因。自定义表格样式还依赖文档级 tableStyles，须逐页比对视觉结果。

## 构建、读回、交付

含组内连接线的示意图可作为一个 native 块迁移。案例要求页码时使用 page_numbers 或该页的 page_number 块。固定页脚优先用 template_text。检查每页页脚和页码。新增口播写上 speaking_refs。若 result.json 指出某句数量无据，到 evidence.json 的对应页查看 notes_issues，补正讲稿或引用后再导出。具体字段见 [计划接口](references/plan.md)。

```bash
python -B "$S/scripts/run.py" /app/work/plan.json --case /input/case.json --out /app/output
```

命令默认探测 LibreOffice，也可用 --office 指定实际的 soffice 程序。输出 result.json 及其引用的版本目录，含可编辑 PPTX、证据、继承校验、复跑计划、真实 PDF 与逐页 PNG。首次运行先存检查点，后续独立修订保留前一版。退出码 2 表示有部分结果。遇到 Office 渲染器在平台使用不同调用名时，查 resources.yaml，用实际工具导出相同最终 PPTX，再对照页数、图表及文字，并在记录中说明工具与版本。

同一案例已有通过渲染检查的 PPTX 和 PDF 时，重试若只得到部分结果，根目录的 result.json 继续指向已通过的一版。查阅命令输出所列 vN/checkpoint.json 可找到新稿和失败原因。最终交付前复核所选版本与本次页计划一致。

查看 page_map 的 chart_checks、table_checks 和 evidence.json 里的 table_bindings。先核对表头和组别，再核对各行数值、标题比较方向和误差线。尤其注意同一表内的时间、参数量等不同列。检查项缺失或标作 review 时须回查。明确冲突会保留原件并标为 partial。若任务要求按原论文纠错，可用有逐点证据的图表替换冲突对象，记录依据及误差线去向。无法确定时保留分歧和定位。

打开每页 PNG 对照原图检查单位、轴范围、误差线、裁切、页脚和字号。案例规定全册字号下限时使用 min_font_pt，特定对象使用 min_render_pt。程序会修正过小的显式字号，并用 PDF 文字层核对。图片内文字须在预览中检查。有偏差时按页修改，重跑后再读 result.json 确认选中了修订后的成品。

保持原始 output_contract 的字段名和类型。run.py 可依 JSON Schema 组织可编辑稿与 PDF、来源列表和 page_map。不同名称或嵌套结构用 --draft 引用本次运行的真实值，例如 `{"deliverables":{"slides":{"$run":"/main_result"},"pages":{"$run":"/page_map"}}}`。page_map 含每页主张、引文定位、时长、预览和已发现的问题。若个案指定固定文件名或其他评审字段，按实际产物落实路径，需要时调用 `scripts/result.py 草稿.json --case /input/case.json --out /app/output --artifact 相对成品路径` 核对并安装。保持 partial 的原因与实际产物一致。

## 本地复跑

需要 Python 3.11+、requirements.txt 列出的库及 LibreOffice，按环境可用 `uv pip install -r requirements.txt`。从 submission 目录运行下列合成示例；输入文件和样例数值由示例程序在新目录生成。

```bash
python -B examples/make_transfer.py demo
python -B scripts/run.py demo/plan.json --case demo/case.json --out demo-output
```

示例生成两页原稿、一份不同尺寸的目标模板和独立的来源说明。成功后可打开 demo-output/v1/deck/presentation.pptx 编辑误差线或合并表格，并对照同目录中的 PDF。单独演练由论文新建的路径时，将 make_transfer.py 换成 make_example.py。
