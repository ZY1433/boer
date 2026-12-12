"""Create a case-bound working plan. Leave scientific decisions blank for the reader."""
import argparse
import re
import sys
from pathlib import Path

from sources import digest, index, read, write
from reading import guide


PROMPTS = {
    "question": "What decision or question matters to this audience?",
    "method": "Which design, baseline and conditions make the comparison meaningful?",
    "result": "Which exhibit supports the claim? Read axes, units and uncertainty aloud.",
    "scope": "What can the audience conclude and what remains unresolved?",
    "summary": "State the question, finding, support and its boundary together.",
}
LANDMARK = re.compile(
    r"^\s*(?:(?:\d+(?:\.\d+)*|[IVX]+)\.?\s*)?(?:(?:abstract|introduction|methods?|results?|experiments?|"
    r"discussion|conclusions?|limitations?|appendix)(?=\s*(?:$|[:：.]|and\s))|fig(?:ure)?\.?\s*\d|table\s+\d|"
    r"摘要|引言|方法|结果|讨论|结论|局限|附录|[图表]\s*\d)", re.I)


def limits(case):
    constraints = case.get("constraints", {})
    fields = {**case, **(constraints if isinstance(constraints, dict) else {})}
    seconds = fields.get("duration_seconds")
    if seconds is None and isinstance(fields.get("duration_minutes"), (float, int)):
        seconds = fields["duration_minutes"] * 60
    return {"slide_count": fields.get("slide_count"), "duration_seconds": seconds,
            "audience": fields.get("audience"), "max_slides": fields.get("max_slides")}


def verify_case(plan, base):
    path = base/plan["case"]["path"]
    case = read(path)
    if case["case_id"] != plan["case_id"] or digest(path) != plan["case"]["sha256"]:
        raise ValueError("case_id or case file changed; review original constraints")
    fixed = limits(case)
    for key in ("audience", "slide_count", "duration_seconds"):
        if fixed[key] is not None and plan[key] != fixed[key]:
            raise ValueError(f"{key} differs from the case: {fixed[key]!r}")
    if fixed["max_slides"] is not None and plan["slide_count"] > fixed["max_slides"]:
        raise ValueError("slide_count exceeds max_slides")


def roles(count):
    if count == 1:
        return ["summary"]
    if count == 2:
        return ["question", "summary"]
    if count == 3:
        return ["question", "result", "scope"]
    return ["question", "method"] + ["result"]*(count-3) + ["scope"]


def split_time(sequence, seconds):
    weights = [{"method": 3, "result": 4}.get(role, 2) for role in sequence]
    # Allocate at least one second per slide; use cumulative rounding to conserve the total.
    scale = (seconds-len(weights)) / sum(weights)
    marks = [round(i+sum(weights[:i])*scale) for i in range(len(weights)+1)]
    return [end-start for start, end in zip(marks, marks[1:])]


def choices(layout):
    slots = layout["slots"]
    title = next((p["idx"] for p in slots if p["type"] in {"TITLE", "CENTER_TITLE"}), None)
    content = [p for p in slots if p["type"] in {"OBJECT", "BODY", "SUBTITLE"}]
    content.sort(key=lambda p: (p["type"] == "SUBTITLE", p["idx"]))
    return title, content


def choose_layout(template, role, binding):
    def rank(layout):
        title, content = choices(layout)
        paired = role in {"method", "result"}
        return (title is None, not content, abs(len(content)-(2 if paired else 1)),
                any(p["type"] == "SUBTITLE" for p in content))
    layouts = template["layouts"]
    if binding is not None:
        return next(it for it in layouts if [it["master"], it["layout"]] == binding)
    return min(layouts, key=rank)


