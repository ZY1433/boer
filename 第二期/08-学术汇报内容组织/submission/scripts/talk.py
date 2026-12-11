"""Bind the selected argument, oral explanations and anticipated questions to verified sources."""
import math
import re

from selection import select, words
from sources import check_claim, normalized


def timing(page, seconds, pace):
    """Estimate reading time of spoken text only; reported separately from planned time."""
    if not pace:
        return None
    chunks = re.findall(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+", page["spoken"]["text"] + " " + page["transition"])
    han = sum(len(chunk) == 1 and "\u3400" <= chunk <= "\u9fff" for chunk in chunks)
    words_per_min, chars_per_min = pace["words_per_min"], pace["han_chars_per_min"]
    pause = page.get("pause_seconds", 0)
    if not all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in (words_per_min, chars_per_min)):
        raise ValueError("rehearsal pace must use positive finite rates")
    if type(pause) not in (float, int) or not math.isfinite(pause) or pause < 0:
        raise ValueError("pause_seconds must be finite and nonnegative")
    estimate = math.ceil(60 * ((len(chunks) - han) / words_per_min + han / chars_per_min) + pause)
    return {"estimated_seconds": estimate, "allocated_seconds": seconds, "over_by_seconds": max(0, estimate - seconds)}


def balance_rehearsal(route, pages):
    """Move only unused seconds; retain the chosen order, page floors and Q&A reserve."""
    cards = route["selected"]
    scheduled = [c["seconds"] for c in cards]
    estimates = [p["timing"]["estimated_seconds"] for p in pages]
    spare = [max(0, t - max(c["min_seconds"], e)) for t, c, e in zip(scheduled, cards, estimates)]
    donors = [i for i in sorted(range(len(cards)), key=lambda i: spare[i]) if spare[i]]
    for i, estimate in enumerate(estimates):
        while scheduled[i] < estimate and donors:
            j = donors[-1]
            transfer = min(spare[j], estimate - scheduled[i])
            scheduled[j] -= transfer
            scheduled[i] += transfer
            spare[j] -= transfer
            if not spare[j]:
                donors.pop()
    before = sum(p["timing"]["over_by_seconds"] for p in pages)
    for page, card, seconds in zip(pages, cards, scheduled):
        card["initial_seconds"] = card["seconds"]
        card["seconds"] = page["seconds"] = seconds
        report = page["timing"]
        report.update(allocated_seconds=seconds, over_by_seconds=max(0, report["estimated_seconds"] - seconds))
    route["rehearsal"] = {"initial_overrun_seconds": before,
                          "remaining_overrun_seconds": sum(p["timing"]["over_by_seconds"] for p in pages)}


def prepare(brief, plan, entries):
    route = select(brief)
    if plan["case_id"] != route["case_id"]:
        raise ValueError("brief and page plan belong to different cases")
    selected = route["selected"]
    if [p["id"] for p in plan["slides"]] != [p["id"] for p in selected]:
        raise ValueError("slide IDs/order differ from the current selection; review the changed audience or budget")
    for card in [*selected, *route["omitted"]]:
        check_claim({**card, "text": card["claim"]}, entries)
    if not isinstance(plan["qa"], list) or not plan["qa"]:
        raise ValueError("supply audience questions grounded in this case")
    pages = []
    seen_questions = set()
    for card, page in zip(selected, plan["slides"], strict=True):
        spoken = check_claim(page["spoken"], entries)
        transition = words(page["transition"], card["id"] + ".transition")
        visible = [page["title"]["text"]]
        for block in page["blocks"]:
            visible.extend(line["text"] for line in block.get("lines", []))
        if normalized(spoken) in {normalized(text) for text in visible + [" ".join(visible)]}:
            raise ValueError(f"{card['id']}: notes repeat the visible slide")
        # Any numeric assertion in the bridge also needs source support.
        check_claim({"text": transition, "refs": page["spoken"]["refs"] + card["refs"]}, entries)
        section = [spoken, transition]
        extra_refs = list(page["spoken"]["refs"])
        for item in plan["qa"]:
            if item["page_id"] != card["id"]:
                continue
            question = words(item["question"], "question")
            if question in seen_questions:
                raise ValueError(f"repeated question: {question}")
            seen_questions.add(question)
            answer = check_claim(item["answer"], entries)
            if item["status"] not in {"supported", "limited", "unknown"}:
                raise ValueError(f"{question}: unsupported answer status")
            boundary = item.get("missing", "")
            if item["status"] != "supported":
                words(boundary, "missing evidence or scope for " + question)
            if boundary:
                check_claim({"text": boundary, "refs": item["answer"]["refs"]}, entries)
            section.extend(["", question, answer])
            if boundary:
                section.append(boundary)
            extra_refs.extend(item["answer"]["refs"])
        pages.append({**page, "seconds": card["seconds"], "notes": "\n".join(section),
                      "timing": timing(page, card["seconds"], brief.get("pace")),
                      "speaking_refs": list(dict.fromkeys(extra_refs))})
    if len(seen_questions) != len(plan["qa"]):
        raise ValueError("Q&A refers to a card outside the selected talk")
    policy = brief.get("timing_policy", "fixed")
    if policy not in {"fixed", "rebalance"}:
        raise ValueError("timing_policy must be fixed or rebalance")
    if policy == "rebalance":
        if not brief.get("pace"):
            raise ValueError("rebalance requires a speaking pace")
        balance_rehearsal(route, pages)
    return route, pages


def rehearsal(route, pages, qa, entries):
    lines = ["# " + route["goal"], "", route["audience"], "",
             f"主讲 {route['speaking_seconds']} 秒，总时段 {route['duration_seconds']} 秒，"
             f"预留 {route['reserve_seconds']} 秒。"]
    clock = 0
    for card, page in zip(route["selected"], pages, strict=True):
        end = clock + card["seconds"]
        lines.extend(["", f"## {card['page']}. {page['title']['text']}", "",
                      f"{clock // 60}:{clock % 60:02d}–{end // 60}:{end % 60:02d} · {card['stage']}",
                      "", page["spoken"]["text"], "", page["transition"]])
        if page["timing"]:
            result = page["timing"]
            lines.append(f"\n按设定语速估算 {result['estimated_seconds']} 秒，本页预算 {card['seconds']} 秒。")
            if result["over_by_seconds"]:
                lines.append(f"试讲时重点复核本页，当前估计需压缩 {result['over_by_seconds']} 秒。")
        clock = end
        for item in qa:
            if item["page_id"] == card["id"]:
                lines.extend(["", "### " + item["question"], "", item["answer"]["text"]])
                if item.get("missing"):
                    lines.extend(["", item["missing"]])
                lines.append("")
                for ref in item["answer"]["refs"]:
                    source = entries[ref]
                    at = str(source["at"])
                    if "through" in source:
                        at += "–" + str(source["through"])
                    lines.append(f"- {ref} · {source['source']}, {source['unit']} {at}, {source['label']}")
    return "\n".join(lines) + "\n"
