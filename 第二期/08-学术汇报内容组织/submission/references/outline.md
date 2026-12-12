# 从候选内容直接建稿

compose.py 接收一份 outline.json 和实际 case.json。原始 case_id 从案例读取。若案例顶层提供 slide_count、duration_seconds、reserve_seconds 和 audience，brief 可以省略对应字段。对自然语言要求先读 task.md，按原意补入。sources 和 template 的路径相对 outline 文件，脚本会重新读取实际内容和哈希。换来源后复核报告的科学含义。

以下示例用两页说明比较条件和结果。假设原记录第 1 行写明固定条件，CSV 以“版本”为行名列，“误检率 (%)”为指标列。示例使用 10 × 7.5 英寸模板的母版 0、版式 1，正文占位符为 1。运行 inspect，按实际材料和模板调整位置和字号。图表和口播的测量值都从原表读取。

```json
{
  "template":"report.pptx","layout":[0,1],
  "sources":{"notes":"record.txt","data":"outcomes.csv"},
  "evidence":{
    "control":{"source":"notes","at":1,"label":"试验设计","quote":"两版使用同一批图像。"},
    "header":{"source":"data","at":1,"label":"指标列","quote":"误检率 (%)"}
  },
  "comparisons":{"gap":{"source":"data","row_key":"版本","rows":["旧版","新版"],
    "columns":["误检率 (%)"],"metric_ref":"header","metric":"误检率","unit":"%"}},
  "brief":{"goal":"判断能否开展下一轮验证","audience":"复现实验组","slide_count":2,"duration_seconds":50,
    "priority":"coverage","focus":{"设计":2,"结果":3},"pace":{"words_per_min":120,"han_chars_per_min":200},
    "stages":[
      {"role":"如何控制条件","required":true,"options":[
        {"id":"design","claim":"样本固定后再比较","refs":["control"],"concerns":["设计"],"why":"排除换批的影响",
         "lines":[{"extract":"control"}],"spoken":"如果两版各自挑选图像，样本难度也可能发生变化。这里两版处理相同的图像。",
         "transition":"再看两版的实测读数。"}]},
      {"role":"比较结果","required":true,"options":[
        {"id":"outcome","comparison":"gap","requires":["control"],"concerns":["结果"],
         "why":"固定表头与组别后核算差值","pause_seconds":4,"transition":"下一轮应在独立样本中验证。",
         "title_pt":30,
         "blocks":[
           {"kind":"table","slot":1,"pt":24,"row_pt":56,"rows":[
             [{"text":"版本","refs":["gap"]},{"comparison":"gap","form":"metric"}],
             [{"comparison":"gap","form":"first_label"},{"comparison":"gap","form":"first"}],
             [{"comparison":"gap","form":"second_label"},{"comparison":"gap","form":"second"}]]},
           {"kind":"text","box":[0.65,4.6,8.7,1.7],"pt":22,
            "placement_reason":"正文占位符已用于对照表，在表下补充适用范围。",
            "lines":[{"text":"两版使用同一批图像，差值只描述这批样本。","refs":["control","gap"]},
                     {"text":"换一批图像，结果仍需验证。","refs":["control"]}]}],
         "strength":{"kind":"computed","text":"该差值只描述这批图像。","refs":["gap","control"]}}]}
    ]},
  "qa":[{"about":"gap","question":{"comparison":"gap"},"answer":{"comparison":"gap"},"status":"supported"}],
  "uncertainty":["其他批次的表现待验证"],"changes":["按同一组原始读数组织报告"]
}
```

表格中的 first_label 和 first 分别取首组名称与读数，second_label 和 second 取另一组。metric 取指标名，单位随读数显示。要调换两组，在 comparisons 里调换行名或列名的顺序后重新生成，复核表格、标题、口播和备答。如果没有放表格的空间，可删除示例中的 blocks，让脚本用一句话说明两组读数和差值，核对适用范围是否需要在主讲页另列。

每个阶段可以有多个互斥候选，required 为 false 时整个阶段也可略过。只需为真正有争议的内容准备不同讲法。普通卡写 claim、refs、lines、spoken、transition。lines 的每条和 spoken 可写自然语言、带 refs 的主张或 `{"extract":"证据ID"}` 引用已核对的原文短句。讲稿要解释画面。比较卡用 comparison 替代 claim，自动生成标题、正文与读数，可覆盖 lines 和 spoken。转场和限制句由作者写，不能提前假定比较方向。

可以把示例中的 control 简写为 `{"source":"notes","find":"同一批图像","label":"试验设计"}`。find 是能唯一定位原句的连续短语，会补齐整句和原始位置。支持文本行、DOCX 段落、PDF 同页同文本块内的句子、PPTX 对象和备注。多个命中时加 at，幻灯片可加 part 或 shape_id。检查提取结果是否保留限定词、否定与指代。遇到跨段上下文、缩写断句或转述，使用明确位置和原文引用。

给出 pace 时，讲稿、转场和读图停顿的估时与手填 min_seconds 取较大值，选页时即计入。无 pace 要逐卡给出 min_seconds。语速估算不等同于实际试讲。避免给不确定能否入选的下一页写固定页码。问答 about 只匹配一张入选卡的 refs 时可省略 page_id，否则指定提问页并复核。回答可以引用未上页的证据。主讲必须展示的限制放入 must_show。

按 [plan 接口](plan.md) 指定卡片的 layout、title_pt、body_pt、strength。手工布置图表时用完整 blocks 替代 lines。使用已有稿设 mode 为 fill，去掉默认 layout，用 originals 处理原稿残留。复杂无占位符的起始稿直接走逐对象流程。成品目录也保留可重放的 brief.json 与 plan.json，前者适合复核取舍，后者供精修。重新选页或更新材料从原 outline 出发，输出到新目录。
