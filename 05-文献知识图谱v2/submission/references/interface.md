# 接口、安装与运行（v1.0）

运行依赖：Python >= 3.10 标准库，无 pip 安装、网络、密钥或模型 SDK。可用 `python3 -B`，有 uv 时可用 `uv run --offline --no-project python -B`。`-B` 避免把二进制 pyc 写进 Skill 包。脚本路径：`/skills/weekly-skill/scripts/evidence_graph.py`。本地例子的所有输入均为合成。

## 1. corpus.json：原文入口

```json
{"case_id":"实际原始ID","sources":[{"id":"paper-1","path":"primary-material.json","doi":"按实际元数据填写或null","title":"实际标题","authors":[],"license":"实际许可或未报告","paragraphs":[{"id":"实际JATS段落ID","locator":{"pointer":"/实际字段路径/0/text"}}]}]}
```

JSON Pointer 按 RFC 6901 转义（`~1` 为 `/`，`~0` 为 `~`），只可指向字符串；不要凭例子猜实际字段。sources.path 相对 `--source-root`，禁止越界。若组织方给出文件 SHA-256 可增加 `sha256`，脚本先核验；输出总会含实际文件 SHA-256。source id、段落 id 不重复。同一规范化 DOI、解析后路径或文件哈希不能登记为两个独立来源：同篇的不同段落归到同一 source，重命名的文件副本也不算第二篇。catalog/build 和查询已保存图时都会检查来源身份；增量加入副本同样失败。

来源文件以单篇原始材料为单位。聚合索引不直接作为多篇 source 的共同原文文件，按官方清单指回各篇原始文件。不同文件哈希本身不证明是不同论文；正文转格式等情况仍须宿主用 DOI/原始出版信息核对，不能仅因脚本检查通过就声称材料独立。

数组位置只接受 `0` 或不带前导零的正整数，拒绝 `-1`、`01`、`+1`、带空白和非 ASCII 数字等 Python 索引扩展；不存在的位置、错误的 `~` 转义、穿过标量的定位均报错。对象键名 `"01"` 或 `"-1"` 本身仍可合法定位，不与数组索引混淆。

其他 locator：`{"xml_id":"p12"}` 读取 XML 元素 itertext（保留原有空白，不补公式）；`{"start":0,"end":200}` 取 UTF-8 文本解码后的 Unicode 字符范围，半开区间，不是字节。重复 XML ID、DTD XML、不存在字段或空段落会失败。不要把 XML 的线性文本误称为排版等价。来源目录中 `locator` 必须指向当前真实文件，不能只把宿主抄录的文本当作原文。

若仅有 PDF：先用实际已有工具导出逐页文本到 `/app/work`，建立真实页码与原始 PDF 哈希/命令的旁置记录，再定位这些文本。此时 `--source-root /app/work`，来源元数据额外记录 `original_pdf` 和解析工具信息；说明证据校验针对提取文本，原 PDF 仍需宿主按页复核。缺 OCR/解析工具就输出 parse_failure，不自动安装。

## 2. records.json：宿主产生的语义记录

顶层 `nodes`、`edges`、`alignments`、`conflicts`、`uncertainties` 均为数组；每条记录有非空唯一 `id`。未使用的数组可省略。可使用实际问题所需的关系名，无预置领域答案。

| 记录 | 必填内容 |
| --- | --- |
| node | id, label, type, scope, evidence |
| edge | id, subject（节点ID）, relation, object（节点ID）, statement, conditions, attribution, polarity, strength, evidence |
| alignment | id, left, right（不同节点ID）, decision, reason, evidence（覆盖两侧来源） |
| conflict | id, edge_ids（至少两条已知边）, reason；证据由对应边回查 |
| uncertainty | id, kind, reason；有可引原文时增加 evidence；缺文件不能编造引文 |

node.type：researcher / material / method / task / metric / conclusion / dataset / condition。scope：concept / instance；researcher、conclusion、condition 强制 instance。

edge.attribution：direct / reported / hypothesis。polarity：affirmed / negated / uncertain。strength：explicit / indirect / uncertain。这些枚举分别表示出处、肯否和文字依据，不能混用。relation 推荐 uses / compares / outperforms / supports / contradicts / measures / reports / evaluated_on，实际需要可用别的非空字符串。条件是非空字符串；复杂条件可用 JSON 文本或另外的 condition 节点表达，须保留作用范围。

evidence 格式：

