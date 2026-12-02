# 复核与任务覆盖

`review-plan` 只计算绑定并生成待填写表，不判断科学支持关系。Agent 阅读本次实际材料后填写 review.json，build 用 `--review` 加载。复核是可追查的 Agent 判断，不等于外部专家认可或自动科学真值检验。

## 绑定

- `case_id` 保留原值和类型。
- `input_fingerprint` 绑定原 case、实际 task 文件字节和材料哈希/来源元数据；不包含机器上的绝对路径。
- `assertions.<id>.fingerprint` 绑定该候选的完整内容，包括原有 review、全部 evidence 与 qualifiers。
- 改断言、引文或任务后，不复制旧指纹；重新执行 review-plan 并复核新内容。来源重新提取或版本更新也需要新复核。

## 分项证据

每个 accepted 候选均有 `decision` 与六个 facets：subject、relation、object、quantities、conditions、polarity_modality。`decision` 初始为 pending，复核完成后才设为 approved；不支持者应修改 claims 中状态并说明限制，再生成新表。

每个 facet 包含 `status`、`evidence`、`reason`。status 为 supported 时，evidence 是该候选 evidence 数组的 **从 0 开始的编号列表**，至少一个，必须引用 supports/context 片段；reason 写出该片段具体支持什么。quantities、conditions 若确实不适用，可用 not_applicable、空 evidence，并写原因。主体、关系、对象及否定/模态不可省略。没有数量的陈述不必寻找数字，有数值时须检查单位、范围和分母。

例如：条件 facet 引用 `[0, 1]`，说明第 0 段给出暴露剂量与时间，第 1 段的“该暴露”指向它；不能只引用结果里的一个普通单词而宣称覆盖整条定量结论。脚本核对引用编号、记录完整性与快照；“最小充分”仍须逐项阅读判断。

## 覆盖记录

`coverage` 字段：

- `scope`：实际任务要求的论文、章节或问题范围。
- `expected_minimum`：任务明确要求的候选数量下限；未要求数量填 null，不能擅自降低要求或凑数。
- `reviewed_claim_ids`：本次逐条检查的全部候选 ID，包含 uncertain/contradicted/unsupported。
- `reviewed_units`：已阅读的 `{source_id, unit_id}`；至少覆盖全部引用所在段落，范围是否完整由 Agent 对照 task 判断。
- `omissions`：未处理章节/页/问题及原因，完成时为空数组。
- `complete` 与 `rationale`：是否覆盖任务、判断依据。未达数量、存在遗漏或未完成时保持 false，并交付诚实 partial。

脚本检查 ID/段落是否存在、候选是否全部列入、数量下限及遗漏标记。它不会从 task 自行推断目标数量，也不会证明 Agent 声称读过的内容确已正确理解。正式输入、真实运行记录及平台对照仍是效果依据。

## 状态与导出

缺复核或复核失效的 accepted 降为 uncertain，保留原始候选于 candidate_assertions，RDF 只接收本轮有效复核的 accepted。覆盖不完整时可保留已经复核的 RDF，但整体状态为 partial。补齐后可以重跑。

输出目录按任务隔离。init/build 开始时将旧 nanopublications.json 置为本轮 partial，并清空旧 RDF；异常时写 failed 和空导出，防止下游误读上轮答案。写入每个文件使用临时文件替换；这不是多个进程之间的事务或锁，不并发写同一输出目录。
