# 可核验文献翻译 Skill

1.3.0 支持全文和指定段落。执行 Agent 负责翻译，脚本把原文位置、锁定术语、译文和核验意见组织成可逐句复查的双语对照。参赛包位于 [submission](submission/)，入口是 [SKILL.md](submission/SKILL.md)。

从作品目录运行以下示例。Python 3.10+ 的文本处理仅需标准库，文字 PDF 可使用 Poppler 或可选 pdfplumber。

```bash
python -B submission/scripts/translate.py prepare --case input/case.json --work work
# 核对材料与范围，在 work/glossary.json 写入指定译名
python -B submission/scripts/translate.py pack --work work --target zh-CN
# 按 work/batch-index.json 中 draft_files 编辑逐句译文和依据，并填写 work/review.json
python -B submission/scripts/translate.py assemble --drafts --work work --output output
```

本版支持 case.json 内嵌原文、选段范围、可续填的分批草稿和英译中显著性否定检查。译文只填一次即可生成双语句对，标题、正文和图注沿用已确认的术语表。调整批次大小时会保留当前草稿。长段完成一部分时即可导出已译句和缺口，补齐后再进行整段核验。带明确组标识的统计显著性结论按组比对，并允许调整组的叙述顺序。脚本按输入的输出契约交付 JSON。分栏、扫描页、指代和因果方向需要对照原文复核。详见[文件接口](submission/references/interface.md)和[核验工作流](submission/references/workflow.md)。
