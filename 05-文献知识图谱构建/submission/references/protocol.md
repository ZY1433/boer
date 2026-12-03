# 接口、映射与核验

## 输入适配

实际 case.json 和 task.md 是任务边界，论文文本是科学事实依据。先枚举实际文件名，再查看 manifest 和 JSON 的 keys；不要从文件名猜内容。脚本的 source-map 是本 Skill 内部接口，不声称组织方使用同样字段。

`inspect --case PATH` 可省略 `--task`，按 case 同目录、上一级目录、`/app/task.md`、当前目录顺序选择真实文件，并返回实际 `task_path`。显式指定的路径必须存在，不回退到其他文件。读取任务之前先写部分结果；已有同 case 的结果和 workflow 不被初始化覆盖，输出属于其他 case 时拒绝继续。`finalize` 也会在读取图、查询和 payload 前创建检查点。case 不可读时不能恢复真实 case_id，只保留诊断。

`source-map.json` 示例（真实键名必须按本次输入修改）：

```json
{"manifest":"corpus-manifest.json","sources":[
 {"source_id":"paper-a","manifest_pointer":"/papers/0",
  "metadata_fields":{"doi":"doi","title":"title","authors":"authors","license":"license"},
  "paragraph_sets":[{"path":"primary-material.json","pointer":"/paragraphs","id_key":"paragraph_id","text_key":"text","location_kind":"jats_paragraph"}]},
 {"source_id":"paper-b","manifest_pointer":"/papers/1",
  "paragraph_sets":[{"path":"secondary-material.json","pointer":"/paragraphs","id_key":"paragraph_id","text_key":"text","location_kind":"jats_paragraph"}]}
]}
```

metadata_fields 值可以是条目内字段名或 JSON Pointer，如 `/metadata/doi`；manifest_pointer 必须指向该论文条目，不能复用第一篇根对象。source_id 优先原标识，缺失时由 Agent 明确分配固定、可复用的标识，仍保持不同 DOI 对应不同来源。

每组 paragraph_sets 的 pointer 指向段落对象数组；嵌套章节可添加多组数组。默认字段 `paragraph_id/text/section` 可用 id_key/text_key/section_key 映射。汇总 material.json 可加 source_key/source_value 精确筛选；不能漏筛后把全文挂到每篇。可加 expected_sha256 检查所指定文件的原始字节 SHA256。每个 source 只选一种权威文本表示导入，同源其他文件用于核对而非增加论文数。XML 模式读取带 id 的 p 元素，行内文本按 itertext 线性拼接，位置保留 xml_id；不声称保留版式或公式二维结构。源字段缺失如实记 uncertainty。

prepare 输出 corpus.json（sources、paragraphs、uncertainty），每段保存原文、原路径、文件哈希、JSON Pointer 或 XML ID。不要自行篡改 corpus.json 以通过引用校验。原材料与预备文本保持一一对应，Agent 需要回读 actual 文件抽样核对。当前不支持无段落 ID 的 XML、任意 PDF 自动抽取或 JSON 字符串数组；这些情况明确报告并写针对输入结构的可追溯适配，不能捏造 paragraph_id 是官方 ID。

prepare 从同一字节快照解析每个文件，并在读取结束后复查文件 hash。每段另保存 `mapping`：JSON 的原 id_key/text_key、可选 source_key/source_value，或 XML 格式标记。`verify-sources --graph graph.json --input-root /input --out source-verification.json` 重新读取 sources.files 声明的原文件，检查 SHA256、段落归属、JSON Pointer/字段或唯一 XML ID、完整原段落；最后再次核对文件 hash。只对图内 quote 与 paragraph 自洽的伪造会在原件比对时失败。此验证不证明科学蕴含、metadata 正确性或文件读取结束后的永久不变性，也不提供操作系统级原子锁。

旧图没有必要 mapping 时返回 `source_verification_mapping_missing`，不猜默认键、不声称通过。可重新 prepare 并 `build --previous old-graph.json`：若旧段原文、来源、定位都完全相同，允许只补 mapping，并写 mapping_updates 记录，节点/边 ID 保持不变。其他差异仍要求显式来源版本。

## extraction.json

顶层 `nodes, edges, alignments, uncertainty`。nodes 必需 `key,source_id,label,type,level,evidence`，aliases 可省略。key 是本文稳定的语义键，不用列表序号、模型随机编号或可变 label；增量复用旧 key。引用格式为 `{"source_id":"paper-a","paragraph_id":"p1","quote":"verbatim text"}`；短引最多 1000 字符，通常选 20–250 字符且包含完整主谓与条件。重复短引提供 `start` 字符偏移，否则拒绝。字节偏移不等同字符偏移。

