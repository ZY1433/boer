---
name: organize-research-talk
description: 将给定论文、实验记录或现有演示按听众、报告目标、页数和时长组织成可上台的学术汇报。用真实模板、页级证据、讲稿和追问卡生成可编辑 PPTX，并导出逐页预览。
---

# 学术汇报内容组织

## 从这场报告的任务开始

读 `/input/case.json`、实际 task.md、`environment/resources.yaml` 和完整原材料。找出谁听、听完要判断什么、已懂什么、最可能质疑哪一步。组会复现实验时，把关键控制和下一步决策留在主讲；评审关心外推时，把对照和适用边界放在结论附近。依材料决定每个选择。将合同规定的页数、时长、语言、模板、起始稿、保留对象及全部输出字段逐项记下。缺图、缺数据、材料互相冲突时记录实际缺口，调整论断强度。

在 /app/work 起草，先按当前契约向 /app/output/result.json 写一份真实阶段结果，标明已读材料和待完成项。正式环境最多 64 次请求、900 秒，先完成可编辑文件，预留一次实际导出、看图和修订的时间。

## 从原文选出值得上页的内容

运行环境用 Python 3.11+，文本依赖见 requirements.txt，检查预装模块 pptx、fitz、jsonschema 和 LibreOffice Impress（soffice）。可联网的开发环境可用 `uv venv`、`uv pip install -r requirements.txt`。切换到可写工作目录，脚本路径相对于 Skill 根目录。以下输入文件名用当前案例的真实路径替换。

```sh
S=/skills/weekly-skill
W=/app/work
O=/app/output
mkdir -p "$W" "$O"
python "$S/scripts/deck.py" inspect /input/paper.pdf /input/template.pptx --out "$W/inventory.json"
```

**多条件对照的短讲可先走[原稿与原表入口](references/study.md)。** 当两组数据在不同条件下可比，且模板允许用原生表时，给出对照条件、适用边界的原文短语和听众最关心的追问。compose.py 会读各组原值、识别排序反转、按时长选讲法、同步写出表格和备答。若原稿建议与新表冲突，核实是否更换样本或口径，保留原稿与修改依据。导出后转到本文的成品复核步骤。其他任务按下列步骤组织。

1. 阅读全文和图注，记录问题、设计、关键比较、效应方向和适用边界。逐项绑定原文页/段/表格位置、连续引句、文件哈希。比较要读对指标、实验组、对照、分母、单位和误差含义。来自相关工作的结果写明归属。对于图像证据，打开原图对照坐标、图例和面板。全文包含多个实验时解释为何选择其中一个。
2. 写 brief，把报告组织成叙事阶段。用 required 锁定规定阶段，must_show 列出主讲必需的证据 ID。结果依赖前页的对照时给它加 requires。按听众的决策设置权重，用 why 说明各候选的作用。重复背景挤占版面时设 `"priority":"coverage"`，让每个关注点只计一次。给短场次准备合并设计与比较的精简讲法。字段见 [接口](references/plan.md) 和 [示例](examples/run.md)。
3. 运行选材，读 selected、每页秒数和 omitted 中的 alternative。检查换入一项内容会挤掉哪几页。只读连续标题能否复述研究问题、证据和结论？若删掉一页会让后面的主张失去前提，调整阶段或把必要前提写入后页，用 changes 记录理由。若约束无解，先合并相关内容、把次要证据移到问答，再重新估时。保留任务硬性要求。

选择一种工作方式即可。材料中已有讲述片段，或要比较不同听众和时长时，用[候选稿](references/outline.md)把原文定位、主张和候选讲法写在同一份 outline.json。按 pace 估算每个候选的实际长度，按入选页自动定位问答。用 comparison 直接生成结果页的标题、读数和问答，修改原表后从 outline 重建。完成后直接转到复核与交付。

```sh
python "$S/scripts/compose.py" "$W/outline.json" --case /input/case.json --out "$O/v1"
python "$S/scripts/render.py" "$O/v1"
```

如需先选页再写讲稿，或逐对象精修模板，单独写 brief.json 并执行下列步骤。

```sh
python "$S/scripts/selection.py" "$W/brief.json" --out "$W/selection.json"
```

若关键结果来自规则表格，先按原表的行名、列名和指标定位两个值，用 [comparisons 接口](references/plan.md) 直接生成数值比较。页面正文、讲解和问答可以共用同一 comparison ID。读回两个格子的原文、差值和单位，另用自然语言解释研究意义及边界。找不到唯一格子或遇到合并表头、误差区间时，改用经核对的原表截图，保留不确定性。

## 写可上台的页面和备答

可以直接写 plan.json，或让 draft.py 按真实案例、选材和模板生成草稿。下面的 0 和 1 是示意母版、版式编号，先用 inspect 查实。改已有稿时将 --template 指向起始文件，用 --fill 替换 --layout 0 1。每份原材料加一次 --source。命令只创建新文件。

