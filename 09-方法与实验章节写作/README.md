# 方法与实验章节写作：参数与方法证据对齐

主交付是 [submission/SKILL.md](submission/SKILL.md) 及其引用的文本资源，供官方 DeepSeek Harness 的现有 Agent 加载。没有额外模型服务、API key 或在线依赖。对应[写作09赛题](https://play.bohrium.com/challenge/product-arena-05-64faa4a2/guide)。本仓库提供实现、测试与合成示例，比赛结果以平台实际记录为准。

实现前的两个开源实现、许可证、社区反馈与逐项匹配分析见 [调研对比.md](调研对比.md)。采用独立标准库实现，未复制上游代码。

## 本地运行

依赖 Python 3.11+，已安装 uv 时优先使用 uv；无需安装Python第三方包。

```powershell
uv run --cache-dir .uv-cache --no-project python -B -m unittest discover -s tests -v
uv run --cache-dir .uv-cache --no-project python -B examples/run_demo.py --run-dir work/demo-01
uv run --cache-dir .uv-cache --no-project python -B submission/scripts/evidence.py package-check submission
```

也可直接用 `python -B` 执行。`--run-dir`用全新目录；初始化拒绝覆盖已有运行，避免丢失产物。示例源文件在examples/materials，人工根据该合成示例制作的账本在examples/ledger.json。它是接口教学，不能拿去回答正式案例；submission内不含此账本或样例答案。

验证范围见[验证说明](验证说明.md)，可用上述命令重新运行合成演示。演示应为partial：缺少执行日志、硬件/环境/版本/命令和统计细节，不能冒充完整科研结果。

## 平台加载

把submission目录内文件作为 `/app/submission` 内容，平台安装到 `/skills/weekly-skill`。不要打包根目录原始题面、调研、tests、examples、verification、uv缓存或生成输出。工具 `package-check` 检查50文件/单文件500KB/总2MB/UTF-8/无符号链接约束。

运行时先读真实 `/input/case.json`、`task.md` 和资源入口，初始化诚实partial，索引真实材料，再由Agent完成语义阅读和写作；完整步骤见SKILL.md。官方案例字段未知，内部ledger只是辅助工具，不替代平台输入。未知输出字段保留并明确缺口，可通过`--contract-values`映射真实结果。支持描述字典、字段列表和常见JSON Schema；自然语言合同和复杂schema保留人工核验项，不自动宣称符合。

生成：manuscript.md、parameters.md、evidence-locations.md、ledger.json、provenance.json、questions.json、changes.diff、result.json和check.json。每条证据含文件、SHA-256、行范围及精确原文片段。参数按名称/对象/阶段/运行组合判断冲突；不同训练和测试条件不会合并。同范围冲突不自动取舍，全部保留并降为partial。

## 独立审查后的改进

首次compose只生成partial和`work/review-template.json`。宿主实际核对稿件、任务、原始材料与格式后，以模板binding建立`work/review.json`，填写reviewer/reason并确认semantic_verified、task_verified，再用原compose参数加`--review work/review.json`重跑。`ledger.reviewed=true`不能单独宣告完成。不要脚本自动批准审阅。

审阅绑定来源、索引、case/task、台账、映射及最终稿；来源更正后重新index也不能复用旧稿或旧review。compose或check失败会撤销活动成功状态，旧产物保留在output/history。最终应同时读取result.json、provenance.json、run-state.json和check.json。

正文数字与所引证据核对，大整数采用Decimal；显式calculations支持两操作数加减乘除。推导的单位与科学含义仍由宿主核验。合法Python集合、bytes、复数作为候选原文保存，不再导致索引失败。

通过`presentation`关闭标题、脚注和审计附录可交付纯段落；`edit.start_byte/end_byte`配合`--previous`只替换指定UTF-8区间，选区外字节保持不变。原稿须位于output之外。详细字段见[台账说明](submission/references/ledger.md)。

本轮42项回归通过，正常局部成稿与冲突保留两例均已实际运行；详见[验证说明](验证说明.md)。这些是开发验证，不是官方平台评分。

## 能力与边界

脚本对UTF-8文本取证，Python赋值用AST静态提取，其余配置/日志做词法候选检索；候选不完整，也不是已确认事实。PDF、Office、扫描件由Agent按平台resources.yaml调用真实可用的解析/渲染工具，保留原件来源和页码，脚本不伪装通用转换器。

章节须由Agent依任务组织可编辑成稿；工具核验引用定位、参数值存在性、来源变化、冲突、六类要素覆盖和合同基础形状。语义蕴涵、适用性、单位以及科学正确性仍需Agent核验。格式需求如DOCX/PDF属于Agent交付义务，当前本地脚本原生产物仅Markdown/JSON；缺少转换工具时诚实partial。

失败码：0表示命令成功或机械检查通过（可能仍为partial），1表示check/package-check失败，2表示输入、读取或证据错误。compose证据错误保留初始化结果并输出validation-errors.json。不得仅看进程退出0就判断科研任务完成。

本地测试覆盖机械流程及异常，未获得正式三案例、平台模型native trace或白板，未宣称实际评分/质量增益。后续维护以失败案例新增行为回归、定期核查许可证和社区状态为准。提交目录的GITHUB_URL.txt提供公开实现链接与SKILL.md入口；测试、示例和验证说明不作为正式答案提交。
