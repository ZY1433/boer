"""Find paper-specific reading leads; never assign a scientific conclusion from a heading."""
import re
import unicodedata

import fitz


def thumbnail(pix):
    """Small visual reference for comparison after PDF export and recompression."""
    return fitz.Pixmap(fitz.Pixmap(fitz.csGRAY, pix), 40, 24).samples


LABEL = re.compile(
    r"^\s*(?P<kind>fig(?:ure)?\.?|table|tab\.?|图|表)\s*"
    r"(?P<number>S?\d+(?:[.-]\d+)*|[IVXLCDM]+)(?![a-zA-Z0-9])", re.I)
RESULT = re.compile(r"\b(?:measured|observed|found|obtained|estimated|increased|decreased|achieved|"
                    r"reached|improved|stayed|remained|average|results?|compared|reduc(?:e[ds]?|tion)|"
                    r"sav(?:es?|ed)|outperforms?|compressed|from .{1,50} to)\b|测得|结果|表明|达到|相比|提升|减少", re.I)
BOUNDARY = re.compile(
    r"\b(?:limit(?:ation|ed|s|ations)?|uncertaint(?:y|ies)|caveat|only|cannot|unable|could not|"
    r"assum(?:e[ds]?|ptions?)|credible|confidence interval|needs? further|however|depends? on|"
    r"conditional|misleading|equivalent to|further work|future work)\b|局限|仅|误差|不确定|假设|有待|尚未", re.I)
METHOD = re.compile(r"\b(?:we (?:used?|propose[ds]?|introduce[ds]?|designed|developed|performed|tested)|"
                    r"method[s]?|setups?|protocol|via|using|baseline|control group)\b|采用|方法|对照|测量装置", re.I)
QUESTION = re.compile(r"\b(?:problem|challenge|aim|goal|objective|unclear|investigate|difficult|"
                      r"remains?|lack|important|to achieve|we (?:experimentally )?(?:present|report|demonstrate))\b"
                      r"|问题|挑战|目的|关键", re.I)
MEASURE = re.compile(r"\d(?:\.\d+)?\s*(?:%|°|σ|±|×|[kmgt]i?b\b|[a-zµμ]+/|ms\b|[km]?Hz\b|years?\b|weeks?\b|hours?\b|倍|天|小时)", re.I)
END = re.compile(r"^\s*(?:(?:[IVX]+|\d+)\.?\s+)?(?:references|bibliography|acknowledg(?:e)?ments?|参考文献|致谢)\s*$", re.I)
RESTART = re.compile(r"^\s*(?:[A-Z]\.?\s+)?(?:appendix|supplement(?:ary)?\s+(?:note|material)|附录|补充材料)", re.I)
EXPERIMENT = re.compile(r"\b(?:test(?:s|ed)?|measurement[s]?|field|exposed|detector[s]?)\b|实验|试验|现场", re.I)
CAVEAT = re.compile(r"\b(?:ha(?:s|ve) not|not (?:yet|tested|included|evaluated|fully|allowed|counted)|"
                    r"does not support|case when|only (?:for|on|when|under)|restricted to)\b|未能|未验证|尚未", re.I)
METADATA = re.compile(r"\S+@\S+|^arXiv:|^Published as (?:a|an) |^(?:abstract|摘要)\s*$", re.I)
OTHER_WORK = re.compile(r"^(?:[A-Z][\w-]+ et al\.\s*[\[(]\d{4}|(?:for example|e\.g\.|prior work)\b)", re.I)


def label_of(value):
    match = LABEL.match(unicodedata.normalize("NFKC", value))
    if match:
        kind = "table" if match["kind"].lower().startswith(("tab", "表")) else "figure"
        return kind, match["number"].upper()


def relative(rect, page):
    box = (fitz.Rect(rect) * page.rotation_matrix) & page.rect
    return [round(value / size, 7) for value, size in zip(box, (page.rect.width, page.rect.height)*2)]


