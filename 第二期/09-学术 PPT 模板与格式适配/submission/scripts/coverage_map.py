"""Account for source objects and speaker notes even when pages are split or reordered."""
from pptx import Presentation

from native import shape_at
from sources import digest


def account_for_start(plan, base):
    spec = plan.get("starting_deck")
    if not spec:
        return None, []
    path = base / spec["path"]
    if digest(path) != spec["sha256"]:
        raise ValueError("starting deck hash differs")
    start = Presentation(path)
    required = {(p, s.shape_id) for p, slide in enumerate(start.slides, 1) for s in slide.shapes
                if not (s.is_placeholder and s.has_text_frame and not s.text.strip())}
    addressed, log = set(), []
    notes_accounted = set()
    for i, page in enumerate(plan["slides"], 1):
        notes_accounted.update(page.get("keep_notes_from", []))
        for obj in [page["title"], *page["blocks"]]:
            if "origin" not in obj:
                continue
            key = tuple(obj["origin"])
            source = shape_at(start, key)
            if obj.get("kind") != "native" and not obj.get("change_reason", "").strip():
                raise ValueError(f"record how the starting object {key} was rewritten")
            addressed.add(key)
            log.append({"original": key, "name": source.name, "page": i,
                        "action": obj.get("change_reason", "transferred editable object")})
    for omit in plan.get("omitted", []):
        key = tuple(omit["origin"])
        shape_at(start, key)
        if key in addressed or not omit["reason"].strip():
            raise ValueError(f"ambiguous or unexplained omission: {key}")
        addressed.add(key)
        log.append({"original": key, "omitted": omit["reason"]})
    if required - addressed:
        raise ValueError(f"unaccounted starting objects: {sorted(required-addressed)}")
    for p, slide in enumerate(start.slides, 1):
        if p in notes_accounted or not slide.has_notes_slide:
            continue
        frame = slide.notes_slide.notes_text_frame
        if frame is None or not frame.text.strip():
            continue
        reason = plan.get("replaced_notes", {}).get(str(p), "").strip()
        if not reason:
            raise ValueError(f"retain or explain replacement of original notes on page {p}")
        log.append({"original_notes": p, "replacement_reason": reason})
    return start, log
