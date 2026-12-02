"""Synthetic interface demonstration only; not an official answer."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("guard", ROOT / "submission/scripts/polish_guard.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def main():
    work = ROOT / ".test-output/example/work"
    output = ROOT / ".test-output/example/output"
    code = g.main(["prepare", "--case", str(ROOT / "examples/case.json"), "--source", str(ROOT / "examples/manuscript.md"), "--glossary", str(ROOT / "examples/glossary.json"), "--work", str(work)])
    if code:
        return code
    data = g.read_json(work / "bundle.json")
    reviews = []
    for unit in data["units"]:
        if not unit["requires_review"]:
            continue
        old = unit["text"]
        new = old.replace("results suggests", "results suggest").replace("machine learning model", "machine-learning model").replace("表明了", "表明")
        category = "grammar" if "suggests" in old else "terminology" if "machine learning" in old else "clarity" if "表明了" in old else "unchanged"
        reasons = {"grammar": "复数主语 results 搭配 suggest。", "terminology": "按示例作者词表统一模型名称。", "clarity": "删去无必要的了，保持原有可能性。", "unchanged": "上下文核对后无需改动。"}
        reviews.append({"id": unit["id"], "original": old, "replacement": new, "category": category,
                        "reason": reasons[category], "reviewed": True, "meaning_preserved": True,
                        "meaning_note": "手工编写的示例审校说明：保留 may/可能、5 mg、[1]及20 samples；不增加实验或因果主张。"})
    g.write_json(work / "proposal.json", {"source_sha256": data["source_sha256"], "reviews": reviews, "uncertainty": []})
    return g.main(["finalize", "--bundle", str(work / "bundle.json"), "--proposal", str(work / "proposal.json"), "--output", str(output)])


if __name__ == "__main__":
    raise SystemExit(main())