def caption_blocks(page, blocks):
    # PDF producers sometimes put the left and right column in the same block.
    for b in blocks:
        for line in b[4].splitlines():
            token = line.strip()
            if not LABEL.match(token):
                continue
            start = b[4].find(token)
            rect = b[:4]
            if start > 0:
                rects = page.search_for(token, clip=fitz.Rect(rect)+(-1,-1,1,1))
                if len(rects) == 1:
                    # On the next line of the same column this can be prose
                    # ("shown in \nTable I. ..."), not a new caption.
                    prefix = b[4][:start].strip()
                    # A chart's axis label is sometimes grouped with its caption.
                    axis = (len(prefix) <= 75 and "\n" not in prefix and
                            re.search(r"\([^)]{1,38}\)$|\[[^]]{1,18}\]$", prefix))
                    if abs(rects[0].x0-b[0]) < 24 and prefix and not axis:
                        continue
                    rect = tuple(rects[0])
                else:
                    continue
            yield (*rect, b[4][start:])


def captions(page, blocks=None):
    """Keep captions separate from prose mentions. A bbox is a hint, not a panel ID."""
    blocks = page.get_text("blocks") if blocks is None else blocks
    images = None
    for block in caption_blocks(page, blocks):
        text = " ".join(block[4].split())
        match = LABEL.match(text)
        if not match or not re.match(r"\s*(?:[.:：。]|[–—])(?:\s|$|[\u3400-\u9fff])", text[match.end():]):
            continue
        kind, number = label_of(text)
        label = ("Fig. " if kind == "figure" else "Table ") + number
        item = {"label": label, "at": page.number+1, "quote": text[:150].rsplit(" ", 1)[0] if len(text)>150 else text,
                "caption_box": relative(block[:4], page)}
        if kind == "figure":
            if images is None:
                images = [fitz.Rect(i["bbox"]) for i in page.get_image_info()]
            x0, y0, x1, _ = block[:4]
            # One contiguous full-width raster is safe to suggest. Do not turn an
            # inset, a marker, or one raster tile of a vector figure into the figure.
            near = [im for im in images if -16 <= y0-im.y1 <= 28 and im.height >= 40 and
                    min(x1, im.x1)-max(x0, im.x0) >= (x1-x0)*.49]
            if len(near) == 1 and len(images) == 1:
                item["crop"] = relative(near[0], page)
        yield item


def passages(blocks):
    lines = []
    for block in blocks:
        raw = block[4].strip()
        if END.fullmatch(raw):
            break
        if (LABEL.match(raw) or re.match(r"^\[\d+\]\s", raw) or METADATA.search(raw)
                or (len(raw) < 70 and re.match(r"^\d+(?:\.\d+)*\s+[A-Z]", raw) and raw.isupper())):
            lines.append("\n")
            continue
        if len(raw) >= 3:
            lines.append(raw)
    for text in re.split(r"\n\n+|(?<=[。！？])|(?<=[.?!])\s+(?=[A-Z\u3400-\u9fff])", "\n".join(lines)):
        text = " ".join(text.split())
        if 26 <= len(text) <= 420 and not OTHER_WORK.match(text):
            yield text