def prepare(case_path, paths, template_path, out, *, slides=None, seconds=None, audience=None, fill=False):
    if out.exists() and any(out.iterdir()):
        raise ValueError("prepare needs an empty working folder, keep the current plan")
    case = read(case_path)
    fixed = limits(case)
    template = index(template_path)
    if "layouts" not in template:
        raise ValueError("supply the real PPTX/POTX template or PPTX starting deck")
    starter = template["existing_slides"]
    count = slides if slides is not None else fixed["slide_count"]
    if count is None and fill:
        count = len(starter)
    seconds = seconds if seconds is not None else fixed["duration_seconds"]
    audience = audience if audience is not None else fixed["audience"]
    if not isinstance(count, int) or count <= 0 or not isinstance(audience, str) or not audience.strip():
        raise ValueError("read task.md and supply --slides and --audience")
    if not isinstance(seconds, (float, int)) or seconds < count or not float(seconds).is_integer():
        raise ValueError("supply --seconds as a positive whole number covering all slides")
    if fill and len(starter) != count:
        raise ValueError("fill needs one planned slide for each existing slide")
    def identity(item):
        return {key: item[key] for key in ("path", "sha256")}
    plan = {"case_id": case["case_id"], "case": {"path": str(case_path.resolve()), "sha256": digest(case_path)},
            "template": identity(template), "mode": "fill" if fill else "generate",
            "audience": audience, "slide_count": count, "duration_seconds": int(seconds),
            "sources": {}, "evidence": {}, "slides": [], "changes": [], "uncertainty": []}
    verify_case(plan, out)
    brief = {"case_id": case["case_id"], "output_contract": case["output_contract"],
             "landmarks": {}, "pages": [], "needs_attention": []}
    materials, readings = {}, {}
    for i, path in enumerate(paths, 1):
        sid = f"s{i}"
        item = index(path)
        if "units" not in item:
            raise ValueError(f"{path}: supply readable scientific sources separately from the template")
        materials[sid] = item
        plan["sources"][sid] = identity(item)
        landmarks = []
        for at, text in enumerate(item["units"], 1):
            if not text.strip() and item["unit"] == "PDF page":
                brief["needs_attention"].append(f"{sid} page {at}: inspect page image, no text layer")
            for line in text.splitlines():
                if LANDMARK.search(line):
                    landmarks.append({"at": at, "line": line.strip()[:160]})
        brief["landmarks"][sid] = landmarks
        if item["unit"] == "PDF page":
            readings[sid] = guide(path, sid)
            brief["landmarks"][sid] = [
                {"at": item["at"], "line": item["quote"]} for item in readings[sid]["exhibits"]
            ] + [hit for hit in landmarks if not re.match(r"(?i)^(?:fig|table|图|表)", hit["line"])]
            brief["reading"] = "reading.json"
    sequence = roles(count)
    for i, (role, budget) in enumerate(zip(sequence, split_time(sequence, int(seconds)))):
        layout = choose_layout(template, role, starter[i]["binding"] if fill else None)
        title, content = choices(layout)
        brief["pages"].append({"slide": i+1, "role": role, "prompt": PROMPTS[role],
                               "layout": layout["name"], "content_slots": content})
        if title is None or not content:
            brief["needs_attention"].append(f"slide {i+1}: choose existing shape_name or justified box for missing slots")
        # No plausible placeholder claim, number, source quote or completion status.
        plan["slides"].append({"role": role, "seconds": budget, "layout": [layout["master"], layout["layout"]],
            "title": {"slot": title, "text": "", "refs": []},
            "blocks": [{"slot": content[0]["idx"] if content else None, "kind": "text",
                        "lines": [{"text": "", "refs": []}]}],
            "notes": {"emphasis": "", "backup": "", "transition": ""}})
    write(out/"inventory.json", {"template": template, "sources": materials})
    if readings:
        write(out/"reading.json", readings)
    write(out/"brief.json", brief)
    write(out/"plan.json", plan)
    return plan


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    parser.add_argument("--case", dest="case_path", type=Path, default=Path("/input/case.json"))
    parser.add_argument("--template", dest="template_path", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--fill", action="store_true")
    parser.add_argument("--slides", type=int)
    parser.add_argument("--seconds", type=int)
    parser.add_argument("--audience")
    try:
        plan = prepare(**vars(parser.parse_args()))
        print(f"{plan['case_id']}: {plan['slide_count']} slides. Read brief.json and inventory.json, complete plan.json.")
    except (KeyError, ValueError, OSError, TypeError) as exc:
        sys.exit(f"prepare: {exc}")