edges 必需 `from,to,type,source_id,conditions,attribution,polarity,evidence_strength,evidence`；from/to 使用 `source_id:key` 或已生成 ID。两个端点必须属于关系的原论文，概念跨篇等同通过 alignment 表达。关系 ID 为含方向、条件、证据等完整断言的稳定 hash；不同条件/极性/来源是不同边。

conditions 是对象，可含 `sample,method_instance,dataset,temperature,metric,value,unit,time,scope` 等；未报告用 null 或 `not_reported` 并说明。数值、条件、单位都必须出自短引或另外的证据段；不得跨篇拼接数值。复核表在 payload 中按实际任务存储，不能只写“已核验”。

alignments 必需 `left,right,decision,reason,basis,evidence`。merge 只适用于同 type 的 concept，basis 只能是 `explicit_alias/definition_match/external_identifier`，且证据覆盖双方论文。keep_separate 和 uncertain 也保留原因及证据。文本同名只是候选；不使用无依据的数值置信度。保留 local node，用 redirects 表达概念同一，边仍连本文节点，因此任何实验关系不会被重写成跨篇关系。已有 keep_separate 阻止后续矛盾合并；若需纠正已合并概念，生成显式迁移和审计，不悄悄拆旧图。

## 查询

requests.json 是请求数组，例如：

```json
[
 {"kind":"neighborhood","entity":"paper-a:method","direction":"out"},
 {"kind":"relations","filters":{"type":"outperforms","polarity":"positive","conditions":{"metric":"accuracy"}}},
 {"kind":"cross_source"},
 {"kind":"path","from":"paper-a:method","to":"paper-a:task","max_hops":3}
]
```

entity 精确匹配 ID、source:key、label 或已证实 alias；同名多实体会全部返回，不自动消歧，科研问题须用 ID 限定。direction 可 in/out/both。条件是精确匹配，不比较单位或推算数值；复杂比较由 Agent 读取结果、核对条件后在答案中明确推理。cross_source 返回合并概念、未合并候选和实例隔离审计，不意味着所有结果已跨篇确认。path 沿有向边搜索最短路径、最大 8 跳，可以经过有依据的概念 redirect；不把跨条件路径写作科学演绎。

概念 ID 的邻域会扩展到已明确合并的各篇局部节点；若只问某篇的实验关系，加 filters.source_id。邻域扩展及 path 中的每次等同跳转，均在 subgraph.alignments 返回实际使用的 merge 记录，并把对应原文短引加入 evidence。多次合并使用可追溯的对齐链，中间节点也进入子图；不带入无关的 uncertain/keep_separate 记录。没有实际 merge 链时明确失败。等同跳转不计作科研关系跳数，但查找依据消耗 max_scan；对齐节点与证据也受输出上限约束。子图只携带两端都在其中的 redirects，完整映射仍保留于 graph.json。

每个响应有 request/status/subgraph/evidence/uncertainty；保留 negative/cited/hypothesis 原貌。无结果是 `no_match`，不是“论文证明不存在”。至少三个查询实际调用，默认覆盖三类，保存结果后让 finalize 再执行校验。

query 传 `--input-root` 时执行前后原件回查，响应 `source_verification.status=verified`；没有此参数为 `snapshot_only` 并附解释，即使 graph 内校验通过也不代表当前原件已检查。`complete=true` 仅指该请求在已抽取图中按声明范围完成，不代表论文全部知识已经抽取。

单条请求可加 `limits` 对象；默认 max_nodes=200、max_edges=500、max_evidence=1000、max_scan=50000、max_bytes=256000。max_scan 计图中节点/边/对齐条目、路径搜索的边访问及对齐证据链查找；max_bytes 计单条 JSON 响应序列化后的 UTF-8 字节（不是整批文件或进程总内存上限）。对应可配置硬上限为 2000、5000、10000、500000、2000000。参数须正整数，不接收 bool；未知参数拒绝。示例 `{"kind":"relations","filters":{"source_id":"paper-a"},"limits":{"max_edges":100}}`。超限返回 `query_limit_exceeded` 和 CLI 退出码 2，不静默截断、不输出 no_match、不覆盖既有查询结果。收窄请求或在合理范围显式提升上限，不能把已失败结果表述为已完成。

## 输出契约与审计