```json
{"source_id":"paper-1","paragraph_id":"JATS-p12","quote":"逐字连续的原文短引","mention":"节点原文提及；仅节点必填","start":42}
```

quote 最长 1200 字符。start 是该段落内的 Unicode 字符索引；短引唯一时可省略，重复出现必须指定。脚本补 end、locator、source_sha256，不做模糊匹配、大小写替换、空白折叠或语义扩写。其他节点没有 mention 的同名别称不会自动加入 aliases。

实例最多引用一篇论文；关系证据涉及的每个来源必须在两端概念的 mentions 中出现。跨篇支持/矛盾比较若连接源内结论，应记录各原始结论边并使用 conflicts，而不强造一条缺端点来源的关系。

## 3. 正式运行命令

先由宿主按上文写 corpus.json、records.json。以下为 Linux 平台路径；本地直接替换路径。

```sh
python3 -B /skills/weekly-skill/scripts/evidence_graph.py catalog --corpus /app/work/corpus.json --source-root /input --out /app/work/paragraphs.json
python3 -B /skills/weekly-skill/scripts/evidence_graph.py build --corpus /app/work/corpus.json --source-root /input --records /app/work/records.json --out /app/output/graph.json
python3 -B /skills/weekly-skill/scripts/evidence_graph.py query --graph /app/output/graph.json --specs /app/work/queries.json --out /app/output/queries.json
python3 -B /skills/weekly-skill/scripts/evidence_graph.py export --graph /app/output/graph.json --out-dir /app/output
python3 -B /skills/weekly-skill/scripts/evidence_graph.py finalize --case /input/case.json --graph /app/output/graph.json --queries /app/output/queries.json --answers /app/work/answers.json --review /app/work/review.json --out /app/output/result.json
```

完整增量：先保存 `graph-initial.json`，然后在第二条命令增加 `--base /app/output/graph-initial.json` 并使用包含新旧来源的完整 corpus。records 可给全量或 delta；同 ID 的记录须完全相同。新论文先创建新 source/node/edge ID，再显式对齐。旧来源的正文、元数据、段落目录不可悄悄改动。源修订或改判旧决策不在追加接口范围；另开有明确原因的新版本，保留旧图和差异记录。重复运行同 delta 不产生重复节点或新日志。

输出 graph.json 含 sources（真实文本及哈希）、nodes（规范 ID、aliases、member_ids、evidence）、edges（独立断言和条件）、alignments、redirects、conflicts、uncertainties、change_records、records（可重放原始记录）。CSV 保留完整 evidence JSON；以 `= + - @` 开头的文本会前置单引号以避免表格公式执行。

## 4. queries.json：真实执行的查询

数组中每项有唯一 id、question（实际科研问题）和 kind。支持：

- neighbors：node_id 或 term，direction 为 in / out / both（默认 both）。term 匹配完整 label/alias，搜索忽略大小写；这不触发实体合并。重定向旧 ID 仍可查询。
- relation：必须给 relation；可加 term/node_id、direction、source_id、polarity、attribution。
- shared：返回至少两篇独立来源支持的概念；`matched_node_ids` 是共享核心，nodes/edges 还含邻接子图，不要把邻居都称为共享概念。
- conflicts：返回已登记冲突对应的边和解释；无登记不代表经过完整检索后不存在冲突。

其他种类或拼错参数会报错，避免静默忽略条件。查询字段均须为非空字符串，term 与 node_id 只能选一个；数字、数组等错误类型不会被当成“查无结果”。所有查询可用 relation/source_id/polarity/attribution 筛边；shared 的 source_id 同时筛核心节点。筛选是精确等值，不解释自然语言。复杂问题由宿主拆成多个查询，再用返回证据综合回答，不自动推理多跳因果。

```json
[
  {"id":"q1","question":"实际方法在什么条件下关联哪些结果？","kind":"neighbors","node_id":"实际ID","direction":"out"},
  {"id":"q2","question":"哪些概念确有跨篇提及与对齐依据？","kind":"shared"},
  {"id":"q3","question":"哪些比较结论由作者直接报告且不是否定？","kind":"relation","relation":"outperforms","attribution":"direct","polarity":"affirmed"}
]
```

结果含 query、status、matched_node_ids、nodes、edges、evidence、uncertainty、conflicts。即使三个查询都无结果，也要解释真实查找范围与不完整之处，不能伪造命中来达成数量。

## 5. answers.json 与原契约

