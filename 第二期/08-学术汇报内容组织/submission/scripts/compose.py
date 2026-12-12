"""Compile a source-backed pool of alternatives without hand-numbering slides."""
import argparse
from copy import deepcopy
from pathlib import Path
import tempfile

from comparisons import comparison, condition_rows
from deck import build
from draft import draft, file_ref
from selection import integer
from sources import checked_evidence, read, resolve_excerpts, write
from talk import timing


def claim(value, refs, entries):
    if isinstance(value, str):
        return {"text": value, "refs": refs}
    if "extract" in value:
        ref = value["extract"]
        text = entries[ref].get("quote")
        if not text:
            raise ValueError(f"{ref}: extract requires a verified text excerpt")
        return {"text": text, "refs": [ref]}
    return value


def citation_block(position, refs, entries):
    """Credit only the claim on the projected page, never the speaker's private Q&A."""
    parts = {}
    for key in refs:
        item = entries[key]
        label = entries[item["metric_ref"]]["label"] if item.get("metric_ref") else item["label"]
        where = f"{item['source']} · {item['unit']} {item['at']}"
        if "through" in item:
            where += f"–{item['through']}"
        if item.get("part") == "notes":
            where += " · notes"
        parts.setdefault(where, {})[label] = None
    text = "    |    ".join(f"{where} · {', '.join(labels)}" for where, labels in parts.items())
    return {**position, "kind": "template_text", "text": text}


def prepare_pool(case, outline, base):
    pool = deepcopy(outline)
    brief = pool["brief"]
    margin = integer(brief.get("buffer_seconds", 0), "buffer_seconds")
    if margin and not brief.get("pace"):
        raise ValueError("buffer_seconds needs a planned speaking pace")
    brief.setdefault("case_id", case["case_id"])
    for k in ("slide_count", "duration_seconds", "reserve_seconds", "audience"):
        if k in case and k not in brief:
            brief[k] = case[k]
        if k in case and isinstance(case[k], (int, str)) and brief[k] != case[k]:
            raise ValueError(f"brief differs from case.{k}")
    if brief["case_id"] != case["case_id"]:
        raise ValueError("case_id differs from the brief")
    paths = {k: base/path for k, path in pool["sources"].items()}
    evidence = pool["evidence"]
    resolve_excerpts(evidence, paths)
    inputs = {"sources": {k: file_ref(p) for k, p in paths.items()}, "evidence": evidence}
    sources, entries = checked_evidence(inputs, base)
    for k, spec in pool.get("comparisons", {}).items():
        if k in entries:
            raise ValueError(f"duplicate evidence ID {k}")
        entries[k] = comparison(spec, sources, entries)
    pages = {}
    for stage in brief["stages"]:
        for card in stage["options"]:
            key = card["id"]
            comparison_id = card.pop("comparison", None)
            if comparison_id:
                entry = entries[comparison_id]
                card.setdefault("refs", [comparison_id])
                if comparison_id not in card["refs"]:
                    raise ValueError(f"{key}: include {comparison_id} in refs")
                if "claim" in card:
                    raise ValueError(f"{key}: omit claim when the table supplies the conclusion")
                card["claim"] = entry["forms"]["headline"]
                card.setdefault("spoken", {"comparison": comparison_id, "form": "reading"})
                if "blocks" not in card and "conditions" not in entry:
                    card.setdefault("lines", [{"comparison": comparison_id}])
            refs = card["refs"]
            page = {"spoken": claim(card.pop("spoken"), refs, entries),
                    "transition": card.pop("transition"), "pause_seconds": card.pop("pause_seconds", 0)}
            if comparison_id:
                page["heading"] = {"comparison": comparison_id, "form": "headline"}
                if "conditions" in entry and not any(k in card for k in ("lines", "blocks")):
                    page["condition_table"] = condition_rows(comparison_id, entry)
            for field in ("strength", "originals", "blocks", "title_pt", "body_pt"):
                if field in card:
                    page[field] = card.pop(field)
            if "blocks" in page and "lines" in card:
                raise ValueError(f"{key}: use either native blocks or lines")
            if "blocks" not in page and "condition_table" not in page:
                page["lines"] = [claim(v, refs, entries) for v in card.pop("lines")]
            speech = page["spoken"]
            if "comparison" in speech:
                speech = {"text": entries[speech["comparison"]]["forms"][speech.get("form", "detail")]}
            if brief.get("pace"):
                estimate = timing({**page, "spoken": speech}, 0, brief["pace"])["estimated_seconds"]
                card["min_seconds"] = max(1, card.get("min_seconds", 0), estimate + margin)
            pages[key] = page
    return brief, pages, inputs, paths, entries


