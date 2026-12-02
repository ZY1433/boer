# 可核验文献翻译 Skill

版本 **1.1.0**。面向科研文献的术语锁定、长文段落账本、双语对照和逐句核验，由执行 Agent 实际翻译，Python 脚本负责可以确定检查的约束。

完整说明：[submission/SKILL.md](submission/SKILL.md)。参赛作品和全部运行资源位于 `submission/`。

## 能力

- 保留原文文件哈希、页码、段落与位置，检测删段、错序、旧批次及被修改的术语映射。
- 强制回填领域术语，保护公式、数字、单位和引用，支持含数字的完整术语。
- 输出逐段双语对照，并按实际句对检查数字、单位、公式、引用及覆盖情况。
- 保留不确定性、修改记录和真实完成状态，按输入的 `output_contract` 交付 JSON。

## 最小使用方式

Python 3.10+；TXT/Markdown/已核对 JSON 段落的处理只需标准库。PDF 使用可用的 Poppler `pdftotext`，或安装可选的 `submission/requirements-pdf.txt`。

```bash
python -B submission/scripts/translate.py prepare --case /path/to/case.json --work /path/to/work
python -B submission/scripts/translate.py pack --work /path/to/work --target zh-CN
# Agent 按 packet.json 实际翻译，写 translations.json 并核验 review.json。
python -B submission/scripts/translate.py assemble --work /path/to/work --output /path/to/output --translation /path/to/translations.json
```

输入与翻译文件结构见 [接口文档](submission/references/interface.md)，来源核对和术语流程见 [工作流](submission/references/workflow.md)。默认产物包括 `result.json`、`audit.json`、`bilingual.md`、`glossary.json`。

## 验证与边界

本版本在独立目录中通过 42 项自制回归测试，以及 Skill 结构和文本资源包检查。这些测试验证运行流程和受控反例，不是组织方正式案例，也不是科研翻译质量得分。

语义、否定、因果和指代仍须执行 Agent 逐句核验。复杂 PDF 分栏、跨页关系、扫描页和图片公式需对照原页或使用运行环境已有视觉/OCR 能力；本 Skill 不自动复刻原版 PDF，不自带翻译模型或 API 凭据。
