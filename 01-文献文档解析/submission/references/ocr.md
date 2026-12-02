# 图片 OCR 字段与复核

`ocr_regions.py` 从用户授权的既有作业评分工作台 `backend/local_ocr.py` 适配了预处理、重复图片复用、处理预算和覆盖记录。已去除评分逻辑、Windows 隔离实现及外部模型服务依赖。本 Skill 运行不需要原项目或其配置。

## 两类输入

- 无原生词且含栅格图片的页面：识别整页，图片 ID 全部记录在 `source_image_ids`；成功后 `words/blocks` 为 OCR 通道，原生词仍在 `native_words`。
- 图文混排页：按每个图片位置裁剪实际渲染画面。原生 `words/blocks/body_order` 不改写；识别词在 `ocr_regions[].words`，识别块在 `ocr_blocks`，Markdown 有独立 Image OCR 小节。小图片不凭大小直接丢弃。

强制 `--ocr always` 选择整页路径，不同时重复识别该页各图片。只需局部核对时优先检查自动路径的图片区域。没有栅格图片的纯矢量图不在自动图片计划中，应由 Agent 对照页图核验。

## 位置与原始数据

每个区域保留 `id/page/source_image_ids/source_bbox`、实际裁剪后的 `bbox`、整页光栅的 `raster_crop_bbox` 和原生文字重叠的 `native_word_ids`。页面 `preview_bbox` 记录实际渲染范围，映射包括 PDF CropBox 的原点偏移；不能直接把裁剪后的像素宽度当整页宽度。来源 bbox 来自 PDF 图片对象；实际 crop 按整像素取边界，所以可能相差不到一个渲染像素。区域超出预览时显式标记裁剪或无法处理，不声称识别了不可见部分。

预处理采用透明背景白底合成、灰度、限尺寸缩放和对比度增强；长边不超过 2400 像素，放大不超过 3 倍，原始像素上限 4000 万。页面渲染已应用 PDF 中图片方向，不能再次按嵌入图片 EXIF 旋转。预处理图与原始 TSV 均保留。

`transform` 定义从预处理 OCR 像素到页面左上角 PDF 点的映射：

```text
page_x = offset_points[0] + pixel_x * scale_to_points[0]
page_y = offset_points[1] + pixel_y * scale_to_points[1]
```

每个词同时保存 `pixel_bbox` 和页面 `bbox`。相同预处理像素、语言和 PSM 的结果可复用；`reused_from` 指向首次识别单元，原始 TSV 可共用，词 ID 和位置仍按当前区域重新生成。缓存只在本次单文件进程内存在。

## 覆盖与质量

`ocr_coverage` 记录全部候选位置、实际识别调用数、复用位置数、各状态计数及每处原因。`readable` 仅代表返回了词，`unreadable` 代表没有识别词；`omitted` 包括主动关闭、调用上限或时间预算；`unavailable` 包括缺程序/语言包；`failed` 包括渲染、超时、损坏 TSV 等。不能把这些状态换算为准确率。

低于 65 的置信值只设置词的 `uncertain`，不删除词，也不删除孤立数字、希腊字母或运算符。65 来自旧系统的提示口径，不是经过本题校准的质量阈值。原生字与图中文字可能重叠，合并阅读稿时由 Agent 对照来源去重并记录修改，不将图中转录冒充原生文字。

复核顺序：页面 PNG → 区域预处理 PNG → 原始 TSV → 带坐标的 words/ocr_blocks。仍无法辨认的内容写入不确定项，最终保持部分完成，不填造符号。
