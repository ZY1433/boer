"""Suggest source locations for existing slide objects, preserving an explicit review list."""
import re
import unicodedata

from sources import endpoint, measurements, normalized, quantity_tokens, supported_quantity
from story import HEADING, candidates, paper_roles, passage_units, references, role_key, speaking_times, terms


def phrases(text):
    # Preserve word order for short questions and compound concepts such as "on device".
    words = re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC",text).casefold())
    return {(a,b) for a,b in zip(words,words[1:]) if len(a)+len(b) >= 7 and terms(a+" "+b)}


def pool(materials):
    """Use small excerpts, keeping the physical page and block or document record intact."""
    rows = []
    for sid, item in materials:
        bibliography = False
        for at, unit, locator in passage_units(item):
            text = " ".join(unit.split())
            heading = HEADING.fullmatch(text)
            if heading:
                bibliography = heading.lastgroup == "references"
            if not text or item["unit"] == "slide" or bibliography:
                continue
            parts = [text] if len(text) <= 420 else re.split(r"(?<=[。！？])|(?<=[.!?])\s+(?=[A-Z])", text)
            for part in parts:
                quote = part.strip()[:420].strip()
                if len(quote) < 4:
                    continue
                entry = {"source":sid, "at":at, "label":f"{item['unit']} {at}", "quote":quote, **locator}
                rows.append((entry, terms(quote), normalized(quote).casefold(), phrases(quote)))
    return rows


def text_for_shape(shape):
    pieces = [shape["text"] or "", *shape["group_text"], *(shape["chart_labels"] or [])]
    pieces.extend(v for row in (shape["cells"] or []) for v in row)
    return " ".join(pieces).strip()


def best_match(text, rows, focus_pages):
    words = terms(text)
    pairs = phrases(text)
    whole = normalized(text).casefold()
    best, top = [], 0
    for entry, keys, quote, order in rows:
        overlap = words & keys
        sequence = pairs & order
        exact = len(whole) >= 6 and whole in quote
        if not exact and len(overlap) < 2 and not (sequence and overlap):
            continue
        numeric = sum(w[0].isdigit() and len(w)>1 for w in overlap)
        score = 100*exact + len(overlap) + 3*numeric + .4*min(2,len(sequence))
        score += 3*((entry["source"], entry["at"]) in focus_pages)
        if score > top:
            top, best = score, [entry]
        elif score == top and best[0]["quote"] != entry["quote"]:
            best.append(entry)
    return best


