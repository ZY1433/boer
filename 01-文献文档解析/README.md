# 科研 PDF 解析 Skill

对应玻尔挑战赛「阅读01｜文献文档解析」。完整可运行的 Skill 位于 [submission](submission)，入口为 [SKILL.md](submission/SKILL.md)。

## 能力

- 提取原生文字、字符和词坐标，生成双栏与跨栏阅读顺序候选。
- 保留表格网格、图片位置、章节与公式候选，以及可回到原页的证据。
- 使用本地 Tesseract 识别扫描页与图文混排图片；重复图片复用识别结果，分别保留每次出现的坐标。
- 读取实际 case/task 文件，映射输出契约并保留缺失项、失败原因与审阅记录。

## 使用

需要 Python 3.11+。安装 [requirements.txt](submission/requirements.txt) 中的依赖。OCR 另外需要系统 Tesseract 及指定语言包；没有 OCR 环境时保留可用原生结果与明确缺口。

```bash
python -m pip install -r submission/requirements.txt
python -B submission/scripts/parse_pdf.py paper.pdf --output output --language eng
```

比赛案例入口：

```bash
python -B submission/scripts/run_case.py run --case /input/case.json --output /app/output --work /app/work
```

将整个 `submission` 目录作为 Skill 加载。具体字段、证据复核和最终结果生成步骤见 Skill 入口及其 references。

## 验证与边界

本地合成样例的 17 项测试通过，覆盖分栏、合并表格、真实 OCR、混排图片去重、CropBox 坐标、异常输入和输出契约。该结果不代表正式平台评测成绩或通用科研文献准确率。

复杂无边框/跨页表格、旋转文字、图像公式和多语言 OCR 仍需视觉复核。默认结果保留部分完成状态，由实际执行的 Agent 核对材料后填写最终字段。

本仓库公开部分不包含账户凭据、私有材料或开发会话日志。
