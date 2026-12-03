# 文献知识图谱构建

从科研论文建立可回查原文的实体、关系和概念对齐图，支持邻域、条件关系、跨论文审计与有向路径查询。参赛 Skill 为 [submission/SKILL.md](submission/SKILL.md)，完整接口见 [protocol.md](submission/references/protocol.md)。

## 使用

运行环境为 Python 3.10+。图谱核心和字段模板使用标准库；JSON Schema 输出契约需要 `jsonschema==4.26.0`，依赖列于 `submission/requirements.txt`。将 `submission/` 安装为宿主 Agent 的 Skill 目录，由 Agent 阅读实际论文、抽取实体关系并复核语义；脚本负责证据校验、稳定编号、查询、增量日志和导出。

在本项目目录运行合成示例：

```sh
uv run --no-project --python 3.11 python -B -X utf8 submission/scripts/demo.py --out /tmp/evidence-graph-demo
```

示例包含两篇明确标为 synthetic 的材料，生成 7 个节点、5 条关系、5 个查询，以及 JSON、CSV、GraphML 文件。示例用于说明调用方式，不是平台正式案例答案。

## 验证

```sh
uv run --no-project --python 3.11 --with jsonschema==4.26.0 python -B -X utf8 -m unittest discover -s tests -v
uv run --no-project --python 3.11 --with jsonschema==4.26.0 python -B -X utf8 tests/run_cli.py --run-root /tmp/evidence-graph-demo --report /tmp/evidence-graph-cli.json
```

本轮 73 项单元与回归测试、5 项独立验收通过；字段模板和 JSON Schema 两种契约分别跑通 8 步 CLI 流程，图及最终 JSON Schema 校验通过。

inspect 自动定位 task.md，先保存部分结果；失败不覆盖已有同 case 结果。各命令输出 <命令>-diagnostics.json，保留异常类型、消息和完整 traceback。JSON Schema 的错误类型、必填项缺失或非法枚举会阻止最终写入并指出字段路径；可选字段不再自动填成可能非法的 null。缺少验证依赖时明确报错并保留检查点。

节点与关系使用论文标识、段落标识和原文短引；原件回查核对文件哈希与正文。不同论文的物理样品、实例、条件和数值不因名称相似而合并。增量操作保留既有 ID；超过查询预算明确失败，不将截断结果标为完整。

这些检查只验证合成数据和约束行为。科学语义正确性仍由宿主 Agent 结合原文判断；本地未运行平台固定案例、官方 Harness 或基础 Agent 对照，不声称取得正式分数。

## 调研与提交

实现前比较了 Microsoft GraphRAG 和 HKUDS LightRAG 的能力、许可证及社区问题，详见 [开源调研与决策.md](开源调研与决策.md)。本项目采用独立的轻量实现，没有引入两个框架或复制其代码。

对应玻尔题目：[阅读15｜文献知识图谱构建](https://play.bohrium.com/challenge/product-arena-10-760d1a0b)。提交材料为 `submission/` 下的 8 个文本文件，仓库额外提供测试与说明。作品直达链接写入 [GITHUB_URL.txt](submission/GITHUB_URL.txt)，用于公开链接附加分核验；实际得分由平台评审决定。

本轮可靠性修复已完成本地验收；正式评测状态以平台记录为准。本地测试通过不代表已经确认或消除历史 RuntimeError 的根因。
