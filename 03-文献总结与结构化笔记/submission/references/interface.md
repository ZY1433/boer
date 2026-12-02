# 字段、证据与正式契约

## 文件和 ID

`manifest.json.documents` 每篇含 source_id、原路径、SHA256、parser、pages、warnings、blocks 与 outline。source_id 是文件 SHA256 的前 12 位；块 ID 按提取次序编号。相同文件重复索引 ID 不变；不同内容重新计算哈希。页码是物理 PDF 页，1 起始；不是印刷页码。TXT/Markdown 默认 page=null，以源文件行号定位；仅真实 form feed 才产生页界。PDF bbox 为点单位、左上角原点 `[x0, top, x1, bottom]`。

v1.1.0 保存索引摘要和 case/task/source 哈希，finalize/search/render 使用前核验。不要编辑 manifest、放宽其契约或改写原文块。相同输入重新 prepare 不覆盖草稿；修改输入或使用旧版工作目录时选择新 work 目录。摘要只能发现未同步的修改，不提供对主动重算摘要的攻击者的认证保证。

## Agent 笔记对象

prepare 生成的是待填草稿，不是摘要。每篇 documents 项的 `outline` 列表顺序是论文顺序；每项 `{section_id,title,level,status,block_ids}`。复核后 status 可设 reviewed。修正层级/顺序只改 outline，原始 blocks 不改。所有 blocks 必须且只能出现一次；顺序改动写 change_records，包括实际视觉证据。不能随意省略参考文献，应为该节写 excluded_sections 理由。

v1.1.1 的编号式标题候选按编号深度分层（最多 6），仍需核对是否实际标题。notes.md 在总标题和文档标题下按源 level 分层；Markdown 最深为 H6，源 level 5/6 会明确标注 `source level`，完整层级仍在 notes.json。未编号区域 level=0 按顶层章节显示。

note 最小形式（全部内容均为示例）：

```json
{
  "id": "n-results-1",
  "section_id": "使用实际节ID",
  "kind": "finding",
  "text": "在25摄氏度条件下，12个传感器的校准误差为1.2 mV。",
  "conditions": ["12个传感器", "25摄氏度"],
  "uncertainty": ["未证明可推广到其他温度"],
  "evidence": [{"block_ids": ["使用实际块ID"], "quote": "使用来自该块的原文短引文"}],
  "tags": ["calibration"],
  "aliases": [],
  "relations": []
}
```

kind 枚举 question/data/method/finding/limitation/concept/interpretation。多块引文只允许连续原始块，quote 只归一化空白，不改数字、大小写、正负号或标点。优先短句证据，避免整页引文；同条笔记可有多个分离的 evidence，至少一个位于它所属章节。机械校验不验证蕴含关系，译文忠实度由 Agent 检查。

block_ids 应准确覆盖 quote 实际命中的块，不能用宽泛范围制造跨节证据；有多个匹配位置时缩小范围。conditions/uncertainty 必须是字符串列表，text 为非空字符串；Markdown 输出会转义笔记文本，不能在其中嵌入新章节。outline.level 为 0–6 的整数；无来源标题依据、遗漏实质章节或某篇没有笔记时保留 partial。

v1.1.1 的数值检查精确比较十进制及 ASCII e/E 记数，统一 U+2212 负号、规范三位逗号分组和前导小数，并联合核对数值、常见单位及紧邻的比较符。正文对照该 note 的引文，conditions 可对照本篇正文，避免结果短引文未重复方法条件时误报；文内出现仅是词面支持，不证明条件适用性。多个引文/块分开解析，不能拼接制造单位或比较符。仍不支持 ×10^、上下标指数、空格千位分组、汉字数字或自然语言不等式，也不验证计算推导、单位换算、变量对应、否定、因果和语义蕴含。

v1.2.0 在数值集合检查之外补充有限语义风险规则：按可识别的 before/after 或前后转变角色比较数值；比较同指标或唯一可对应的统计显著性断言的肯定/否定；对照本篇正文中的明确范围限制，提示正向绝对化表达的冲突。该检查不能证明任意变量、否定或自然语言蕴含。正确的反向叙述顺序、匹配的中英文转述和有限的“所有已测试温度”等表达需保留正常路径。

这些风险进入原有 warnings，状态为 partial，不改写用户笔记。notes.md 会展示全部待复核警告；修正后重新 finalize，无警告且契约合法时才恢复 success。不能通过 semantics_checked 或 resolved_warnings 手工勾选将语义风险豁免；没有警告也不代表已完成通用语义证明。