def compose(case, outline, base):
    if "study" in outline:
        from study import make_study
        if any(k in outline for k in ("brief","comparisons","qa","evidence")):
            raise ValueError("use either study or a hand-edited outline")
        outline = make_study(case, outline, base)
    brief, pages, inputs, paths, entries = prepare_pool(case, outline, base)
    if outline.get("mode", "generate") not in ("generate", "fill"):
        raise ValueError("use generate or fill")
    plan = draft(case, brief, base/outline["template"], paths, fill=outline.get("mode") == "fill",
                 layout=outline.get("layout"))
    if plan["sources"] != inputs["sources"]:
        raise ValueError("source changed during selection")
    plan["evidence"] = inputs["evidence"]
    for field in ("comparisons", "uncertainty", "changes", "qa"):
        if field in outline:
            plan[field] = deepcopy(outline[field])
    for page in plan["slides"]:
        selected = pages[page["id"]]
        if "heading" in selected:
            page["title"].pop("text")
            page["title"].update(selected.pop("heading"))
        if "title_pt" in selected:
            page["title"]["pt"] = selected.pop("title_pt")
        if "condition_table" in selected:
            if not page["blocks"]:
                raise ValueError(f"{page['id']}: table needs a body slot or explicit blocks")
            page["blocks"][0] = {"kind": "table", "slot": page["blocks"][0]["slot"],
                                 "rows": selected.pop("condition_table"), "pt": selected.pop("body_pt", 18),
                                 "vertical": "middle",
                                 "row_pt": outline.get("table_row_pt", 52)}
        if "lines" in selected:
            if not page["blocks"]:
                raise ValueError(f"{page['id']}: no body slot; use blocks with actual object positions")
            page["blocks"][0]["lines"] = selected.pop("lines")
            if "body_pt" in selected:
                page["blocks"][0]["pt"] = selected.pop("body_pt")
        page.update(selected)
        for block in page["blocks"]:
            if block["kind"] == "text":
                for k in ("vertical", "gap_pt"):
                    if k in outline.get("body_style", {}):
                        block.setdefault(k, outline["body_style"][k])
        if "citation" in outline:
            page["blocks"].append(citation_block(outline["citation"], page["title"]["refs"], entries))
    for question in plan["qa"]:
        ref = question["about"]
        if "page_id" not in question:
            owners = [p["id"] for p in plan["slides"] if ref in p["title"]["refs"]]
            if len(owners) != 1:
                raise ValueError(f"qa.about {ref} has {len(owners)} selected owners; review the question and page_id")
            question["page_id"] = owners[0]
        question["answer"] = claim(question["answer"], [ref], entries)
    return brief, plan


def run(case_path, outline_path, out):
    brief, plan = compose(read(case_path), read(outline_path), outline_path.resolve().parent)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        work = Path(folder)
        write(work/"brief.json", brief)
        write(work/"plan.json", plan)
        build(work/"plan.json", work/"brief.json", out)
    print("Built", out/"presentation.pptx")
    for page in read(out/"evidence.json")["pages"]:
        print(page["slide"], page["id"], page["seconds"], "s")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("outline", type=Path)
    cli.add_argument("--case", required=True, type=Path)
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args()
    try:
        run(args.case, args.outline, args.out)
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        cli.exit(1, f"compose: {exc}\n")
