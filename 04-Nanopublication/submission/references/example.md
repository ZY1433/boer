# 最小可运行示例：SYNTHETIC

在 submission 目录执行（不改原示例）：

```bash
uv run --no-project --offline --python python scripts/nanopub.py init --case examples/case.json --output /app/output/example
uv run --no-project --offline --python python scripts/nanopub.py index --manifest examples/manifest.json --output /app/work/example-sources.json
uv run --no-project --offline --python python scripts/nanopub.py review-plan --case examples/case.json --task examples/task.md --sources /app/work/example-sources.json --claims examples/claims.json --output /app/work/example-review-plan.json
uv run --no-project --offline --python python scripts/nanopub.py build --case examples/case.json --task examples/task.md --sources /app/work/example-sources.json --claims examples/claims.json --review examples/review.json --values examples/contract-values.json --output /app/output/example
```

本地 Windows 将 `/app/work` 和 `/app/output` 改为项目自己的运行目录即可，无 uv 时用 python。正式运行请读实际 case 和材料，不使用 examples/case.json 或 claims.json。

输入素材 source.txt、20 条候选 claims.json 及预先注释的 review.json 均为人工构造的教学例子。review-plan 的输出仍是未批准的空表；只有本例可使用预注释 review.json，实际论文必须逐项复核本次生成的表。脚本不从自然语言自动生成 claims；加载本 Skill 的 Agent 才执行阅读、拆分和语义复核。这里检验的是已给定 claims 能否找到文本、保存字段和导出 RDF。

示意标准输出：`{"status":"partial","errors":0,"accepted":17}`。其中 17 条 accepted，1 uncertain（机制假设）、1 contradicted（更正前结果）、1 unsupported（未测量人体生存）。由于存在未解决候选并明确为示例，状态为 partial，不能将候选总数当成功数。N-Quads 包含 17 × 4 个命名图。

将一条 evidence.source_id 改为不存在的 S999、quote 改为原文没有的句子、locator.page 改错，均应返回退出码2，validation.json 给出具体位置，相应错误断言不进入 RDF；即使改为原文存在的其他短引，旧复核指纹也会失效。省略 --review 时 accepted 降为 uncertain，不导出 RDF。原子性/条件失败仍应由 Agent 如实判断；逐项理由与快照绑定不能替代科学语义审阅。