```sh
python "$S/scripts/draft.py" --case /input/case.json --brief "$W/brief.json" \
  --template /input/template.pptx --layout 0 1 --source paper /input/paper.pdf --out "$W/plan.json"
```

草稿已绑定哈希、页序、标题与候选引用。逐项填写真实证据，包括落选卡的依据。检查题目指定的布局、对象与保留规则，按需把预选正文框换为图或表，补充引用、讲稿、过渡句、qa 和变化记录。处理实际任务时以原始要求为准。

一页交付一个可复述的主张和能证明它的图、表或原文。用模板占位符，关键数字和条件放在图旁。为核心页写 strength，区分原文报告、原表计算、解释和尚无定论，具体写出能支持到哪一步。在页面和口播里也保留影响结论的条件，避免把相关性讲成因果。备注说清观众应该怎样读图，用最后一句话接到下一页。

预演听众最可能提出的反例。用 qa 把问题连到具体页、可回答的原文和进一步判断所需的材料。固定页数时将备答放在备注与独立彩排稿，案例明确要备用幻灯片时按其计数规则制作。不得自行将答问时间从主讲时间扣除。

```sh
python "$S/scripts/deck.py" build "$W/plan.json" --brief "$W/brief.json" --out "$O/v1"
python "$S/scripts/render.py" "$O/v1"
```

build 核对原材料并重开 PPTX 检查备注。读 evidence.json 中的 evidence_usage，从关键证据反查它在哪些页被展示、讲述或追问。打开 rehearsal.md，模拟一次最难的追问。按备注提示翻到引用该证据的幻灯片，再读原文定位。标有“仅备答”的证据没有对应投影页。需要展示时应调整选页或合并到相关页面。英文汇报在 brief 中设 `"lang":"en"`，并用英文写卡片和讲稿。

可选语速估时只覆盖 spoken 和 transition，去掉定位与问答。超时页应通过实际试读再压缩。不同语言、停顿与公式读法会影响估计。对缺图或低清图，优先用原表或可核对的原文承载结论。对扫描件可渲染原页、人工读图并标注目读范围。需要 OCR 时核回原页，尤其检查负号和上下标。

按任务选择 generate 或 fill。对已有稿需保留顺序和布局时用 fill，从指定起始文件读入。先 inspect 原稿，用 shape_id 定位需改写的旧对象。对未改写的旧内容，按 [originals 接口](references/plan.md) 记录保留、装饰或舍弃理由。复核 build 提示和 evidence.json 中标为 review 的对象，避免遗留旧结论。超出 fill 支持的结构改动在工作副本上完成，重建页码、证据映射与预览。缺指定模板时记录缺失，允许时可保存朴素可编辑的部分稿，说明模板符合性待核。

## 复核与交付

先确认 presentation.pptx、evidence.json 和 rehearsal.md 三项存在。对照 selection 的入选与舍弃理由，逐页重读标题、关键条件和过渡。特别检查短版删除中间页后还在引用的“上一页”、旧数值和旧方向。用 time_check 同时查预计超时和富余，富余过大时补读图引导、具体限制或复现决策。做一次实际试讲，保留问答时间。

若只固定总时长，brief 配好 pace 后可设 `"timing_policy":"rebalance"`。脚本用实际讲稿、转场和读图停顿估时，从预计有余量的页调拨秒数。保留每页最低讲述时间及问答预留；仍有缺口时，按 rehearsal.md 具体指出的页和秒数删减口播。任务规定逐页时间时沿用默认 fixed。

逐张打开真正的 previews/slide-*.png，对照原图表、图例、结论方向、模板字体和单位。留意 render.json 每页的 tips。若标题末行只剩一两个字，先精简措辞或在模板允许范围内调整 title_pt，保留条件与单位。程序只能检查部分问题。字体替换、符号缺失、遮挡、裁切或公式错位时，改工作区计划，向 v2 重新构建导出。导出器缺失或超时时交付已有 PPTX、映射及实际故障。对源文无法判断、材料缺失和软件失败分别说明。若单页检查失败仍可保留实际导出的问题页面并标 partial。

按原 output_contract 的字段和类型填写 final.json，原样保留 case_id。用相对于 /app/output 的实际路径列出已完成的文件，写明来源、状态、不确定性与改动。把命令中的附件换成本次真实交付，含案例指定的命名与额外材料；契约要求根目录或指定文件名时，按约定组织和复核输出。

```sh
python "$S/scripts/result.py" "$W/final.json" --case /input/case.json --out "$O" \
  --artifact v1/presentation.pptx --artifact v1/presentation.pdf --artifact v1/render.json \
  --artifact v1/evidence.json --artifact v1/rehearsal.md
```

按本脚本生成的标准文件名交付时，result.py 会核对案例、成品、彩排稿和证据版本。标为 complete 等完成状态时，还会检查实际导出的每张预览和待复核项。修改成品后重新导出。需改名时保留原版本目录供检查，并将原名及交付副本都列在 --artifact 中，另核对两者内容一致。维护接口或改动模板时先复跑合成示例，再换听众复跑。
