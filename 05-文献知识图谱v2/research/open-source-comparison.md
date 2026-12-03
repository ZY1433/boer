# 公开方案调研与独立取舍

检索日期：2026-12-03。只查官方仓库、发布页及在原仓库发生的社区反馈；未读取其他参赛实现。以下是针对本题的工程判断，不是性能测试或社区共识。未安装或运行这两个方案，不声称实测优于它们。

| 项目 | 能力及许可证 | 维护证据 | 用户实际反馈 | 对本题的取舍 |
| --- | --- | --- | --- | --- |
| [Google LangExtract](https://github.com/google/langextract) | LLM 结构化抽取、原文字符定位、可视化；Apache-2.0。README 说明不是官方支持的 Google 产品。 | [发布页](https://github.com/google/langextract/releases)读取时最新 v1.7.2（11 月 7 日）；v1.7.0 专门改进重复提及的对齐，v1.7.2 有依赖与输出安全修复，存在持续维护。 | [Issue #178](https://github.com/google/langextract/issues/178)：用户处理 20–30 页 PDF，反馈文本冗余、耗时和部分分析问题。这是单一使用者报告，不说明所有长文均失败。[v1.7.0](https://github.com/google/langextract/releases/tag/v1.7.0)说明重复出现的片段定位可能因算法变更而改变。 | 最接近“抽取后回原文”的需求。借鉴可回查定位，选用严格连续短引匹配；重复引文须显式 offset。它不独立解决本题的跨篇实例隔离和条件化关系，直接接入还会重复调度模型，所以不作为运行依赖。 |
| [Microsoft GraphRAG](https://github.com/microsoft/graphrag) | 图索引、实体关系、文本单元、社区报告及查询；MIT。 | README 明确“largely in maintenance mode”，不接受新功能/PR，以缺陷和依赖维护为主。[发布页](https://github.com/microsoft/graphrag/releases)读取时最新 v3.3.0（10 月 8 日），修复 SQLite 性能。 | [Issue #2540](https://github.com/microsoft/graphrag/issues/2540)：用户提供增量合并后社区引用悬空 ID 的复现与分析，读取时 Open；本项目未复现，因此作为设计风险线索。[Discussion #1369](https://github.com/microsoft/graphrag/discussions/1369)：用户希望保留已验证结论和变化历史，不直接覆盖旧结论。 | [官方方法说明](https://github.com/microsoft/graphrag/blob/main/docs/index/methods.md)区分标准抽取和更便宜但噪声更高的共现图。科研关系不能把共现作实证。借鉴来源与记录分离，拒绝完整索引链、向量库和模型服务依赖；本题小材料更适合显式关系与增量日志。 |

## 实现前决策

1. 选定问题：从不同论文中构建**有逐条证据的、可查可更新的条件化实体关系图**，不做通用文献检索系统。正式输入未知，由宿主读实际文件并形成规范中间记录；不猜领域、实体词表或正式答案。
2. 语义抽取和判断交给平台宿主 Agent。Python 3.10+ 标准库进行字面证据校验、保守合并、引用完整性检查、查询及 JSON/CSV 导出；不用任何模型 SDK、服务、API key、嵌入或网络。开发优先 uv，平台可直接 python3 调用。
3. 段落规范化必须指向实际原文文件的 JSON Pointer、XML ID 或文本偏移；保存文件 SHA-256。JATS ID 不伪装为 PDF 页码。正文带公式的线性化内容只作为文本证据，必要时宿主回查 XML。
4. 每个节点保留原始提及，每条边独立记录 attribution、polarity、conditions 和 evidence。原文匹配只能证明字面存在，不能证明方向、因果、条件或实体同一性；宿主复核仍不可省。
5. 合并只能依显式记录。跨篇只合并同类通用概念；物理样品、模型实例和实验结果默认局限单一 source。保留旧 ID 的重定向和合并理由；不把相似数值或同名条件混成跨篇结论。
6. 仅用明确标记的合成材料测试异常、同名冲突、方向和条件、来源变化、增量编号及无结果查询。没有正式案例，不能报告平台得分或相对增益。

没有复制上游源码，因此没有引入上游软件依赖。LightRAG 未使用。后续若大规模检索成为目标，再单独比较存储和索引；本次不预先增加这些组件。
