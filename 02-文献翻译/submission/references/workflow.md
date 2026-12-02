# 翻译与复核操作

## 来源账本与版面

`state.json` 是原文快照，包含原文件 SHA-256、原始段落、来源位置、段落 hash 和抽取问题。TXT/Markdown 的 `line_start` / `line_end` 是文件行定位；`text_page` 仅是 form-feed 页，不能当论文印刷页码。PDF 页码从 1 开始，是文件页面序号；bbox 使用左上角原点的 PDF points。

pdfplumber 回退按带 bbox 的物理行建账本，不能假定其为语义段落。翻译前根据原页把属于同段的行整理为 verified-source.json，保留每行原位置或多个 bbox；不要把双栏同行错误并入一段。Poppler 块也必须核对阅读顺序。

至少浏览所有任务范围内原页，核对块顺序与内容覆盖。不要默认正文栏、图注、表格的提取顺序即阅读顺序。不要无证据删除页眉或参考文献：任务明确排除时，在 scope 和 changes 记载排除范围。任务只要求区间时，可先生成仅含区间的 JSON 段落并保持 original_file、page、bbox / original_lines，保留转写依据。

遇到双栏错序、跨页断词、图片公式或 OCR 错误，创建工作目录下 `verified-source.json`：

```json
{"segments":[{"source":"经原图核对的原文，不是翻译", "location":{"original_file":"paper.pdf","page":2,"bbox":[20,30,300,80]}, "transcription_origin":{"method":"visual/OCR+visual","evidence":"page-002.png","changes":"恢复断行；保留原词拼写"}}]}
```

以新工作目录 prepare 该文件（显式 `--material`）。同时保留原 PDF 的 hash/路径于转写说明或原 case 的 materials；把转写 provenance 写入 review 的 changes。不要把图上无法辨认的字符写成确定文字；保留 `[原文无法辨认：页码/区域]`，并置 uncertainty。需要跨页上下文时，两段各保留 id；结合前后文分别翻译，不吞掉重复出现但确实存在的原段。若真正合并段落，在 verified JSON 里保存多个原始 locations 与合并原因。

## 术语规则

先读标题、摘要、方法定义与图注，建立领域词表；原文定义和用户指定词表优先于通用译名。每条应记录 source、target、note、provenance，候选译法未确定不能锁成唯一事实。词形变化显式列出 aliases 对应的独立条目；脚本不自动词形还原。大小写敏感缩略词设 `case_sensitive: true`。长词组优先；例如锁定 `attention mechanism` 不等于将普通 `attention` 全部译为机制名称。

脚本匹配英文边界，不让 `etal` 误命中 `metal`；词间空白可跨行，断词连字符不会猜测修复。公式、引用和链接先保护，再锁定最长完整术语，最后保护其余数字与单位；这样 `Type 2 diabetes` 不会因数字 `2` 被先占位而漏锁。已确认词条可将阿拉伯数字译成中文数字，数字核验以词条回填后的基准为准，因此必须先核对词表中的数字含义，不能用错误词表掩盖错误。相同 source（忽略大小写和空白）指向冲突 target 会报错。术语表有同形多义时，用更具体短语；仍无法区分的项移出机械锁定表，逐段记录选择依据。保护标记回填实现术语落地，而非仅向模型提出建议。

## 每段语义复核

翻译后逐句回看原文，不只看中文是否自然。对每类核验填 verified 或 uncertain；它是执行 Agent 的实际判断，不是脚本算出的语义分数。

| review 字段 | 应检查什么 |
|---|---|
| negation | not、no、neither、fail to、without 等否定范围，否定是否针对发现、显著性或可推广性 |
| conditions | only if、unless、within、approximately、at least、may 等适用条件与强度 |
| causality | association 不擅改为 causation；让步、转折、比较方向与原文一致 |
| referents | this/these/it 指向哪个方法、变量、结果或人群；依据前后段，不能自动归到最近名词 |
| numbers_units | 数字、负号、误差、比例、指数、温度、区间和单位；数值位置正确，不只是集合相同 |
| formula_citations | 公式符号、编号、图表标记、引用组，作者年份与上下标人工核对 |
| coverage | 每句、标题、表头、图注、注释均在范围内；未增加原文不存在的解释 |

`basis` 记录关键句或短语与译法理由，如“not significantly higher 译为未显著高于，不能缩成没有效果”；多句段落附 `sentence_alignment` 数组，逐项写 `source_quote` 和 `target_quote`。每项两侧均须非空，按连续原文顺序覆盖全文；仅归一化连续空白，不删除词间边界，`now here` 不能伪装成 `nowhere`。按每个原句给出一对一或一对多译句，不用整段一条对照掩盖句间错位。不要单纯复制清单名称当作依据。

脚本在每条有效句对内比较数字、常见单位、公式与引用集合，检测它们被搬到其他句对的情况，同时允许同一句的合理语序调整。一个句对内部的关系改变、合并多句后交换指代等情况仍需语义复核，不能把集合相同当成关系正确。中文目标的纯英文长句会产生 `target_language_suspect`，保留译文并标 `needs_review`；短标题、混合语言、专名及其他语种没有通用自动识别保证。

公式可原样保留，不把字母变量翻译成中文。无法判别的指代、残缺句子、术语歧义在 uncertainty 记录位置、候选解释和还需什么证据。每次修正写 changes，组装器另记译文 before/after。

## 失败接管

扫描无文字层、材料缺失和解析器异常各有独立 issue code。缺文字不等于科学结论未报告；“文中未报告”必须以实际阅读范围为依据。保留所有未译条目与原因，不用空数组伪装完整。

原文或词表变化产生新 fingerprint。组装时重建完整 packet 并核对账本内容、顺序、上下文及词表，不接受删段、重排或修改回填映射。重复/未知 id、旧 fingerprint、损坏或残留标记不能忽略；修复对应批次并重新组装。契约字段未映射可输出 null 和失败报告，但不能标记 success。对于复杂 JSON Schema（$ref、oneOf 等），使用平台完整验证器，并将实际命令和结果记入 changes；本脚本会报告未覆盖关键字，不谎称通过。
