# 字段字典 1.1

schema.json 是 claims 输入的 JSON Schema，脚本实现 type/required/properties/items/enum/minLength/minItems/minimum/maximum/additionalProperties 子集，包括 additionalProperties 的布尔与 schema 对象形式。复杂正式合同另需环境已有验证器或 Agent 记录限制，不能称为完整 JSON Schema 验证。

## manifest.json

对象 sources 数组，每项 id（唯一）、path（真实 UTF-8 文本，相对 manifest 所在目录）、origin_file（可选原 PDF/HTML，缺省同 path）、title/authors/year/version/identifiers/metadata_missing/extraction。未知元数据为 null/[]/{} 并逐项说明未报告；extraction 记录实际工具、页映射、OCR 校对。脚本不下载网络 URL。

index 增加 origin_sha256、text_sha256、绝对文件路径和 units。unit 包含 id=p1.para1、page、paragraph、text、char_start、char_end。页按换页符、段按空行从1起，CRLF 变 LF，其余不改。offset 为 Python Unicode 字符下标，半开区间，不是 UTF-8 字节。文本/HTML 源页不冒称原论文印刷页。

## claims.json

顶层 case_id（原值、原类型不变）、assertions、uncertainty（字符串数组）、change_records（字符串数组）。详见 schema.json：

| 字段 | 含义 |
|---|---|
| id/text | 唯一 ID，完整可独立判断的陈述 |
| subject/object | 原文实体/测量结果，不猜 ontology IRI |
| relation/relation_label | 受控类型及原文关系说明；other 时写清 |
| polarity/modality | positive/negative；observed/reported/suggested/hypothesis |
| qualifiers | population/condition/comparator/time/dose/unit/estimate/CI/p_value/n 等实际限定 |
| evidence | source_id、unit_id、quote、role=supports/context/contradicts、locator 对象（可含 section/figure/table/printed_page/bbox） |
| evidence.char_start/char_end | 可选，unit 内 Unicode 半开偏移；quote 多次出现时必填 |
| status | accepted/uncertain/unsupported/contradicted |
| confidence | level=high/medium/low，basis=实际依据，不伪造概率 |
| review | atomic、scope_preserved 布尔；entailment=supported/indirect/unsupported/conflict；rationale |
| uncertainty | 本条限制字符串数组 |

校验后 evidence 新增 resolved_locator（page/paragraph/unit 内及全文 offset），原 locator 不丢失。全部 source metadata 保存在 nanopublications.json。

## 平台合同

支持 `["answer",...]`、`{"answer":"说明",...}`、JSON Schema 对象 `properties/required`，以及 `{"fields":[{"name":"answer"},...]}`、`{"required_fields":[...]}`。声明字段全部保留，嵌套 schema 属性补齐。值来自 contract-values.json，描述不能作为答案。未填未知字段 null 并报 CONTRACT_UNFILLED，状态 partial。原文另存 contract.snapshot.json。

case_id/status/assertions/main_result/sources/uncertainty/change_records 可自动填入；其他字段必须按其含义提供。case_id、assertions、sources、change_records 以及 main_result 中的标准 assertions/sources 由已校验记录生成，values 不能覆盖；自定义 main_result 其他字段保持可填写。values.uncertainty 只追加限制，最终合同诊断一并写入。Schema 禁止附加字段时仅保留声明字段和 Harbor 必需 case_id，诊断状态在 validation.json；你负责将限制和状态映射到合同位置。自定义 status 对象/枚举保留，四种内置字符串状态按机械结果更新。高级关键字 oneOf/$ref/pattern 等触发未完全验证警告，不暗示通过。

## review.json

参见 [复核与覆盖协议](review.md)。review-plan 生成输入绑定、各候选指纹与未完成的六项检查；Agent 逐项填写。build 显式接收 --review 和实际 --task。没有有效复核的 accepted 会降为 uncertain；覆盖未完成时整体 partial。脚本不自动证明科学意义或自行理解任务数量。

## RDF

UTF-8 N-Quads，每条 accepted 一个 URI 和四个非空图。head 用标准 np:Nanopublication/hasAssertion/hasProvenance/hasPublicationInfo；provenance 用 prov:wasDerivedFrom 连接来源，保存 metadata、哈希、quote 和定位；pubinfo 写软件版本与实际时间，不造许可/作者身份/签名。

assertion 图的 `urn:evidence-nanopub:vocab:` 词表表示 Claim、subject、relation、object、polarity、modality、qualifiersJSON、text；含义是来源中被报告的带限定命题，不是无条件 subject→object 事实。它是本地词表，不是领域通用本体。URI 绑定来源元数据/哈希、创建时间及版本；每次导出产生独立版本，输入 assertion.id 可保持不变。它不是 RDF 规范化或 trusty URI 实现。标准 np 命名空间为 http://www.nanopub.org/nschema#。可用 RDFLib Dataset.parse(format="nquads") 独立验收，RDFLib 仅是开发依赖。
