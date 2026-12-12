# 合成调用示例

本例现场生成两页传感器台架实验说明和一份有母版、版式及样例页的 PPTX。数值为合成数据。正式运行时由当前 Agent 阅读组织方提供的材料编写计划。

在 Skill 根目录执行。路径需指向可写工作区，输入示例及每次构建使用空目录。

```sh
S="$PWD"
W=/app/work/example
O=/app/work/example-delivery
python "$S/examples/make_example.py" "$W"
python "$S/scripts/prepare.py" "$W/timing-note.pdf" --template "$W/lab-template.pptx" \
  --case "$W/case.json" --audience "lab engineers" --slides 3 --seconds 90 --out "$W/draft"
python "$S/scripts/deck.py" locate "$W/timing-note.pdf" 18 12 --page 2 --out "$W/hits.json"
python "$S/scripts/deck.py" build "$W/plan.json" --out "$O/revision-1"
python "$S/scripts/rehearse.py" "$O/revision-1" --report "$W/estimate.json"
python "$S/scripts/render.py" "$O/revision-1"
```

对比 `$W/draft/plan.json` 初稿与 `$W/plan.json` 合成示例的已填写计划。这里为演示完整构建，命令直接使用后者。hits.json 里同一数值在正文和图中均有候选。核对行列和单位后选择来源，避免取第一个命中。正式任务要填写实际案例自己的初稿。

示意输出为 3 页可编辑 PPTX、3 页 PDF、3 张逐页 PNG、outline.json、evidence.json 和 render.json。第二页展示原 PDF 的图 1；第三页有能逐格修改的表和实验条件。每页备注含讲解提示和原文定位。读图与核对产物后，将下面**示例**存为 `$W/final.json`，仅限本合成案例使用。若实际渲染失败，调整 status 和附件列表，写明失败环节。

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
  --artifact revision-1/evidence.json --artifact revision-1/rehearsal.json --artifact revision-1/render.json
```

运行后打开 `$O/result.json` 引用的实际成果。把 plan 的 result 引文 at 从 2 改为 1，应在建稿时看到原文缺失的报错；还原后可复跑。
