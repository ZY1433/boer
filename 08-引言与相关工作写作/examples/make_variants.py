"""Regenerate explicitly synthetic interface variants; does not generate model answers."""
import copy
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
base = json.loads((HERE / "ledger.json").read_text(encoding="utf-8-sig"))


def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


derived = copy.deepcopy(base)
derived["presentation"] = {"include_title": False, "headings": False, "bibliography": "sidecar",
    "paragraphs": [["C1", "C2"], ["C3", "C4"]], "citation_labels": {"A": "[@L1]", "B": "[@L2]", "OWN": "[@Study]"}}
derived["claims"][-1]["text"] += " 由报告值计算，误报率绝对下降为4个百分点。"
derived["derivations"] = [{"id": "D1", "claim_id": "C4", "operation": "subtract", "operands": [
    {"evidence_id": "E6", "text": "12%", "unit": "percent", "context_quote": "固定阈值误报率为12%"},
    {"evidence_id": "E6", "text": "8%", "unit": "percent", "context_quote": "校准方法为8%"}],
    "result": {"text": "4个百分点", "unit": "percentage_points"},
    "interpretation": "合成资料的报告值绝对差，不是额外实验。"}]
derived["limitations"] = [{"claim_id": "C4", "evidence_ids": ["E7"],
    "disclosed_text": "跨传感器迁移效果尚未评估", "reason": "任务仅要求如实撰稿，未要求新做迁移实验。"}]
save("two-paragraph-ledger.json", derived)
(HERE / "input/task-two-paragraphs.md").write_text("合成接口示例，不是真实科研任务。\n完成研究背景、相关工作、空白与贡献，但正文恰好两段，无标题；参考表另存。使用[@L1]、[@L2]、[@Study]引用标记，允许从报告值计算绝对百分点差，保留研究边界。\n", encoding="utf-8")

scoped = copy.deepcopy(base)
scoped["task_scope"] = {"required_sections": ["related_work"], "instruction_quote": "只改写相关工作。"}
scoped["sections"] = [s for s in scoped["sections"] if s["key"] == "related_work"]
scoped["claims"] = [c for c in scoped["claims"] if c["id"] == "C2"]
scoped["gaps"], scoped["contributions"] = [], []
scoped["presentation"] = {"include_title": False, "headings": False, "bibliography": "sidecar", "citation_labels": {"A": "[@L1]", "B": "[@L2]"}}
prefix = "# 合成原稿\r\n\r\n原背景段；必须逐字保留。\r\n\r\n## 相关工作\r\n".encode("utf-8")
old = "旧段落：逐篇列举，尚未比较。\r\n".encode("utf-8")
suffix = "\r\n## 方法\r\n原方法和符号 α；必须逐字保留。\r\n".encode("utf-8")
data = prefix + old + suffix
(HERE / "input/draft-to-edit.md").write_bytes(data)
scoped["edit"] = {"source_path": "draft-to-edit.md", "original_sha256": hashlib.sha256(data).hexdigest(),
                  "start_byte": len(prefix), "end_byte": len(prefix) + len(old)}
scoped["changes"] = [{"location": "相关工作原段落", "reason": "合成接口示例：只替换指定段，范围外原字节保留。"}]
save("scoped-edit-ledger.json", scoped)
(HERE / "input/task-related-only.md").write_text("合成接口示例，不是真实科研任务。\n只改写相关工作。替换draft-to-edit.md中“旧段落：逐篇列举，尚未比较。”所在段落；其余字节完全保留。以方法路线比较资料A/B，使用[@L1]和[@L2]标记，参考表另存。\n", encoding="utf-8")
print("Wrote two synthetic variant ledgers, tasks and protected edit draft.")
