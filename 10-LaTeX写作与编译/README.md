# LaTeX 写作与编译：可追溯修订 Skill

交付重点是既有 LaTeX 工程的“诊断 → 有证据修复 → 编译 → 复核”。平台现有 Agent 负责语义和科学内容判断，Python 工具负责文件、精确修改、运行证据与结果校验。未搭建额外模型服务，也不需要 API key。

## 文件与提交边界

- `submission/`：Skill 包，包含 SKILL.md、标准库脚本与两份参考说明。将其内容放到平台要求的 `/app/submission/`，安装后按实际路径调用。
- `调研对比.md`：latexmk 与 Tectonic 的许可证、维护、社区原始反馈及适配决策。
- `examples/`：明确标识的本地合成示例，包含有意写错的 `\fracc`；不属于正式三个案例，不放进提交包。
- `tests/`：离线行为测试，覆盖失败闭合与合同保留。
- [验证说明](验证说明.md)：32 项自动化测试、真实编译复验结果和适用范围。
- 对应[玻尔 Playground「写作13｜LaTeX 写作与编译」](https://play.bohrium.com/#challenge/product-arena-07-865de7e4)。

## 安装与运行

需要 Python 3.11+。`pyproject.toml` 无第三方依赖，推荐 uv；无 uv 可把 `uv run --no-project python` 换为系统 `python`。命令在本项目目录执行，Windows 可加 `-X utf8`。

```powershell
$env:UV_CACHE_DIR = Join-Path (Get-Location) '.cache/uv'
uv run --no-project python -B -X utf8 -m unittest discover -s tests -v
uv run --no-project python -B -X utf8 submission/scripts/latex_workflow.py validate-package --path submission
```

编译依赖有两种选项。优先使用案例指定发行版下的 latexmk + pdfLaTeX/XeLaTeX/LuaLaTeX；latexmk 需要 Perl，biblatex 项目还需版本兼容的 Biber。Tectonic 是显式备选，只在案例允许时使用，不能替代强制指定的 pdfLaTeX/LuaLaTeX。PDF 预览使用可选的 Poppler `pdftoppm`。具体版本必须以运行日志为准；本机 Tectonic 为 0.17.0+20260731。

使用 MiKTeX 时，先确认 `latexmk -norc -v` 及所选引擎的 `--version` 均能运行。若仍报初始化或找不到脚本，检查文件数据库、实际 `latexmk.pl` 和 Perl。用 `--backend latexmk --engine pdflatex`（或 `xelatex`、`lualatex`）选择引擎。

## 完整示例

将输出目录改为尚不存在或为空的路径，以下初始工程故意不能成功编译。

```powershell
$env:TECTONIC_CACHE_DIR = Join-Path (Get-Location) '.cache/tectonic'
uv run --no-project python -B -X utf8 submission/scripts/latex_workflow.py init --case examples/case.json --task examples/task.md --project examples/project --main main.tex --output build/example-run
uv run --no-project python -B -X utf8 submission/scripts/latex_workflow.py build --output build/example-run --backend tectonic --allow-network --timeout 180
uv run --no-project python -B -X utf8 submission/scripts/latex_workflow.py patch --output build/example-run --spec examples/patch.json
uv run --no-project python -B -X utf8 submission/scripts/latex_workflow.py check --output build/example-run
uv run --no-project python -B -X utf8 submission/scripts/latex_workflow.py build --output build/example-run --backend tectonic --allow-network --timeout 180
uv run --no-project python -B -X utf8 submission/scripts/latex_workflow.py finalize --output build/example-run --fields examples/result-fields.json
```

最后一条没有传入实际审阅声明，所以应返回 **partial**；这验证构建成功不会冒充语义验收。实际查看 PDF/PNG、核对来源和任务后，保留该次finalize生成的review-template.json中的binding，按 `submission/references/interface.md` 创建自己的 review.json，再传 `--review <实际审阅文件>`。不要复制未经检查的 true。首次下载可能超过限时，已保存的日志和缓存可复用；后续去掉 `--allow-network` 验证仅使用缓存。若本机没有编译器，仍可运行 init/check/patch/finalize 并得到诚实 partial。

正式运行由 Skill 读取真实 `/input/case.json`、task.md 和材料，字段名未知时保留原 output_contract 并逐项填充，不要求把官方输入转换成本地示例结构。`--project`、`--main` 由 Agent 依据实际文件指定。先将修改记录和可编辑稿写出，再增量完善，遵守平台 900 秒/64 次模型请求上限。

## 产物与判断

`result.json` 保留原 case_id 和合同字段。`audit.json` 记录工具状态、原始合同、核对限制、人工确认项以及标为 `agent_attestation` 的审阅声明。每轮 `builds/attempt-NNN/` 保存完整 console.log、TeX 日志、中间文件、PDF、预览及构建元数据。源码位于 editable，原始副本位于 input/original，patch 记录在 changes.json，所有直接/手工修改也会进入 changes.diff 和 file-changes.json。

成功要求最新构建退出 0、真实新 PDF、最终日志引用已收敛、源码与构建快照相符、PDF/预览哈希一致、合同字段完成且审阅通过。缺材料、编译失败、未确认语义分别保留为限制，不能伪造成功。静态扫描只检查字面量；高级宏、复杂 JSON Schema、字体/模板合规仍需 Agent 结合实际环境审阅。

可复现记录包括软件版本、平台、命令、轮次、输入哈希、SOURCE_DATE_EPOCH、bundle 参数；latexmk 可从 .fls 记录实际依赖哈希，Tectonic 的 makefile 清单不包含全部 bundle 内容，不能把它当完整环境锁。跨 OS 字体度量和 PDF 时间戳也可能不同。本地同环境复跑不证明正式案例增益。

## 维护与范围

工具只在输出副本上修订，精确替换需要唯一匹配和真实引用片段。每次构建新建产物目录，绝不以旧 PDF 兜底；所有文件操作限定指定工程/输出，不运行项目 latexmkrc，不开启 shell escape。关闭 shell escape 不等于完整 TeX 沙箱，正式工程仍应在平台隔离环境执行。默认不下载 Tectonic 资源，显式允许后才下载。

扩展诊断模式时在 PATTERNS 添加已复现的报错并增加行为测试；调整合同支持时保留未知约束的显式限制。脚本没有自动给科研数据“纠错”的功能，语义修订由有材料上下文的 Agent 执行。submission 包以 CLI 调用开源实现，不内嵌其代码或二进制；本机下载的测试依赖保存在已忽略的 .cache 中。
