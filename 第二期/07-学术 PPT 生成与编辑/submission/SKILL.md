---
name: revise-academic-slides
description: 按论文、数据和模板生成可编辑学术 PPT，或定点修订给定起始稿中的文字、表格、图和备注，交付页级证据、逐页渲染与版本差异。适用于组会、答辩和评审汇报。
---

## 从原件开始

读取 `/input/case.json`、`task.md` 和提供的资源表，确定听众、语言、时长、页数、允许改动、指定模板、起始稿、文件名及原始 output_contract。下面的变量指本次案例里的实际文件。先试环境已有的 Python 3.11+、python-pptx、PyMuPDF、Pillow、lxml 和 jsonschema；需要安装时可用工作虚拟环境和 requirements.txt。系统 LibreOffice Impress 提供真实导出。

```sh
S=/skills/weekly-skill
python "$S/scripts/caseflow.py" start --source "$PAPER" --template "$TEMPLATE" --parent "$STARTING_DECK"
```

新建整稿时省略 `--parent`。模板可以只有母版和版式，原件页数为零时直接从其槽位建稿。每份科研材料再加一次 `--source`；若研究简报本身是演示稿，也可用原页文字和原生表格作来源。固定页数、时长和听众从 case 顶层或 constraints 读取。若约束写在自然语言任务里，或给的是允许范围，用 `--audience`、`--slides`、`--seconds` 填本次采用的值。start 先保存部分结果，在 `/app/work/inventory.json` 写入实际材料内容、版式和原对象 ID，在 `/app/work/plan.json` 初始化材料哈希、案例约束、真实页和槽位。材料缺失时说明缺件，保留已读到的信息。

## 把材料变成可讲的页计划

1. 先确定听众在规定时间内要回答的研究问题，再选择最能支撑回答的实验、原图或表格。综述区分不同研究的归属，理论推导交代假设。对结果逐项核对组别、分母、实验条件、数值方向、误差或缺失值。原文只支持相关关系时保留这一限定。
2. 在 plan.json 写每页的主张、role、seconds 和备注。标题说明结果，正文保留理解结果所需的条件；备注解释读图顺序、适用边界和到下一页的过渡。将原图表编号放在可见图注或讲稿中。为主张填 refs，给 evidence 条目写 source、label、原文短引 quote。引句仅出现于单一物理页或记录时可自动定位；重复值须填 at 和具体单元格。发现正文与表格冲突，应并列两处定位，将选取依据与未决问题写入 uncertainty。
3. **编辑起始稿。** 按最终放映顺序填写 pages。保留页用 from_page，新增页用 new_slide，被要求删去的页从序列省略，actions 的页码按最终顺序计数。定点修改选择形状 ID 和唯一旧值，表格再指定行列。比较 inputs.master_layout_theme_bytes_match 与实际版式；指定模板与原稿有差异时按任务处理并记录。只需压缩措辞、翻译或换受众的页，保留原始数据和既有格式。[修订接口](references/edit.md)
4. **用模板生成或插页。** 按真实 master/layout/slot 填标题、讲稿与视觉对象。原表有数值时可以生成可编辑表格和带工作簿的原生图。CSV/TSV 图表指定 category_column 和系列的 value_column；把译名和原表组别逐一对应。只有位图时保留原 PDF 裁区，记录目读限制。[生成计划和证据格式](references/plan.md) · [现场生成输入的最小示例](examples/run.md)

## 交付与复核

```sh
python "$S/scripts/caseflow.py" run
# 打开 r1 的实际 PDF/PNG，读页标题、图例、原数据和备注，并核对变更范围。
python "$S/scripts/caseflow.py" finish --reviewed
```

run 在 `/app/output/r1` 生成可编辑稿、实际 PDF/PNG、evidence.json、speaker-notes.md、changes.json 和可重放的 replay.json。导出前已保存可编辑稿。检查字体替换、溢出、图例、裁切和原稿固定对象，核对页数、顺序和讲解时长。render.json 记录每个保留页对应的原页和实际像素差异；新增页检查目标区域。审核 chart_points 中需目读的组名、指标和量纲。finish 复用本轮产物，检查页级证据与源文件哈希后按案例字段发布 `/app/output/result.json`。

结果按原始契约填写。main_result 可以是实际 PPTX 路径或成品对象，evidence_map 可以是证据表路径、逐页数组或完整记录；sources 可按声明交付路径列表。若返回 needs_fields，查看本版 delivery.json 和原始契约，将另外要求的字段或嵌套结构写入一个 JSON 对象，再运行 `finish --fields /app/work/fields.json --reviewed`。案例指定固定交付路径时将同版文件放在要求的位置并核对哈希，按实际位置填写。缺原件、事实无法判定和工具运行失败分别说明。渲染失败时仍有可编辑稿和真实错误记录。需要修稿时以新目录运行，例如 `--revision r2`；从上版 PPTX 继续编辑须重新绑定父稿哈希。回退可直接选前一版本的一整套文件。

仅需独立操作时，用 deck.py inspect/build 查看原件或按模板建稿，revise.py inspect/apply 对原稿定点修订，render.py 重新导出，result.py 校验手写结果。组合内的特殊对象、合并单元格或与删除页相关的跳转可用原生编辑器处理，记录仍需复核的页和对象。