def guide(path, sid, per_role=5):
    """Rank short verbatim candidates across pages, without dropping source identity."""
    leads = {r: [] for r in ("question", "method", "result", "scope")}
    exhibits = {}
    references = False
    with fitz.open(path) as pdf:
        for page in pdf:
            blocks = page.get_text("blocks")
            for obj in captions(page, blocks):
                obj["source"] = sid
                old = exhibits.get(obj["label"])
                if not old or ("crop" in obj and "crop" not in old):
                    exhibits[obj["label"]] = obj
            if any(RESTART.match(b[4]) for b in blocks):
                references = False
            if references:
                continue
            references = any(END.fullmatch(b[4]) for b in blocks)
            # Re-evaluate candidates against original order. Skipping a figure
            # must not splice together two non-contiguous sentences.
            original = "".join(page.get_text().split())
            for text in passages(blocks):
                if "".join(text.split()) not in original or re.search(r"\[\d+\].*\b(?:19|20)\d{2}\b", text):
                    continue
                numeric = bool(re.search(r"\d", text))
                measure = bool(MEASURE.search(text))
                scores = {"question": (2 if page.number < 2 else 0) + int(bool(QUESTION.search(text))),
                          "method": 3*bool(METHOD.search(text)) + measure,
                          "result": 2*bool(RESULT.search(text)) + numeric + 2*measure + bool(EXPERIMENT.search(text)),
                          "scope": 3*bool(BOUNDARY.search(text)) + measure + numeric}
                if re.search(r"\b(?:only|misleading|cannot|uncertaint\w+|limited)\b|仅|误差", text, re.I):
                    scores["scope"] += 2
                if re.search(r"\b(?:caution|misleading|cannot|limited to|not necessarily|not imply)\b|不能|尚不|仅适用", text, re.I):
                    scores["scope"] += 5
                if CAVEAT.search(text):
                    scores["scope"] += 9
                if measure and RESULT.search(text) and re.search(
                        r"\b(?:by|from|over|below|above|without|compared with|than)\b|相比|高于|低于|提高|降低", text, re.I):
                    scores["result"] += 3
                if re.search(r"\b(?:for|during|over)\s+\d+[\s-]+(?:days?|weeks?|months?|years?)\b", text, re.I) and EXPERIMENT.search(text):
                    scores["scope"] += 6
                for role, score in scores.items():
                    if score >= 3 and (role != "result" or (numeric and RESULT.search(text))):
                        leads[role].append((score, page.number+1, text))
    result = {}
    for role, rows in leads.items():
        chosen, used = [], set()
        for _, at, text in sorted(rows, key=lambda r: (-r[0], r[1])):
            if at in used:
                continue
            used.add(at)
            chosen.append({"source": sid, "at": at, "label": f"{role} / p. {at}", "quote": text})
            if len(chosen) >= per_role:
                break
        result[role] = chosen
    return {"exhibits": list(exhibits.values()), "passages": result}


def check_crop(entry, path, pages):
    """Re-read the source, not caption coordinates copied into a plan."""
    wanted = label_of(entry.get("label", ""))
    quoted = label_of(entry.get("quote", ""))
    if wanted and quoted and wanted != quoted:
        raise ValueError(f"exhibit label {wanted} contradicts quoted caption {quoted}")
    expected = wanted or quoted
    if not expected:
        return {"status": "review", "reason": "unlabelled visual: check the original page"}
    key = (path, entry["at"])
    if key not in pages:
        with fitz.open(path) as doc:
            pages[key] = list(captions(doc[entry["at"]-1]))
    matched = [obj for obj in pages[key] if label_of(obj["label"]) == expected]
    if len(matched) != 1:
        return {"status": "review", "reason": "no unique caption on cited page"}
    caption = matched[0]
    if "crop" not in caption:
        return {"status": "review", "reason": "caption found, verify vector or panel crop",
                "caption_box": caption["caption_box"]}
    image = fitz.Rect(caption["crop"])
    crop = fitz.Rect(entry["crop"])
    shared = (crop & image).get_area()
    if not shared:
        raise ValueError(f"crop misses the image above {caption['label']} on page {entry['at']}")
    coverage = shared/image.get_area()
    check = {"status": "matched", "image_overlap": round(coverage, 3), "caption_box": caption["caption_box"]}
    if coverage < .9 or shared/crop.get_area() < .45:
        check.update(status="review", reason="check panel, legend and axes against original")
    return check


def check_exhibit_mentions(text, refs, entries):
    available = {label_of(entries[key].get("label", "")) for key in refs}
    available.discard(None)
    if not available:
        return
    for match in re.finditer(r"(?:\b(?:fig(?:ure)?|table)\.?\s*|[图表]\s*)(?:S?\d+|[IVXLCDM]+\b)", text, re.I):
        wanted = label_of(match.group())
        if wanted and wanted not in available:
            raise ValueError(f"{match.group()} absent from cited exhibit labels; check refs")
