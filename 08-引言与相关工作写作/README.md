# 引言与相关工作写作：Evidence Intro

面向科研写作 Agent 的 Skill。把“论断 → 来源 → 文献分组 → 研究空白 → 本研究贡献”保存在可检查的证据台账中，生成可编辑稿件，并检查引用、数字、修改范围与原始输出契约。

宿主 Agent 负责阅读原文、判断与写作；Python 标准库脚本负责可重复的机械核验。支持完整引言、只写相关工作和仅修改指定选区，无额外模型服务或 API key 配置。

对应赛题：[写作08｜引言与相关工作写作](https://play.bohrium.com/challenge/product-arena-04-4b82ad21/guide)。公开实现与本地验证已备齐；比赛成绩以平台记录为准。

## 文件

- [submission/SKILL.md](submission/SKILL.md)：平台加载入口。
- [workflow.py](submission/scripts/workflow.py)：prepare、build、finalize 三阶段辅助程序。
- [证据台账](submission/references/ledger.md)与[输出契约](submission/references/output-contract.md)：字段与审阅要求。
- [调研对比](调研对比.md)：STORM、OpenScholar 的官方实现、社区 issue 与任务匹配度。
- [发布验证](发布验证.md)：回归测试、定向试用与已知边界。
- `examples/`：明确标记的合成输入和接口台账，供理解用法，非官方案例或正式答案。
- `tests/`：回归测试与提交目录检查。

## 本地使用

Python >=3.10，无第三方运行依赖。推荐 uv；没有 uv 时可将 `uv run --offline python` 换成 `python`。

```powershell
uv sync --offline
uv run --offline python -B -X utf8 -m unittest discover -s tests -v
uv run --offline python -B -X utf8 tests/check_bundle.py
```

在本项目目录运行合成示例，输出保存在 local-run：

```powershell
uv run --offline python -B -X utf8 submission/scripts/workflow.py prepare --case examples/input/case.json --task examples/input/task.md --work local-run/work --output local-run/output
uv run --offline python -B -X utf8 submission/scripts/workflow.py build --ledger examples/ledger.json --input-root examples/input --work local-run/work --output local-run/output
```

随后由宿主阅读 `local-run/output/manuscript.md`、evidence.json、audit.json 和原始材料，检查事实、格式、引用及原始契约。从 `local-run/work/final-review-template.json` 建立实际审阅记录 `local-run/work/final-review.json`，填写 reviewer、reason 等字段，仅在真正审阅通过后确认语义和格式。审阅绑定最终稿、台账、原始材料及 case/task 的字节快照；不能复用其他机器或旧版本的审阅声明。

```powershell
uv run --offline python -B -X utf8 submission/scripts/workflow.py finalize --case examples/input/case.json --ledger examples/ledger.json --native examples/native-result.json --review local-run/work/final-review.json --input-root examples/input --work local-run/work --output local-run/output
```

`native-result.json` 仅是本合成示例的接口演示。真实任务要重新阅读输入、原创台账与正文、按真实 `output_contract` 填写结果并审阅，不能复用示例答案或自动勾选审核。

### 其他合成配置

| 任务 | 台账 | 任务说明 |
|---|---|---|
| 四要素编排为无标题两段 | examples/two-paragraph-ledger.json | examples/input/task-two-paragraphs.md |
| 只改相关工作并保护其他字节 | examples/scoped-edit-ledger.json | examples/input/task-related-only.md |

以上配置替换 prepare 的 task 和 build/finalize 的 ledger，并使用各自独立 work/output 目录。字节选区按 UTF-8 计算；原稿保护范围及换行原样保留。两段配置还展示带来源和单位的 `12% − 8% = 4 个百分点` 推导。只支持受限的两数减法，不执行任意表达式。

## 输出与状态

| 文件 | 用途 |
|---|---|
| manuscript.md、references.md | 可编辑正文和独立参考表 |
| result.json | 实际原始契约字段与 case_id |
| evidence.json、audit.json | 论断/来源定位、分组、空白、贡献及检查项 |
| changes.diff | 相对于原稿的修改 |
| contract-check.json | 原始契约检查及待处理问题 |
| final-review.json | 绑定文件哈希与输入快照的审阅记录 |
| execution-status.json | 独立运行状态和未解决事项 |

prepare 先保存诚实的 partial；build 渲染与审计；finalize 检查审阅绑定和契约。退出码 0 表示对应机械阶段通过，2 表示 partial，1 表示执行失败。build 通过不代表整个案例已完成。来源更正、提取文本或任务变更会使旧审阅失效，必须重读、重建和重新审阅。

已披露且有证据的研究局限可记录在 limitations；真正缺材料或未完成要求记录在 uncertainty，并阻止完成。未经核验的成功状态会被拒绝，候选与旧结果另存，保留可编辑的部分结果。

## 平台交付

只将 `submission/` 下的文件交付到 `/app/submission/`，平台安装到 `/skills/weekly-skill`。运行时读取实际 `/input/case.json`、task.md 与材料，在 `/app/work` 工作，向 `/app/output` 输出真实结果。不要把 examples、tests 或本地试用稿当作正式答案提交。

提交目录包含四个运行文件和 `GITHUB_URL.txt`，后者提供公开 Skill 目录链接及入口文件名。资源均为 UTF-8 文本，检查限制为最多 50 文件、单文件 500KB、合计 2MB、无符号链接。

## 能力边界

48 项回归和三个定向试用验证了具体接口、格式适配与审阅失效机制，尚不能证明写作质量普遍优于基础 Agent。语义准确性、文献重要性、研究空白价值仍需宿主判断；哈希或 quote 存在不等于语义蕴含证明。

JSON Schema 只支持文档列出的子集；未支持项保持未核验。PDF/OCR 由环境工具完成，提取需原页核对；Office/图形任务还需宿主生成真实文件和预览。作者-年份为基础格式，不声称严格符合任意期刊规范。

上游调研只借鉴方法，未复制源码或下载模型/语料。公开可读不代表授予未声明的许可证；本项目未另行指定开源许可证。
