# 修订接口

以 `revise.py inspect` 的输出为定位清单。页码从 1 开始，形状 ID 为该页 PowerPoint 自带的数字标识。双份源材料、父文件及计划的相对路径都从计划目录解析。下一轮给 parent 填上一轮的实际 PPTX 及哈希。

| 字段 | 如何填写 |
| --- | --- |
| case_id、audience、duration_seconds、slide_count | 取实际案例的标识和约束。有限时上限时填写本次采用的秒数。 |
| parent | 起始稿的 path 和 SHA-256。 |
| sources、evidence | 与[生成接口](plan.md)相同。索引实际原件，引用物理页、段落或数据记录。 |
| pages | 按父稿放映顺序，每页填写 role、seconds、claim。claim 有 text 和 refs。描述修改后实际要表达的主张，未改页也要从原文核对。 |
| actions | 执行顺序。每项含 page、kind、before、reason。除 notes 外还需要 shape_id。 |
| uncertainty | 证据局限和待核对内容的列表。 |

**按讲解顺序改页。** 案例允许增删或重排时，把 pages 写成最终放映顺序。每个保留页用 `from_page` 指向父稿原页码（从 1 开始）；新增页使用 `new_slide`，内含生成接口中的 layout、title、blocks、notes，外层仍写 role 和 seconds。省略的原页从交付稿移除。actions 的 page 始终按最终序号定位。把依据写入 structure_reason。举例：来源序列 `[2, 新增结果页, 1]` 表示先展示父稿第 2 页，再在父稿母版上插入结果页，最后展示父稿第 1 页。新页的内容在 new_slide 一次写齐。仅改次序时 actions 可为空。

页级 diff 保存父页到新页的映射、移除页清单及实际包内差异。导出比较跟随物理原页。保留页仍有跳转链接指向将移除页，或原件使用自定义放映和分节时，脚本会指出需处理的关联。保留已完成版本，可调整用户允许的页序后重跑。

text、cell、notes 的 after 为含 text 和 refs 的主张。before 是目标段落内唯一的原文片段。支持横跨粗体、斜体等 run 的替换，匹配后保留相同字符的原格式；新插入字符继承邻近格式。公式、字段、换段和合并单元格需分别处理。cell 的 row 与 column 从 1 开始。已有备注用原文定位；新建备注时 before 填空字符串。引文含数字和单位时按实际转写；正当换算须写 quantity_explanation 给复核者，还需核对方向和量纲。

```json
{"page":2,"shape_id":2,"kind":"text","before":"21 ms","after":{"text":"12 ms","refs":["result"]},"reason":"纠正转录颠倒的两个数字，保留原稿的数字与单位格式。"}
```

插入 figure、table、chart 时，指定用于替换的文本占位框 shape_id，before 填该框的完整旧值。附加字段与生成接口中同类 block 相同。figure 引用核实过的 PDF 裁区，table 含逐格绑定来源的 rows，chart 含 series 与逐点原始数字。图表位置来自实际框，原生图保留工作簿。没有合适框或要直接修改旧图的数据系列时，先核对允许修改的范围，并记录需另行处理的对象。

每版输出独立目录。evidence.json 有 parent、deck_sha256、实际 changed_parts 与 added_parts、逐页 changes 及备注。replay.json 内的源路径指向本次输入；移动材料时要更新路径并复核哈希。在 render.json 的 pages 中，pixel_diff_box_72dpi 为左右版本以 72 dpi 栅格化后的最小变化外框，顺序为左、上、右、下；null 表示该页像素一致。其含义限于当前导出器及字体。检查 PNG 中变化外框是否落在预期对象，特别留意图表标签或字号导致的重排。

对已有可见变化的修订页，脚本会扣除目标对象区域（单元格修订只扣该格），再检查同页其他位置。若 outside_edit_boxes_72dpi 有坐标，按提示复看该区域；例如修正文案造成下方对象重新排版，也会触发复核。边缘容差为两个渲染像素。