v1.2.1 按具体指标和 before/after 时点分别绑定数值及单位，支持明确的多指标列表及同一引文中相邻句的“分别／respectively”。明确重排后的名称优先于之前的列表顺序；数值不会排序后配对。两个指标的值相同，也保留各自身份。省略列表只在当前引文内继承，独立引文之间不借用；每条引文已明确给出的指标和时点可共同作为证据。

列表数量不齐、没有先行指标列表或重复指标造成歧义时，不能靠猜测生成对应关系，需补全描述或拆成逐指标 note。自动语义检查仍只覆盖有限明确表达和指标别名，不能将其通过等同于任意自然语言推理已经得到证明。

fields 固定包括 research_question/data/methods/findings/limitations；每项 `{status,note_ids,reason}`。reported 需要有效 note ID，not_reported/uncertain/not_applicable 需要具体原因；pending 不可获得 success。作者没专设 limitations 节时，也要读讨论、外推范围和方法条件，不能凭标题缺失推断没有局限。

reported 字段引用的 kind 必须分别为 question/data/method/finding/limitation。concept 或 interpretation 可作为补充笔记，不能直接冒充这五类作者报告。

review 含 structure_checked、semantics_checked、read_sections、visual_pages、resolved_warnings。resolved_warnings 是对象列表，格式 `{code,page?,reason}`，与原始 warning 对应；PDF布局审查 code=pdf_layout 不带 page，稀疏页 code=sparse_page 带实际 page。只有实际检查才填写；图表或扫描页读不清，保留警告。

completion 形如 `{"task_checked":true,"requirements":[{"requirement":"实际task.md要求","status":"satisfied","evidence":"n-question, n-results"}]}`。evidence 使用已存在的 note ID，可用逗号、分号或空格分隔；跨文档重名必须写 `source_id:note_id`，成果路径不能替代 note 引用。未满足改 status=partial，说明证据缺口。

requirement 必须填写非空的实际任务要求；空白或缺失时不能视为已完成。这一结构检查不证明填入的要求已覆盖 task.md 全部内容，Agent 仍须逐项核对。

## output_contract 的真实处理

支持：JSON Schema（含 properties/required、$defs、本地 $ref、嵌套对象数组、additionalProperties 等）、schema/json_schema 包装、fields/required_fields 名字列表或 `{name,type,...}` 描述列表、直接字段字典。JSON Schema 由 jsonschema 按声明版本验证；远程引用不会自动上网读取。只有描述文本而无明确字段时应由 Agent 依据实际要求写适配，不猜测隐藏测试。

prepare 逐项保留契约到 manifest，并生成递归类型骨架；数组初始为空，标量初始 null。它们只是可恢复检查点，可能暂时不满足非空/类型约束；run_state 明确记录。最终 success 必须通过真实契约验证。

canonical.json 提供 case_id/status/result/sources/uncertainties/change_records。result 就是完整 Agent notes 对象。字段名相同自动拷贝；字段名不同、嵌套不同须显式 mapping。例如真实契约要求 `{case_id, status, paper_notes:{entries:array}, provenance:array}`：

```json
{
  "/paper_notes/entries": "/result/documents",
  "/provenance": "/sources"
}
```

使用 `finalize ... --mapping /app/work/mapping.json`，目标 JSON Pointer 可使用 RFC6901 的 ~0/~1 转义。工具不把不认识的字段用同义词猜过去。需要不同状态枚举、特殊摘要字段、逐项 question-answer 输出等，Agent 按真实要求填写 result.actual.json，通过 `--result` 验证，仍完整保留笔记、证据与运行状态。若 actual result 的 status=success，而核验仍有警告，脚本拒绝；其他自定义状态名称由 Agent 与实际状态正确映射。

case_id 保持原 JSON 类型与值；result/sources/uncertainties 等同名权威字段必须与已验证 canonical 一致，mapping 也不能改写其嵌套内容。不同业务结构请使用不同目标字段映射。非标准 status 枚举仍可由 Agent 适配，canonical/run_state 始终保存 success/partial 核验状态；脚本不猜测自定义枚举的含义。JSON 中 NaN、Infinity 和溢出的非有限数值被拒绝。

契约失败返回 2，拒绝结果存 work/result.rejected.json，输出保留诚实 partial 检查点及已完成笔记。修复实际缺失字段后重新 finalize；勿删除 required 或放宽原契约。case_id 始终保持原类型和值。独立产物可供人工接管，即使契约暂时无法满足也不丢弃已获得的真实证据。

每次 finalize 开始及异常退出时重置成功标记，避免损坏的 manifest/case/notes/mapping/result JSON 留下上次成功。case 尚不可读时检查点 case_id=null，表示身份待恢复，不能作为正式结果；恢复有效输入后重新运行。工作目录中的笔记草稿不受重置影响。