def seed_transfer(plan, original, materials, explicit_roles, query):
    review, evidence = plan["draft_review"], plan["evidence"]
    options = candidates(plan, materials, query)
    captions = options.get("visual", [])
    by_name = {}
    for key in captions:
        for name in references(evidence[key]["label"]):
            by_name.setdefault(name, []).append(key)
    def unambiguous(names):
        return [by_name[n][0] for n in dict.fromkeys(names) if len(by_name.get(n, [])) == 1]
    page_captions = [unambiguous(name for shape in src["shapes"] for name in references(text_for_shape(shape)))
                     for src in original]
    primary = unambiguous(review["requested_visuals"]) or list(dict.fromkeys(k for group in page_captions for k in group))
    # Distinct charts in a talk do not identify one relevant page for unrelated slides.
    if len(primary) > 1:
        primary = []
    focus_pages = {(evidence[k]["source"], evidence[k]["at"]) for k in primary}
    rows = pool(materials)
    roles = paper_roles(len(plan["slides"]), explicit_roles)
    matches = review["object_matches"] = []
    own = next((sid for sid,item in materials if item["sha256"] == plan["starting_deck"]["sha256"]), None)
    known = {(e["source"],e["at"],e.get("pdf_block"),e["quote"]): k for k,e in evidence.items()}

    def remember(entry):
        key = (entry["source"],entry["at"],entry.get("pdf_block"),entry["quote"])
        if key not in known:
            known[key] = f"match_{len(known)+1}"
            evidence[known[key]] = entry
        return known[key]

    def resolve(text, number, origin, native=None, paragraph=None, preceding=(), related=()):
        ids = []
        for name in references(text) if not (own and len(materials) == 1) else ():
            offers = by_name.get(name, [])
            if len(offers) != 1:
                review["unresolved"].append({"slide":number,"origin":origin,"requested":name,
                                             "candidates":offers,"action":"confirm source for slide reference"})
                return []
            ids.extend(offers)
        values = quantity_tokens(measurements(text))
        def lacks_support():
            excerpts = [evidence[k]["quote"] for k in ids]
            if native == "chart":
                # The chart cache stores magnitudes without the axis unit. Check units after reopening.
                nums = {v[0] for t in excerpts for q in quantity_tokens(measurements(t)) if (v := endpoint(q))}
                return any(not endpoint(q) or endpoint(q)[0] not in nums for q in values)
            return any(not supported_quantity(q, excerpts, bool(native)) for q in values)
        mode = "explicit label"
        context = page_captions[number-1] or (primary if len(primary)==1 else [])
        if not ids and (native or not paragraph or paragraph == 1 and re.match(r"compare\b|对照|比较",text,re.I)):
            for key in context:
                shared = terms(text) & terms(evidence[key]["quote"])
                if len(shared) >= 3:
                    ids.append(key)
                    mode = "linked caption"
        if not ids and preceding and not values and re.search(
                r"^(?:read\b|hold\b|compare\b|(?:shorter|longer|higher|lower) (?:bars|lines|columns)\b|读图|横轴|纵轴)",
                text.strip(), re.I):
            ids = list(preceding)
            mode = "reading cue, confirm against preceding claim"
        if not ids or lacks_support():
            pages = {(evidence[k]["source"],evidence[k]["at"]) for k in page_captions[number-1]}
            ranked = best_match(text, rows, pages or focus_pages)
            if len(ranked) > 1 and related:
                # Use body text only to break a tie between otherwise matching title sources.
                nearby = {(evidence[k]["source"],evidence[k]["at"]) for k in related}
                ranked = [e for e in ranked if (e["source"],e["at"]) in nearby] or ranked
            alternatives = [remember(entry) for entry in ranked[:3]]
            if len(alternatives) == 1:
                ids.extend(alternatives)
                mode = "text overlap"
            elif alternatives:
                review["unresolved"].append({"slide":number, "origin":origin, "candidates":alternatives,
                                             "action":"choose between equally ranked excerpts"})
                return []
        if not ids and own and len(materials) == 1:
            ids = [remember({"source":own, "at":number, "label":f"Original slide {number}",
                             "quote":text})]
            mode = "original slide only"
        ids = list(dict.fromkeys(ids))
        if not ids or (lacks_support() and mode != "original slide only"):
            review["unresolved"].append({"slide":number, "origin":origin, "candidates":ids,
                                         "action":"locate support for this object and its units"})
            return []
        matches.append({"slide":number, "origin":origin, "refs":ids, "basis":mode, "paragraph":paragraph})
        return ids

    for i,(page, role) in enumerate(zip(plan["slides"], roles, strict=True),1):
        page["role"] = role
        if i > len(original):
            review["unresolved"].append({"slide":i,"action":"author the additional slide from source evidence"})
            continue
        shapes = {s["id"]: s for s in original[i-1]["shapes"]}
        navigation = role_key(page["title"]["text"]) in {"question","method","result","limitation","conclusion"}
        for obj in [*page["blocks"], page["title"]]:
            if "origin" not in obj:
                continue
            origin = obj["origin"]
            text = text_for_shape(shapes[origin[1]])
            if obj.get("kind") != "native":
                obj["change_reason"] = "Reflow original text in the target template."
            if obj is page["title"] and navigation:
                continue
            if not text:
                review["unresolved"].append({"slide":i,"origin":origin,"action":"inspect the visual and link its source"})
                continue
            if obj.get("kind") == "text":
                obj["lines"] = []
                previous = []
                for n, line in enumerate(text.split("\n"), 1):
                    if line.strip():
                        previous = resolve(line, i, origin, paragraph=n, preceding=previous)
                        obj["lines"].append({"text":line, "refs":previous})
            else:
                related = [k for b in page["blocks"] for line in b.get("lines",[]) for k in line["refs"]]
                obj["refs"] = resolve(text, i, origin, shapes[origin[1]]["native_kind"], related=related)
        visual_refs = [k for b in page["blocks"] if b["kind"]=="native" for k in b["refs"]]
        for block in page["blocks"]:
            if block["kind"] == "text" and "origin" not in block:
                if len(visual_refs) == 1 and len(evidence[visual_refs[0]]["quote"]) <= 160:
                    block["lines"] = [{"text":evidence[visual_refs[0]]["quote"], "refs":visual_refs}]
                    block["pt"] = max(18, plan.get("min_font_pt",0))
                else:
                    review["unresolved"].append({"slide":i,"action":"author an interpretation for the visual"})
        if navigation:
            body_refs = [k for b in page["blocks"] for line in b.get("lines",[]) for k in line["refs"]]
            page["title"]["refs"] = list(dict.fromkeys(visual_refs + body_refs))
            if not page["title"]["refs"]:
                review["unresolved"].append({"slide":i, "action":"link the section title to page evidence"})
        if visual_refs and not explicit_roles:
            page["role"] = role_key(page["title"]["text"]) if navigation else "result"
        if not page.get("keep_notes_from"):
            review["unresolved"].append({"slide":i,"action":"add speaker notes on the claim, evidence and scope"})
        if not page["title"]["text"]:
            review["unresolved"].append({"slide":i,"action":"write a supported title"})
    new_times = speaking_times([role_key(page["role"]) for page in plan["slides"]], plan["duration_seconds"])
    for page, seconds in zip(plan["slides"], new_times, strict=True):
        page["seconds"] = seconds
    plan["changes"].append("Reflowed existing text and mapped original objects to target layouts.")
    plan["uncertainty"].append("Review suggested source links and page roles against the research question.")
    return options
