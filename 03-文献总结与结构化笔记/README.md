# 文献总结与结构化笔记

版本 **1.2.1**，对应玻尔赛题「阅读10｜文献总结与结构化笔记」。可提交的 Skill 位于 [submission](submission/)，入口是 [SKILL.md](submission/SKILL.md)。

本项目把实际论文整理为按原章节排列的笔记，并通过研究问题、数据、方法、发现和局限五类索引支持后续比较。每条关键笔记保留原文短引文、页码或行号和段落定位。Python 脚本负责解析、定位与检查；运行时 Agent 负责阅读、撰写和语义复核。

## 使用

需要 Python 3.10+。从 submission 目录安装依赖；已有 pdfplumber 和 jsonschema 的运行环境可直接使用。

```bash
uv venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Windows 使用 `.venv/Scripts/python.exe`。将 Skill 安装到平台约定位置后，由 Agent 按以下流程运行：

```bash
python /skills/weekly-skill/scripts/notes.py prepare --case /input/case.json --work /app/work --output /app/output
# Agent 阅读实际论文，检查章节和证据，填写 /app/work/notes.draft.json。
python /skills/weekly-skill/scripts/notes.py finalize --work /app/work --output /app/output --notes /app/work/notes.draft.json
```

`prepare` 先保存部分结果、可定位的源文本和草稿；`finalize` 校验笔记并输出 `result.json`、`notes.md`、`notes.json`、证据索引和校验记录。实际案例的 output_contract 优先，可通过字段映射或实际结果文件适配。完整输入输出、检索和 PDF 页面渲染方法见 [接口说明](submission/references/interface.md)。

## 核验内容

- 检查引用是否存在、引文是否匹配原文、章节覆盖和字段引用是否完整。
- 保留实际 case_id，按案例契约校验输出；重复准备相同材料时保留草稿。
- 对数值、单位、显著性否定及过度外推提供有限规则检查。
- 按指标、前后时点和值检查明确的多指标列表，包括相邻句中的“分别／respectively”；存在歧义时保留待复核提示。
- 不能完成的部分保留 partial 状态及原因，避免把缺失材料或解析失败当作论文未报告。

发布前，本地 181 项回归测试通过；另有 36 个独立构造案例完成核验，其中 18 个正确案例和 18 个风险案例均符合预期。它们用于验证实现和已知边界，不代表平台正式案例的效果或得分。正式案例、对照结果和评分由平台生成，提交包不含预制正式答案。

## 适用范围

支持有文字层的 PDF 和 UTF-8 TXT/Markdown。扫描件需要额外 OCR；双栏、表格和公式需要实际查看页面。规则检查无法证明所有语义正确，复杂指代、隐含因果和未知表达仍须 Agent 复核。项目不依赖外部模型密钥；运行平台的 Agent 负责语义任务。依赖版本和来源见 [依赖说明](submission/references/dependencies.md)。

赛题：[阅读10｜文献总结与结构化笔记](https://play.bohrium.com/challenge/product-arena-06-6d8cf72b)。
