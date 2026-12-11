---
name: adapt-research-slides
description: 将论文、研究图表或已有学术汇报迁移到指定的 PowerPoint 模板。适合固定页数和时长、要求真实母版继承、原生图表保全、逐页溯源和可编辑交付的任务。
---

# 学术汇报模板适配

## 从原件建立页计划

读取 `/input/task.md`、`/input/case.json`、实际材料以及环境提供的资源清单。将 case_id、交付文件名、听众、时长、页数、保留项和 output_contract 从原任务抄到工作记录。按内容识别模板与起始稿，标明两个文件各自的路径。工作目录用 /app/work，最终结果用 /app/output。平台给每案 900 秒、64 次模型请求，先留存指出已取得证据和缺件的 partial 结果，优先完成整册，然后做局部修订。

```bash
S=/skills/weekly-skill
python -B "$S/scripts/deck.py" inspect <实际模板路径> <实际论文路径> <实际起始稿路径> --out /app/work/inventory.json
```

无起始稿时省略最后一个输入。对大论文按物理页回看原始图表和图注，必要时渲染 PDF，扫描页可用环境的 OCR 加人工目读。核对样本、比较对象、量纲、误差线含义和限制。引用别人工作的结果应保留归属。把研究问题、方法、结果、局限安排进案例给定的页数，令关键结果页拥有最大的图表位置。讲稿面向实际听众，讲清如何读图、能支持什么结论和下一页讲什么。读稿估时后再分配秒数。

模板清单列出各母版、布局、槽位几何、中西文字体与颜色。优先选能容纳当前图表和标题的原生布局。逐页保留模板约定的页码、标识和页脚。若特色设计画在模板样例页本身，用 fill 更新已有形状，或在新页恢复经核对的装饰并验证。布局较窄时先改用宽栏、缩短标题、移细节入备注。固定页数时在既有页间调整内容。

## 写入真实模板

从真实文件生成可编辑草案，再补写主张、引文、口播和分秒。命令只创建新文件。多个研究材料分别传入 --source；无起始稿时省略 --start；直接填已有模板页时加 --fill。

```bash
python -B "$S/scripts/prepare.py" --case /input/case.json --template <实际模板> --start <实际原稿> --source <实际研究材料> --out /app/work/plan.json
```

草案列出文件路径与哈希、原稿对象 ID、备注去向，并按目标槽位类型、版式示例和可用面积给出版式候选。查看 draft_review 中的未分配对象及来源定位单位，按原文填写 evidence、每条 claim 的 refs、改写理由和每页讲稿；补全听众、页数、总时长与每页 seconds。无固定页数且只有论文时会先建一页空白骨架，按任务扩展。字段与可运行样例见 [计划接口](references/plan.md) 和 [原稿迁移示例](examples/make_transfer.py)。

- **有独立起始稿**。填写 starting_deck 和 template 的实际路径及哈希。每个原生图、表或图片用 native block 指向原页和 shape id，选择目标槽位并引用原始研究证据。复制图表部件、嵌入工作簿、误差线、图像裁切或合并格。将改写的文字与原对象配对并写明原因，标明原备注去向。确认原稿中每个有意义的对象都有去向。判断科学正确性时按原论文核实原稿中的数字，发现冲突先记录并按案例要求更正。
- **由论文新建**。模板载入后从其 master/layout 创建新页，正文用原生占位符。已有真实数据表可按具名列和组别画可编辑图。原图缺少底层数据时，使用 PDF 中含轴、图号与图例的等比裁图。支撑结论的数字或换算在页级证据表列明。
- **沿用同一套已排版的稿件**。可选 fill 并按 shape_name 或 slot 更新。只有需编辑的形状才写入计划。若冻结对象含动画、内部跳转、SmartArt、OLE 或自定义表格样式，请核对原生软件或 OOXML 中的依赖，保留经验证的对象；未能迁移应交付部分结果并指明页和原因。自定义表格样式还依赖文档级 tableStyles，须逐页比对视觉结果。

## 构建、读回、交付

含组内连接线的示意图可作为一个 native 块迁移。案例要求页码时使用 page_numbers 或该页的 page_number 块，普通页脚仍填 template_text。新增口播写上对应的 speaking_refs。若 result.json 指出某句数量无据，到 evidence.json 的对应页查看 notes_issues，补正讲稿或引用后再导出。具体字段见 [计划接口](references/plan.md)。

```bash
python -B "$S/scripts/run.py" /app/work/plan.json --case /input/case.json --out /app/output
```

命令默认探测 LibreOffice，也可用 --office 指定实际的 soffice 程序。输出 result.json 及其引用的版本目录，含可编辑 PPTX、证据、继承校验、复跑计划、真实 PDF 与逐页 PNG。首次运行先存检查点，后续独立修订保留前一版。退出码 2 表示有部分结果。遇到 Office 渲染器在平台使用不同调用名时，查 resources.yaml，用实际工具导出相同最终 PPTX，再对照页数、图表及文字，并在记录中说明工具与版本。

同一案例已有通过渲染检查的 PPTX 和 PDF 时，重试若只得到部分结果，根目录的 result.json 继续指向已通过的一版。查阅命令输出所列 vN/checkpoint.json 可找到新稿和失败原因。最终交付前复核所选版本与本次页计划一致。

打开每页 PNG 检查标题、单位、轴范围、误差线、脚注、图片裁切、页码、色差和字号。render.json 列出各区最小实际字号和 PDF 字体。把与模板要求的偏差、预期与观察、修复及余留问题写入逐页记录。若模板要求字号下限，在对应块写 min_render_pt。纸面科学结论、图片内部文字与动画需要额外复核。改动计划后重跑命令，核对每项报告指向同一成品。

保持原始 output_contract 的字段名和类型。run.py 可用 --draft 合并个案特有字段；见示例中的标准字段。若契约指定其他状态词、嵌套结构、固定产物名或人工评审记录，按实际产物整理最终草稿、落实指定路径，调用 `scripts/result.py 草稿.json --case /input/case.json --out /app/output --artifact 相对成品路径` 核对并安装（每个产物重复 --artifact）。区分材料缺失、解释不确定、构建失败和导出失败；在 partial 中给出仍可使用的成品。科学得分与相对白板的增益由平台评测。

## 本地复跑

需要 Python 3.11+、requirements.txt 列出的库及 LibreOffice，按环境可用 `uv pip install -r requirements.txt`。从 submission 目录运行下列合成示例；输入文件和样例数值由示例程序在新目录生成。

```bash
python -B examples/make_transfer.py demo
python -B scripts/run.py demo/plan.json --case demo/case.json --out demo-output
```

示例生成两页原稿、一份不同尺寸的目标模板和独立的来源说明。成功后可打开 demo-output/v1/deck/presentation.pptx 编辑误差线或合并表格，并对照同目录中的 PDF。单独演练由论文新建的路径时，将 make_transfer.py 换成 make_example.py。
