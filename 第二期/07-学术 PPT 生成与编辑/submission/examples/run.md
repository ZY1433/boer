# 合成调用示例

## 从一份已填科学内容的计划走完整交付

在 Skill 根目录运行下列命令。示例程序现场生成 PDF、模板、案例契约和填好的页计划。正式案例的同类计划从 `caseflow.py start` 初始化，再根据原材料填写主张和引用。这个示例仅用来试接口。

```sh
S="$PWD"
W=/app/work/sample-input
O=/app/work/sample-delivery
python "$S/examples/make_example.py" "$W"
python "$S/scripts/caseflow.py" run --case "$W/case.json" --plan "$W/plan.json" --out "$O"
# 检查 "$O/r1/presentation.pdf" 的三页，核对图表、证据和讲稿后执行下一行
python "$S/scripts/caseflow.py" finish --case "$W/case.json" --plan "$W/plan.json" --out "$O" --reviewed
```

示意输出为三页演示稿、PDF 和逐页 PNG，另有 speaker-notes.md 与 evidence-map.json；合成案例的 result.json 引用这些实际文件。缺少导出器时，打开 result.json 可看到部分交付状态及原因。

## 修改一份已有演示稿

在 Skill 根目录下执行，下列脚本会生成真实三页的起始稿、两页合成 PDF，以及带来源的修订计划。起始稿结果页把 12 ms 误写成 21 ms，数字为粗体，单位为斜体。

```sh
S="$PWD"
W=/app/work/edit-example
R=/app/work/edit-revision
python "$S/examples/make_edit.py" "$W"
python "$S/scripts/revise.py" inspect "$W/starting.pptx" --out "$W/objects.json"
python "$S/scripts/revise.py" apply "$W/edit.json" --out "$R"
python "$S/scripts/render.py" "$R"
```

示意输出为单页标题修正，原生图、表、备注和母版保留。打开 evidence.json 查看变更部件，render.json 查看首尾两页的像素比较。把 edit.json 中 actions[0].after.text 改为 13 ms 后用新的输出目录重跑，可以复核错误数值是否在生成文件之前被发现。

## 从材料和模板生成

本例现场生成两页传感器台架实验说明和一份有母版、版式及样例页的 PPTX。数值为合成数据。正式运行时由当前 Agent 阅读组织方提供的材料编写计划。

在 Skill 根目录执行。路径需指向可写工作区，输入示例及每次构建使用空目录。

```sh
S="$PWD"
W=/app/work/example
O=/app/work/example-delivery
python "$S/examples/make_example.py" "$W"
python "$S/scripts/deck.py" inspect "$W/timing-note.pdf" "$W/lab-template.pptx" --out "$W/inventory.json"
python "$S/scripts/deck.py" build "$W/plan.json" --out "$O/revision-1"
python "$S/scripts/render.py" "$O/revision-1"
```

示意输出为 3 页可编辑 PPTX、3 页 PDF 与 3 张逐页 PNG。第二页展示原 PDF 的图 1；第三页有能逐格修改的表和实验条件。每页备注含讲解提示和原文定位。读图与核对产物后，将下面**示例**存为 `$W/final.json`，仅限本合成案例使用。若实际渲染失败，调整 status 和附件列表，写明失败环节。

```json
{
  "case_id": "synthetic-timing",
  "status": "complete",
  "main_result": {"editable": "revision-1/presentation.pptx", "preview": "revision-1/presentation.pdf"},
  "sources": ["revision-1/evidence.json"],
  "uncertainty": ["Repeatability across sensors is unknown."]
}
```

```sh
python "$S/scripts/result.py" "$W/final.json" --case "$W/case.json" --out "$O" \
  --artifact revision-1/presentation.pptx --artifact revision-1/presentation.pdf \
  --artifact revision-1/evidence.json --artifact revision-1/render.json
```

运行后打开 `$O/result.json` 引用的实际成果。把 plan 的 result 引文 at 从 2 改为 1，应在建稿时看到原文缺失的报错；还原后可复跑。
