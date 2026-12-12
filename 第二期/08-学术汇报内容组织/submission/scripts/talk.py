"""Bind the selected argument, oral explanations and anticipated questions to verified sources."""
import math
import re

from comparisons import check_direction
from selection import select, words
from sources import check_claim, normalized


def timing(page, seconds, pace):
    """Estimate reading time of spoken text only; reported separately from planned time."""
    if not pace:
        return None
    text = page["spoken"]["text"] + " " + page["transition"]
    if re.search(r"[\u3400-\u9fff]", text):
        # A decimal in spoken Chinese is read digit by digit after the point.
        def spoken_number(m):
            digits, percent = m.groups()
            return ("百分之" if percent else "") + "数" * len(digits)
        text = re.sub(r"(?<![a-zA-Z0-9.])(\d+\.\d+|\d+(?=\s*%))(\s*%)?", spoken_number, text)
    chunks = re.findall(r"[\u3400-\u9fff]|[^\W_\u3400-\u9fff]+", text)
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
    if brief.get("buffer_seconds"):
        route["buffer_seconds"] = brief["buffer_seconds"]
    route["lang"] = brief.get("lang", "zh")
    if route["lang"] not in ("zh", "en"):
        raise ValueError("brief.lang for rehearsal and notes must be zh or en")
    if plan["case_id"] != route["case_id"]:
        raise ValueError("brief and page plan belong to different cases")
    selected = route["selected"]
    if [p["id"] for p in plan["slides"]] != [p["id"] for p in selected]:
        raise ValueError("slide IDs/order differ from the current selection; review the changed audience or budget")
    for card in [*selected, *route["omitted"]]:
        check_claim({**card, "text": card["claim"]}, entries)
        check_direction(card["claim"], card["refs"], entries)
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
        extra_refs = list(page["spoken"]["refs"])
        if "strength" in page:
            strength = page["strength"]
            if strength["kind"] not in {"reported", "computed", "interpretation", "unresolved"}:
                raise ValueError(f"{card['id']}: invalid strength kind")
            check_claim(strength, entries)
            if not set(strength["refs"]).intersection(card["refs"]):
                raise ValueError(f"{card['id']}: strength must cite the selected claim's evidence")
            if strength["kind"] == "computed" and not any(
                    entries[k].get("cells") for k in set(strength["refs"]).intersection(card["refs"])):
                raise ValueError(f"{card['id']}: computed strength needs a bound table comparison")
            extra_refs.extend(strength["refs"])
        for item in plan["qa"]:
            if item["page_id"] != card["id"]:
                continue
            question = words(item["question"], "question")
            if question in seen_questions:
                raise ValueError(f"repeated question: {question}")
            seen_questions.add(question)
            check_claim(item["answer"], entries)
            if item["status"] not in {"supported", "limited", "unknown"}:
                raise ValueError(f"{question}: unsupported answer status")
            boundary = item.get("missing", "")
            if item["status"] != "supported":
                words(boundary, "missing evidence or scope for " + question)
            if boundary:
                check_claim({"text": boundary, "refs": item["answer"]["refs"]}, entries)
            extra_refs.extend(item["answer"]["refs"])
        pages.append({**page, "seconds": card["seconds"], "transition": transition,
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


def evidence_usage(records, route, qa, entries):
    """Only bindings of actual visible objects qualify as projected evidence."""
    index = {k: {"slides": [], "spoken": [], "questions": [], "answers": [], "omitted": []} for k in entries}
    for page in records:
        for ref in page["visible_evidence"]:
            index[ref]["slides"].append(page["slide"])
        for ref in dict.fromkeys(page["spoken"]["refs"]):
            index[ref]["spoken"].append(page["slide"])
        for ref in dict.fromkeys(page.get("strength", {}).get("refs", [])):
            index[ref].setdefault("strength", []).append(page["slide"])
    for i, item in enumerate(qa, 1):
        index[item["about"]]["questions"].append(i)
        for ref in dict.fromkeys(item["answer"]["refs"]):
            index[ref]["answers"].append(i)
    for card in route["omitted"]:
        for ref in card["refs"]:
            index[ref]["omitted"].append(card["id"])
    return index


def location(key, entries):
    source = entries[key]
    at = str(source["at"])
    if "through" in source:
        at += "–" + str(source["through"])
    if source.get("part") == "notes":
        at += " · notes"
    if "shape_id" in source:
        at += f" · shape {source['shape_id']}"
    return f"{key} — {source['source']} · {source['unit']} {at} · {source['label']}"


def navigation(usage, en):
    if usage["slides"]:
        numbers = ", ".join(map(str, usage["slides"]))
        return f"Slide {numbers}" if en else f"幻灯片第 {numbers} 页"
    if usage["spoken"]:
        numbers = ", ".join(map(str, usage["spoken"]))
        return f"Spoken only on slide {numbers}" if en else f"仅在第 {numbers} 页口播"
    if usage.get("strength"):
        numbers = ", ".join(map(str, usage["strength"]))
        return f"See notes on slide {numbers}" if en else f"见第 {numbers} 页备注"
    return "Q&A only" if en else "仅备答"


def tradeoff(change, en):
    if change["feasible"]:
        removed, added = (", ".join(change[k]) for k in ("replaces", "adds"))
        seconds, loss = change["minimum_seconds"], change["weight_loss"]
        return (f"Replace {removed} with {added}. Minimum {seconds} s, preference loss {loss}." if en else
                f"换出 {removed}，换入 {added}。主讲至少需 {seconds} 秒，偏好权重减少 {loss}。")
    if change["reason"] == "time":
        seconds = change["short_by_seconds"]
        return f"Needs at least {seconds} more seconds." if en else f"主讲至少还需 {seconds} 秒。"
    return ("Conflicts with slide count, required stages or evidence." if en else
            "与固定页数、必选阶段或必讲证据冲突。")


def rehearsal(route, pages, records, qa, entries, index):
    """Compose the speaker's script and native notes from the same checked page map."""
    en = route["lang"] == "en"
    speak, total, reserve = (route[k] for k in ("speaking_seconds", "duration_seconds", "reserve_seconds"))
    lines = ["# " + route["goal"], "", route["audience"], "",
             f"Talk {speak} s, total {total} s, reserved {reserve} s." if en else
             f"主讲 {speak} 秒，总时段 {total} 秒，预留 {reserve} 秒。"]
    labels = {"supported": "有依据", "limited": "有条件支持", "unknown": "目前无法判断"}
    if all(page["timing"] for page in pages):
        total_estimate = sum(page["timing"]["estimated_seconds"] for page in pages)
        spare = sum(max(0, p["seconds"] - p["timing"]["estimated_seconds"]) for p in pages)
        over = sum(p["timing"]["over_by_seconds"] for p in pages)
        route["time_check"] = {"estimated_seconds": total_estimate, "spare_seconds": spare,
                               "over_by_seconds": over, "net_seconds_left": speak - total_estimate}
        lines.extend(["", f"Estimate with pauses {total_estimate} s. Spare across slides {spare} s, overruns {over} s."
                      if en else f"含停顿估时 {total_estimate} 秒。各页合计富余 {spare} 秒，合计超时 {over} 秒。"])
    clock = 0
    for card, page, record in zip(route["selected"], pages, records, strict=True):
        end = clock + card["seconds"]
        notes = [page["spoken"]["text"], page["transition"]]
        lines.extend(["", f"## {card['page']}. {page['title']['text']}", "",
                      f"{clock // 60}:{clock % 60:02d}–{end // 60}:{end % 60:02d} · {card['stage']}",
                      "", card["why"], "", notes[0], "", notes[1]])
        if route.get("buffer_seconds"):
            left = card["seconds"] - page["timing"]["estimated_seconds"]
            if left < route["buffer_seconds"]:
                raise ValueError(f"{card['id']}: speech now consumes the buffer, reselect or shorten the explanation")
            pause = page.get("pause_seconds", 0)
            cue = (f"Pause {pause} s. Estimated margin {left} s before {end//60}:{end%60:02d}." if en else
                   f"停顿 {pause} 秒，预计余 {left} 秒。最迟在 {end//60}:{end%60:02d} 讲完本页。")
            notes.extend(["", cue])
            lines.extend(["", cue])
        for ref, number in card["prerequisite_pages"].items():
            pointer = f"Builds on slide {number} · {ref}" if en else f"前提见幻灯片第 {number} 页 · {ref}"
            lines.extend(["", pointer])
            notes.extend(["", pointer])
        if "strength" in page:
            strength = page["strength"]
            names = {"reported": "原文报告", "computed": "原表计算", "interpretation": "基于证据的解释",
                     "unresolved": "尚无定论"}
            label = strength["kind"] if en else names[strength["kind"]]
            caution = f"[{label}] {strength['text']} ({', '.join(strength['refs'])})"
            notes.extend(["", caution])
            lines.extend(["", caution])
        if page["timing"]:
            result = page["timing"]
            estimate, budget, over = result["estimated_seconds"], card["seconds"], result["over_by_seconds"]
            lines.extend(["", f"Estimated {estimate} s, planned {budget} s." if en else
                          f"按设定语速估算 {estimate} 秒，本页预算 {budget} 秒。"])
            if over:
                lines.append(f"Cut about {over} s during rehearsal." if en else f"试讲时重点复核本页，当前估计需压缩 {over} 秒。")
        clock = end
        for i, item in enumerate(qa, 1):
            if item["page_id"] != card["id"]:
                continue
            status = item["status"] if en else labels[item["status"]]
            heading = f"Q{i} · {item['question']} [{status}]"
            answer = [item["answer"]["text"]]
            if item.get("missing"):
                answer.append(item["missing"])
            notes.extend(["", heading, *answer])
            lines.extend(["", "### " + heading, "", *answer, ""])
            for ref in dict.fromkeys(item["answer"]["refs"]):
                target = navigation(index[ref], en)
                notes.append(f"{ref} → {target}")
                entry = entries[ref]
                lines.append(f"- {target} · {location(ref, entries)}")
                if entry.get("quote"):
                    lines.append("  > " + " ".join(entry["quote"].split()))
                elif entry.get("visual_observation"):
                    lines.append(("  Visual reading · " if en else "  人工目读 · ") + entry["visual_observation"])
                elif entry.get("cells"):
                    lines.append("  " + " / ".join(f"{c['row']} × {c['column']} = {c['raw']}" for c in entry["cells"]))
        notes.extend(["", *(location(ref, entries) for ref in record["evidence"])])
        record["notes"] = "\n".join(notes)
    if route["omitted"]:
        lines.extend(["", "## Alternatives" if en else "## 未入选的候选页"])
        for card in route["omitted"]:
            lines.extend(["", f"### {card['id']} · {card['claim']}", "", card["why"], "",
                          tradeoff(card["alternative"], en)])
    return "\n".join(lines) + "\n"
