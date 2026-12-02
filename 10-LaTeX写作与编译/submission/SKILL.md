---
name: latex-evidence-build
description: Diagnose, repair and reproducibly compile LaTeX manuscripts while preserving scientific facts, source locations, editable files and build evidence. Use for existing TeX projects, template adaptation, equations, tables, citations and compiler errors.
---

# LaTeX 编译与可追溯修订

面向既有工程的编译诊断与修订。先读 `/input/case.json`、`/input/task.md`（若任务文件在别处按实际位置读取）、材料和 `environment/resources.yaml`。根据原始要求识别主文件、指定引擎、模板、受众、修改范围与 `output_contract`；不从目录名推断科研内容。无需自行调用模型 API，语义判断由当前 Harness Agent 完成。

脚本位置以本 SKILL.md 所在目录为准；平台通常安装为 `/skills/weekly-skill`。以下使用 `$SKILL` 表示该真实路径，不能假设是当前目录。Python 3.11+，仅标准库。源工程路径从实际材料确定，命令参数单独传递。

## 执行

1. 尽早建立 partial 产物（已存在的 output 不能覆盖）：
   `python "$SKILL/scripts/latex_workflow.py" init --case /input/case.json --task /input/task.md --project <工程目录> --main <相对主文件.tex> --output /app/output`
   原始资料只读；工作修改用 `/app/output/editable`，临时推理材料用 `/app/work`。脚本保留原 case/task 与合同、输入哈希和可编辑副本。需要从文字新建稿件时，在 `/app/work/project` 建立真实源码，保留逐条证据后作为工程初始化；不得填写材料没有的结果。
2. 读 [诊断与修订](references/repair.md)，运行 `check --output /app/output`。静态扫描只解析字面量，不展开宏；依据实际编译日志核对疑点。检查全部任务要求，建立要求→材料定位→输出位置映射。
3. 先构建基线：`build --output /app/output --backend latexmk --engine <pdflatex|xelatex|lualatex> --timeout 180`。指定模板/引擎优先于工具偏好。默认禁用项目 latexmkrc 和 shell escape；若工程依赖自定义规则，读规则后人工构造受控命令并记入证据，不假装默认构建等价。只有案例允许 XeTeX 衍生引擎时才显式 `--backend tectonic`；默认只使用本地缓存，允许下载时加 `--allow-network`。可用 `--bundle <本地bundle>` 固定依赖。
4. 修订逐条做。数字、公式、符号、单位、书目字段依据源材料；语法问题依据源码/真实编译日志。使用 `patch --output ... --spec /app/work/patch.json` 精确替换并保留前后文、证据。格式见 [接口](references/interface.md)。复杂手工修改也允许，但需在最终来源映射解释；`finalize` 会独立比较全部原始/最终文件，防止漏记手工变化。每批修订后重复 check/build，最多 3 个修复循环，或剩余 120 秒时停止扩展，保留 partial。
5. 阅读最后一轮完整日志及诊断，不止第一条错误。核对引用/编号收敛、图表裁切、模板必填项。构建脚本保存真实 PDF；有 `pdftoppm` 时渲染第一页，长稿件自行渲染并检查所有有改动页。PDF 存在与编译退出码为 0 不能证明事实/模板正确。
6. 将原始 `output_contract` 的所有字段按原有结构填入 `/app/work/result-fields.json`。参考 [接口](references/interface.md)，不得把脚本诊断结构替换为官方合同。来源精确到实际文件、页码/行号/表格单元格；未验证/材料冲突明确写明。先不带--review运行finalize以保存partial及 `/app/output/review-template.json`。实际查看全部相关PDF页面、核对源码、字段与来源后，保留模板binding建立 `/app/work/review.json` 的逐项真实审阅记录，然后运行 `finalize --output /app/output --fields /app/work/result-fields.json --review /app/work/review.json`。检查生成的 `result.json` 和 `audit.json`，原 case_id 必须一致。若合同无法自动解析，保留字段并由 Agent 人工逐项核对，状态仍如实记录。

审阅binding覆盖源码、原始输入副本、构建/PDF/预览、fields、changes及output/evidence。外部证据先保留到evidence后映射。任何变化均需重新审阅，不能只更新hash或自动批准模板；原始case/task变更须重新init。新构建和finalize在可能失败的工作前即保存partial，不能用旧成功兜底。patch保留未修改UTF-8字节、BOM及换行；拒绝Windows根/盘符相对路径、symlink和junction/reparse point。

## 完成条件与失败

最终交付包含可编辑源码、实际编译 PDF（成功时）、编译轮次/完整日志、来源与变更映射、输入和依赖哈希、真实软件版本、人工确认项。只有任务要求、科学含义、模板、版式和合同均审阅通过且构建通过、引用无未解决项，才可报告 complete。预览工具缺失需记录，另用平台提供的 render 工具检查，不能声称已经视觉验收。

缺材料记 `missing_material`，冲突/宏无法判断记 `needs_review`，编译器/宏包/字体失败保留原退出码与日志。脚本不自动安装全局软件、不自动更换字体/模板、不“修复”为删除公式/表格/引用。运行失败仍交付可编辑副本和 partial result。正式案例与增益由平台评价，本 skill 没有预制正式答案或虚构 benchmark。
