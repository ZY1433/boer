# 依赖及来源

Python 3.10+；PDF 提取/渲染使用 pdfplumber 0.11.9（MIT，https://github.com/jsvine/pdfplumber），JSON Schema 验证使用 jsonschema 4.25.1（MIT，https://github.com/python-jsonschema/jsonschema）。仅调用公开 API；没有复制第三方实现，没有打包二进制、模型、虚拟环境或论文全文。使用各发行包时其自身许可证随包保留。

环境缺包时，例如：

```bash
uv venv /app/work/.venv
uv pip install --python /app/work/.venv/bin/python -r /skills/weekly-skill/requirements.txt
/app/work/.venv/bin/python /skills/weekly-skill/scripts/notes.py prepare
```

uv 不存在时可使用平台现有 Python；不要声称已经安装不存在的依赖。本包本身不进行安装或联网。图像 OCR、复杂表格/公式与非支持格式转换需要平台另行提供的实际工具；应记录工具版本和输入输出来源。GROBID 与 Docling 仅用于设计调研，不是运行依赖。