推荐把最终字段和复核控制分开：`answers.json` 完全按实际 output_contract 填写；另写 `review.json` 并用 `--review` 传入。复核控制示例（仅格式，实际状态和原因必须如实填写）：

```json
{"status":"partial","reason":"真实已完成范围和未完成原因","uncertainty":["真实待核验项"],"semantic_review":false}
```

review.status 使用 success / partial / unable_to_determine / refused，reason 为非空字符串，uncertainty 为数组。成功还需 `semantic_review: true`，表示宿主实际复核过，不是脚本评分。review 不写入最终结果，因此正式字段 status、uncertainty、reason、semantic_review 可以使用原契约要求的其他形状和词汇；宿主负责在最终字段中如实表达对应运行状态。Python 接口为 `finalize(case, graph, queries, answers, review=None)`。

兼容旧的四参数调用：省略 --review 时从 answers 的 status、reason、uncertainty、semantic_review 读取复核控制；status 也可为含标准 `state` 的对象，原对象保留。遇到任意其他正式状态形状或重名字段，使用独立 review，不猜测含义。旧模式下，严格契约禁止且未声明的复核控制字段会移除；显式 --review 模式不会删除 answers 中任何字段。

finalize 要求与 graph 和 queries 同 case，至少 3 个不同 query ID，重新执行全部保存的查询请求并逐项核验完整结果、证据和图哈希。空查询、重复 ID、篡改子图或过期图均失败。graph/queries/sources/change_records/evidence_graph_artifacts 仅在契约明确必填且 answers 缺失时自动补入；可选字段不强制生成。若字段要求其他形状，由 answers 提供。组合契约的分支专属字段也由宿主提供，不猜测应选择哪个分支。

契约支持字段名数组、`{"fields":...}`、普通字段名到说明的映射，以及 JSON Schema（包括只含 required、allOf、anyOf、oneOf 的形式）。字段映射中若字段名与 schema 关键字相同，用 fields 包装以消除歧义。Schema 按 required 判必填，保留契约允许的 null；2 和 2.0 数值等价，布尔值不会当成数字。递归支持 type、properties、required、additionalProperties、items、enum、const、min/maxItems、min/maxLength、minimum/maximum、anyOf/oneOf/allOf，及 title/description/default/examples 注释。**不支持完整 JSON Schema**：如 $ref、pattern、format 等会明确失败，包括未使用的可选字段和分支中的约束，需使用平台已有完整校验器/宿主人工交接；不得自动忽略。不修改 case.json，不把契约解释失败伪称成功。

每次 CLI 成功 stdout 给 `{"status":"ok","output":"..."}`；输入文件或数据校验失败时 stderr 给带 reason/action 的 JSON 和退出码 2，保留已有 JSON 检查点。各命令检查顶层类型，query 检查查询值与图节点别名，finalize 检查 case/graph/queries/answers/review，build 不把损坏或空的 base 当成新建任务。JSON 拒绝重复键、NaN/Infinity 和超出有限浮点范围的值。CSV 导出在写文件前检查节点和边的记录形状；输入校验失败时不改写旧 CSV。查询读取图快照；如原材料改变，重新核验来源并明确建立新版本，不能把旧哈希当作新材料证明。

## 6. 完整合成示例

在本 Skill 目录运行，产物放外部临时目录：

```sh
python3 -B scripts/evidence_graph.py catalog --corpus examples/corpus.json --source-root examples --out /app/work/example-paragraphs.json
python3 -B scripts/evidence_graph.py build --corpus examples/corpus.json --source-root examples --records examples/records.json --out /app/work/example-graph.json
python3 -B scripts/evidence_graph.py query --graph /app/work/example-graph.json --specs examples/queries.json --out /app/work/example-queries.json
python3 -B scripts/evidence_graph.py export --graph /app/work/example-graph.json --out-dir /app/work/example-csv
python3 -B scripts/evidence_graph.py finalize --case examples/case.json --graph /app/work/example-graph.json --queries /app/work/example-queries.json --answers examples/answers.json --out /app/work/example-result.json
```

示意输出（合成材料的接口预期，不是正式结果）：5 个规范节点，5 条独立关系；m-b→m-a、y-b→y-a；两个 Amber 样品不合并。q1 保留 20 C 肯定、60 C 否定和稳定性假说；q2 核心 m-a/y-a；q3 只有肯定的直接改善；q4 no_result，不宣称稳定性不存在。合成 annotations 是手工编写的输入示范，不是自动语义抽取性能证据。
