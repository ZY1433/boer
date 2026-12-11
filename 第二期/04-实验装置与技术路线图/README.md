# 实验装置与技术路线图 · 郑大第二期第 4 题

参赛包在 [submission](submission/SKILL.md)。执行 Agent 读原材料并判断设备、连接与步骤。脚本把规格变成可编辑 SVG、真实 PDF 和 PNG，核对表格、箭头及导出尺寸。已有 SVG 可以按对象 ID 修改，记录旧值、新值与原件哈希。[同题作品比较与评分策略](同题比较与评分策略.md)

![合成水过滤回路，F1、F2 进料，R1 回流，F3 收集](水过滤回路示例.png)

## 本地复跑

在本目录使用以下命令，demo-output 需为空目录。依赖写在 pyproject.toml。Harbor 只需 submission 内的文件，安装和现场调用见 [接口说明](submission/references/interface.md)。

```sh
uv run python -B submission/scripts/run.py submission/examples/case.json submission/examples/loop.json submission/examples demo-output --dpi 300
uv run python -B -m unittest discover -s tests -v
```

## 同图对照

将正常图及三份各改一处的副本，交给 Xiasts v8 的静态 SVG 检查函数和本实现的 verify_topology。后者同时读取原始连接表与绘图规格。对照针对两个检查器的职责，双方完整 Agent 均未参加这组实验。[Xiasts 固定版本](https://github.com/Xiasts/zzu-p2-04-experimental-workflow-v8-skill/blob/906e2f798dee162bc06016513877b0ff3421a051/scripts/fig_eye.py)

| 合成输入 | Xiasts 静态几何检查 | 本实现 |
| --- | --- | --- |
| 正常图 | 通过 | 通过 |
| 只把 F1 箭头掉头 | 无报警 | 报 F1 箭头尖端偏离目标接口 |
| 只删除 R1 回流连线 | 无报警 | 报成品连接集合与规格有差异 |
| 引用未定义的 SVG 标记 | 报悬空引用 | 报未解析引用 |

可下载上述固定版本的 fig_eye.py 到本地，使用下面的命令重做对照。第三方代码仅用于开发对照，参赛包运行独立。

```sh
uv run python -B tests/compare_checks.py demo-output/figure.svg /path/to/fig_eye.py
```

## 验证记录

- 水过滤教学例实际导出 180 mm 宽 PDF 和 2126 × 1449 像素、300 dpi 的 RGB PNG。PDF 的 Helvetica 与 Helvetica-Bold 均已嵌入。确认了 4 个部件、4 条连线、回流方向、不同线型及图例。包外的预览来自本次导出。
- 独立试用从英文方法段绘制校准技术路线。捕获参考图像后，平场校正与曝光日志提取并行；两者都有输出才发布记录。试用暴露长标签需要手工拆行，修复后重新运行，原长句自动换行，导出 2126 × 1074 像素、300 dpi PNG，4 条依赖连线与 PDF 文本均通过布局检查。
- 8 项自动测试通过，涉及源表反接与漏行、工况数值和单位、顺序环与合法回流、设备重叠、中英文换行、局部编辑与原件保留、结果契约及包限制。Skill frontmatter 通过 quick_validate。
- 本地能验证输入表和成品几何。仅凭方法段或论文图注判读方向、判定分支条件，以及异构原图的编辑质量，仍取决于执行 Agent 对材料的理解。官方增益与排名须由平台固定案例决定。
- 本地提交包内预填了本题的 GitHub 目录。2026-12-11 匿名访问时返回 HTTP 404，本次验证没有取得公开链接加分。