payload.json 由 Agent 按本次 output_contract 填写，不是固定模板答案。字段模板保留未知字段，缺失字段保留 null 并登记 partial，嵌套对象不能被标量覆盖。JSON Schema 则验证真实 payload，可选字段不强塞 null，必填项缺失或类型错误会失败。case_id 强制取输入。校验通过后写 workflow.json 保存完整图、查询、来源、状态、改动和原始契约；JSON Schema 结果不添加 _workflow，字段模板仍保留此内部审计字段。契约必须允许题面要求的 case_id。semantic_review 为 Agent 自报复核，作为控制信息进入 workflow，只有契约根 properties 显式声明时才同时进入结果。

格式在 output_contract 根层识别：含 $schema、对象形式的 properties 或 type="object" 时按 JSON Schema 处理；其他映射按业务字段模板展开。模板内部的 description/type/$ref/properties 可作业务字段名，不改变格式；缺失模板字段仍保留 null，不推测自然语言说明中的类型。

JSON Schema 验证依赖 requirements.txt 中的 jsonschema==4.26.0。使用声明的 $schema 方言，缺省为 Draft 2020-12；未知方言和不合法 schema 明确失败。验证包括嵌套对象、数组元素、required、enum、组合条件、额外字段和本地引用等标准约束。format 保持注解语义，不声称验证日期、网址等业务含义。外部引用不发起网络或本地文件读取，需将定义嵌入契约并使用本地指针。NaN/Infinity 不能作为最终结果数值。

校验在状态调整后、写出最终 result/workflow 前执行；失败不替换既有文件。finalize-diagnostics.json 保留最多 25 项 validation_errors，包括 instance_path、schema_path 的 JSON Pointer、validator、message；另保留异常类型和 traceback。缺少验证库时给出 uv 安装运行命令，不跳过校验。首次执行只有检查点时，它保持 partial 和未验证状态；不能为了通过 schema 而编造事实。

若计算状态为 partial，payload 中 success/succeeded/completed/ok/成功会调整为 partial/部分完成，调整后的值仍须通过契约枚举检查。其他状态词由 Agent 按契约填写。inspect 是早期检查点，未知字段可能为 null，workflow 明确标记它不是已通过契约校验的最终结果。

finalize 传 `--input-root` 后会重新执行各查询及原件校验，将实际结果写入 workflow.source_verification；不会信任历史 queries.json 中的 verified 标签或旧 verification 报告。没有 input-root 则明确 snapshot_only/partial，不能沿用过期报告假称已回查。

graph.json 是完整主格式，GraphML 为有向多重图，节点/边 record 存完整 JSON；CSV 的 evidence/conditions 是 JSON 单元格。alignment-audit.json 保存决定和 redirect，不丢旧 ID。没有输出二进制图示或 Office 文件，故无需伪造 PDF/PNG 预览。

从旧图追加：`build ... --previous /app/output/previous-graph.json`。源论文记录或文本变化会报错；新论文可追加。重新导入同一 extraction 不应新增节点/边/对齐或改动记录。旧节点 ID 恒定，概念新旧对齐优先保留旧 canonical ID；两个已存在概念合并时仍保留两者 ID，以 redirect 留痕。

每次有实际变化才追加 changes 条目。已有节点补充信息记录为 updated_nodes 数组，每项含 id、added_evidence、added_aliases，保存本次新接受的完整证据/别名记录；来源、新节点、新边、对齐与旧映射升级沿用原字段。新增不确定性记录在 added_uncertainty。只补证据、别名或限制也有日志；完全重复导入不会制造空日志。旧图的历史 changes 保留原貌，不补造过去未记录的事件。

## 自查与失败处理

先 `validate --graph ...`，再检查原文蕴含。重点查：综述引用误当作者实验、否定遗漏、比较方向、条件缺省、方法概念混为实例、表格线性化错列、根作者传播、同格式假跨篇、JATS 假页码。图谱无边不一定失败，但须解释任务覆盖差距。大文本按 source/章节逐步处理，保存 coverage ledger；不要截断后宣称完整。脚本错误必须有具体诊断；先前有效文件不被失败构建覆盖。

CLI 的预期输入错误返回 2，未预期异常返回 1。每次命令在输出文件同目录（export 为输出目录，validate 为图所在目录）更新 `<命令>-diagnostics.json`；失败时包含 exception_type、error、traceback 和修复提示，同时发到 stderr。成功重试将该命令诊断更新为 ok，避免读取上一次错误。诊断目录不可写时在 stderr 报告写入失败并保留原始异常。部分检查点的 workflow 明确标记契约校验尚未完成；文件存在不代表正式交付成功。
