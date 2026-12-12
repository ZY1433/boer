# 合成台架汇报示例

在 Skill 根目录下运行。生成器写出一篇两页的合成实验说明、一份有样例页和真实版式的 PPTX 模板、案例契约、选材简报和页计划。它们仅用于说明接口。可将下面的根目录替换为任一可写的新目录。

```sh
S="$PWD"
W=/app/work/example-review/input
O=/app/work/example-review/output
python "$S/examples/make_example.py" "$W" --audience reviewers
python "$S/scripts/deck.py" inspect "$W/timing-note.pdf" "$W/lab-template.pptx" --out "$W/inventory.json"
python "$S/scripts/selection.py" "$W/brief.json" --out "$W/selection.json"
python "$S/scripts/deck.py" build "$W/plan.json" --brief "$W/brief.json" --out "$O/v1"
python "$S/scripts/render.py" "$O/v1"
```

示例的 90 秒时段预留 5 秒，主讲三页依次问台架对齐能否降低误差、展示前后中位数、讨论只有一枚传感器的外推边界。第二页的追问在备注中指向 `scope → Slide 3`，原文在 PDF 第 2 页的 Scope。打开三张 PNG、演示备注、evidence.json 和 rehearsal.md 对照。跑工程师版时，将 W、O 都改成新的目录，并将 reviewers 改为 engineers。同一研究的主讲页会改成问题、配对设计、结果，备注中的 `scope → Q&A only` 表明外推边界仅供备答。

测试硬性要求时，在评审版 brief.json 中将 replication 的权重改为 7，单独重跑 selection.py，配对设计将挤掉边界页。再把 must_show 改为 `["result","scope"]` 并重新选材。此时边界页会保留，setup 卡的 alternative 会说明仅增加秒数也放不下两张候选页。重建前按最新选页核对 plan.json。

预览和证据均核对后，按此合成契约将以下**示意结果**存为 "$W/final.json"。导出失败时须据实调整附件和状态。

```json
{
  "case_id": "synthetic-timing",
  "status": "complete",
  "main_result": {
    "slides": "v1/presentation.pptx", "preview": "v1/presentation.pdf",
    "speaker_guide": "v1/rehearsal.md", "render": "v1/render.json"
  },
  "sources": ["v1/evidence.json"],
  "uncertainty": ["Only one sensor was studied."]
}
```

```sh
python "$S/scripts/result.py" "$W/final.json" --case "$W/case.json" --out "$O" \
  --artifact v1/presentation.pptx --artifact v1/presentation.pdf --artifact v1/rehearsal.md \
  --artifact v1/evidence.json --artifact v1/render.json
```

同一案例交付两种听众版本时，在契约允许的情况下为每份演示单独列出一组路径。将 PPTX 与对应的 PDF、彩排稿、渲染报告和证据文件放在同一版本目录中。标记完成时，即使两份演示各自通过渲染检查，评审版 PPTX 配上工程师版彩排稿也会被拒绝。

故障复核可将 plan.evidence.result.at 从 2 改为 1，或把问答的 about 从 result 改为仅在其他页出现的 scope。改用新版本目录重建，应分别得到引文不在原页、问答未锚定该页的诊断。
