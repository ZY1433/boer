# 文献知识图谱 v2

从官方“阅读15｜文献知识图谱构建”题面独立设计。宿主 Agent 读真实论文、抽取和审查；本地 Python 校验证据、处理显式对齐、执行查询、保存增量及导出 JSON/CSV。运行不需要第三方包、模型服务或 API key，不使用 LightRAG。

正式 Skill 为 [submission/SKILL.md](submission/SKILL.md)。部署时只把 `submission/` 内容放到 `/app/submission/`；平台会安装到 `/skills/weekly-skill`。仓库测试、调研和本地运行记录不属于 Skill 提交包。没有正式案例答案、隐藏白板或测评分数。

## 方法与限制

选择“有段落证据的条件化关系与保守对齐”这一明确问题。来源必须指向实际文件，保存 SHA-256；短引精确匹配，重复短引必须给字符位置。概念合并保留 member_ids 与 redirects，物理样品/研究结论等实例不跨论文合并。每条关系保留方向、条件、肯否、转述/假说，不把共现当关系。

[开源比较](research/open-source-comparison.md)记录 LangExtract 与 Microsoft GraphRAG 的原仓库、维护状态、社区实际反馈及取舍。只借鉴公开设计原则，没有复制其源码或引入运行依赖。

脚本只能验证字面与结构。科学蕴含、关系方向是否忠实、实体同一性、覆盖率仍需宿主审查。没有自带自动 PDF/OCR；源修订和改判已有对齐不支持在追加模式下覆盖；跨篇实例身份识别不在本次范围；JSON Schema 仅支持明确子集，未知约束报错交接。正式相对增益需平台同输入对照，合成测试不证明该增益。

## 本地运行

需要 Python 3.10+；开发优先 uv。以下命令在本目录运行，离线且无需安装依赖：

```powershell
uv run --offline --no-project --cache-dir .uv-cache python -B -m unittest discover -s tests -v
uv run --offline --no-project --cache-dir .uv-cache python -B tests/local_demo.py
uv run --offline --no-project --cache-dir .uv-cache python -B tests/audit_submission.py
```

没有 uv 时，把 `uv run --offline --no-project --cache-dir .uv-cache python` 换为已有 `python`。完整平台路径和 JSON 中间接口见 [运行指南](submission/references/interface.md)。

演示只用 `submission/examples/` 中两篇**合成文本**与手工标注接口例子，实际运行 catalog → 第一篇 build → 第二篇增量 build → 4 个 query → CSV export → finalize → 重复增量校验。输出在 `.tmp/demo/`，其中 `run-receipt.json` 保存实际命令、退出码、耗时、源哈希；不会写入提交包。预期：5 节点、5 边、2 次版本记录，查询状态 ok/ok/ok/no_result；两个同名 Amber 样品保持不同节点。稳定性是假说，20 C 与 60 C 的不同结果不自动算矛盾。

测试覆盖：虚构短引、重复短引、未知来源、同名实例隔离、冲突合并、方向/否定/假说、XML/JSON/文本来源、重复论文来源、无结果、增量编号和幂等、旧记录不可覆盖、严格输出契约、篡改查询拒绝、CLI 失败保留旧产物。新增回归覆盖契约组合/可选字段/允许空值/数值等价、独立复核文件与正式字段重名、同篇拆分和副本、非法 JSON Pointer、错误数据类型及隔离调用。测试不调用模型、不使用正式案例。

正式调用推荐 `finalize --review /app/work/review.json`：answers 按实际契约保存，内部复核状态另行传入，避免字段形状冲突。保持 Python 标准库运行；不支持的 JSON Schema 约束仍会明确报错交接。

## 提交与维护

- 官方题面快照：[official-task.md](research/official-task.md)，来源：[赛事题目 API](https://play.bohrium.com/api/challenges/product-arena-10-760d1a0b)。没有对题面以外的正式输入结构作隐藏假设。
- 包限制：最多 50 个 UTF-8 文本文件，每文件 500 KB、合计 2 MB、无符号链接。运行二进制产物不进 submission；使用 `-B` 防止生成 pyc。
- 接口版本 1.0，兼容 Python >=3.10。当前维护范围是本目录脚本、语义规则、接口例子和行为测试；修改后运行上述三个命令并按中文 Conventional Commits 本地提交。
- [GitHub 上的 v2 Skill](https://github.com/ZY1433/boer/tree/main/05-%E6%96%87%E7%8C%AE%E7%9F%A5%E8%AF%86%E5%9B%BE%E8%B0%B1v2/submission) 与提交包中的 [GITHUB_URL.txt](submission/GITHUB_URL.txt) 指向同一目录。

文件布局：`submission/` 为交付包，`research/` 为官方快照与取舍，`tests/` 为离线行为验证和演示，`pyproject.toml` 描述零依赖 Python 项目。
