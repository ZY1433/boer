# Evidence Nanopub 1.1.0

把科研原文拆成带条件、否定和来源的原子断言，逐条核对引文位置，生成可复核 JSON 与离线 Nanopublication 四图 RDF。

Skill 入口：[submission/SKILL.md](submission/SKILL.md)。运行依赖为 Python 3.10+ 标准库；宿主 Agent 负责阅读、拆分与科学语义判断，脚本负责结构、原文定位、来源哈希、复核绑定和导出。

## 调用

安装 `submission/` 为宿主 Agent 的 Skill。先读实际 case、task 和论文材料，再按以下顺序执行：

1. `init`：保存本次任务的 partial 骨架，作废该目录内本工具的旧导出。
2. `index`：索引真实文本，保存原件与派生文本哈希。
3. Agent 编写候选 claims，保留条件、否定、引文和不支持候选。
4. `review-plan`：生成绑定当前任务、来源与候选的待复核表；Agent 阅读原文后填写六项证据检查和任务覆盖。
5. `build --review`：核验记录，导出本轮通过复核的断言。

复核规则见 [review.md](submission/references/review.md)，字段见 [schema.md](submission/references/schema.md)，可运行合成示例见 [example.md](submission/references/example.md)。没有有效复核的 accepted 会降为 uncertain；覆盖不足时保留 partial。不同任务使用不同输出目录，不并发写同一目录。

## 验证

在本目录执行：

```sh
uv sync --locked --group test
uv run --offline --group test python -B -X utf8 -m unittest discover -s tests -v
uv run --offline --group test python -B -X utf8 tests/audit_package.py
```

发布前 50 项回归测试、隔离运行、RDFLib 独立解析和 Skill 格式检查通过。开发依赖由 uv.lock 固定；这些库不进入 Skill 运行包。

修订版修复了失败重跑残留、合同值覆盖校验结果、诊断漏写、additionalProperties 漏验和来源版本标识问题。新增复核记录绑定输入快照；更改任务、材料、断言或引文后需重新复核。每次 RDF 导出是独立版本，URI 包含来源元数据/哈希和创建时间，不宣称是 trusty URI 或已经网络发布。

另用一篇真实论文的三个段落做了有限验收：5 条候选中，4 条有支持的报告性断言导出为16个非空 RDF 图；一条无证据的“搜索时间减少50%”保留为 unsupported。复跑方式：

```sh
curl -L https://www.ebi.ac.uk/europepmc/webservices/rest/PMC7959622/fullTextXML -o paper.xml
uv run --offline --group test python -B -X utf8 tests/run_real_paper_smoke.py --xml paper.xml --out local-real-paper
```

原文：Fabio Giachelle、Dennis Dosso、Gianmaria Silvello，2021，*Search, access, and explore life science nanopublications on the Web*，PeerJ Computer Science，[DOI 10.7717/peerj-cs.335](https://doi.org/10.7717/peerj-cs.335)，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。验证脚本重放 Agent 阅读后编写的注释，不是脚本自动抽取，也不是准确率、完整论文/OCR、基础 Agent 对照或正式比赛成绩。

## 方法与提交

实现前比较了 nanopub-py 和 Nanodash 的能力、许可证和社区讨论，见 [开源调研与决策.md](开源调研与决策.md)。没有复制其源代码或引入账户、密钥、签名与在线发布依赖。

对应玻尔赛题：[阅读14｜Nanopublication](https://play.bohrium.com/challenge/product-arena-09-0e8befd4)。正式提交仅包含 `submission/`；测试、原始论文和本地验证输出不属于参赛 Skill 包。[GITHUB_URL.txt](submission/GITHUB_URL.txt) 提供本题作品直达链接，供平台核验公开链接附加项，最终分数以评审为准。
