"""Conservative consistency checks for an author's narrative and measurements."""
from decimal import Decimal
import re
import unicodedata

from sources import QUANTITY, check_claim, normalized


def quantities(text):
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    return [(m, normalized(m.group())) for m in QUANTITY.finditer(text)]


def changes(text):
    """Extract explicit ordered pairs only. Avoid treating any two numbers as a trend."""
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    items = quantities(text)
    for (a, first), (b, last) in zip(items, items[1:]):
        if (re.search(r"(?:\bfrom|从|由)\s*$", text[:a.start()], re.I)
                and re.fullmatch(r"\s*(?:to|(?:下降|上升|下调|增加|减少|提高|降低|升|降|增|减)?[到至])\s*",
                                 text[a.end():b.start()], re.I)):
            yield first, last


def cited_pairs(refs, entries):
    return {pair for key in refs for pair in changes(entries[key].get("quote", ""))}


def direction(text):
    if re.search(r"\b(?:not|neither|no|never)\b|不|未|没有|并非|[?？]", text, re.I):
        return None
    down = re.search(r"\b(?:fell|dropped|declined|decrease[ds]?|lower)\b|下降|降低|下滑|降至|减少|更低", text, re.I)
    up = re.search(r"\b(?:rose|grew|increase[ds]?|higher)\b|上升|提高|升至|增加|更高", text, re.I)
    if bool(down) != bool(up):
        return -1 if down else 1
    return None


def number(value):
    match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)([^\d]*)", value)
    if match:
        return Decimal(match[1]), match[2]


def sign(pair):
    before, after = map(number, pair)
    if not before or not after or before[1] != after[1]:
        return None
    return (after[0] > before[0]) - (after[0] < before[0])


def validate_comparisons(claim, entries):
    text = claim["text"]
    refs = claim["refs"]
    source = cited_pairs(refs, entries)
    for first, last in changes(text):
        if first != last and (last, first) in source and (first, last) not in source:
            raise ValueError(f"reversed source comparison: {first} to {last}")
        stated = direction(text)
        if stated and sign((first, last)) not in (None, stated):
            raise ValueError(f"comparison wording contradicts {first} to {last}")
    checks = []
    for spec in claim.get("comparisons", []):
        a, b = spec["before"], spec["after"]
        if a not in refs or b not in refs:
            raise ValueError(f"comparison needs both {a} and {b} in refs")
        pair = [normalized(entries[k]["quote"]).replace("−", "-") for k in (a, b)]
        actual = sign(pair)
        expected = {"decrease": -1, "equal": 0, "increase": 1}[spec["direction"]]
        if actual != expected:
            raise ValueError(f"{a} → {b}: {pair} do not support {spec['direction']} in matching units")
        checks.append({**spec, "values": pair})
    if checks and direction(text) and len({x["direction"] for x in checks}) == 1:
        if direction(text) != sign(checks[0]["values"]):
            raise ValueError("claim conflicts with declared comparison direction")
    return checks


def validate_before_after(rows, entries):
    """A source sentence can support several cells but their conditions differ."""
    labels = {"before": 0, "baseline": 0, "pre": 0, "之前": 0, "实验前": 0, "干预前": 0,
              "after": 1, "post": 1, "之后": 1, "实验后": 1, "干预后": 1}
    for i, row in enumerate(rows[1:], 1):
        for j, cell in enumerate(row[1:], 1):
            for header in (row[0], rows[0][j]):
                idx = labels.get(normalized(header["text"]).casefold())
                if idx is None:
                    continue
                pairs = cited_pairs(cell["refs"], entries)
                if len(pairs) == 1:
                    pair = next(iter(pairs))
                    value = normalized(cell["text"])
                    if value in pair and value != pair[idx]:
                        raise ValueError(f"table ({i+1},{j+1}) {header['text']}: expected {pair[idx]}, got {value}")


def check_group_trend(title, block):
    """Check a universal claim across categories for a two-series comparison."""
    if block["kind"] != "chart" or len(block["categories"]) < 2 or len(block["series"]) < 2:
        return
    text = title["text"]
    if not direction(text) or not re.search(r"\b(?:both|all)\b|均|都|皆|全部", text, re.I):
        return
    matrix = [[point["value"] for point in series["points"]] for series in block["series"]]
    if block.get("comparison_axis") == "categories":
        matrix = list(zip(*matrix, strict=True))
    if len(matrix) != 2:
        return
    pairs = [(a, b) for a, b in zip(*matrix, strict=True) if a is not None and b is not None]
    if any(a < b for a, b in pairs) and any(a > b for a, b in pairs):
        raise ValueError(f"mixed change {pairs}: check the universal claim and comparison_axis")


def check_sample_facts(spec, notes):
    """Catch a direct statement assigning an unambiguous table value to the wrong row."""
    grids = [b["rows"] for b in spec["blocks"] if b["kind"] == "table"]
    if len(grids) != 1 or len(grids[0]) < 3:
        return
    facts = {}
    for row in grids[0][1:]:
        name = row[0]["text"].strip().casefold()
        if len(name) < 2 or name in facts or name.isnumeric():
            return
        facts[name] = {val for cell in row[1:] for _,val in quantities(cell["text"])}
    claims = [spec["title"], *notes] + [line for b in spec["blocks"] if b["kind"]=="text" for line in b["lines"]]
    for claim in claims:
        if claim.get("quantity_explanation"):
            continue
        for sentence in re.split(r"[。！？；\n]|(?<=[.!?])\s", claim["text"].casefold()):
            names = [key for key in facts if key in sentence]
            values = quantities(sentence)
            if len(names) != 1 or len(values) != 1:
                continue
            match, value = values[0]
            prefix = sentence[:match.start()]
            # Do not infer relationships from comparative or counterfactual prose.
            if not re.search(r"(?:为|是|达到|录得|=|\bis|\bwas|\breached|\bof)\s*$", prefix):
                continue
            if re.search(r"未|不|若|假如|相比|相对|高于|低于|\b(?:not|if|than|vs|unlike)\b", sentence):
                continue
            owners = [key for key, numbers in facts.items() if value in numbers]
            if len(owners) == 1 and owners != names:
                raise ValueError(f"sample mismatch: {value} belongs to {owners[0]!r} in the table, "
                                 f"not {names[0]!r} in {claim.get('role','claim')}")


def speaker_notes(spec, page_refs, entries):
    """Bind additional speaker facts without requiring spoken page numbers as data."""
    notes = spec["notes"]
    lines, links = [], []
    if isinstance(notes, dict):
        parts = [(k, notes[k]) for k in ("emphasis", "backup", "transition")]
    else:
        parts = [("notes", notes)]
    body = [spec["title"]["text"]] + [c["text"] for b in spec["blocks"] if b["kind"] == "text" for c in b["lines"]]
    for role, item in parts:
        claim = item if isinstance(item, dict) else {"text": item, "refs": page_refs}
        text = claim["text"].strip()
        if not text or normalized(text) in {normalized(t) for t in body + lines}:
            raise ValueError(f"{role}: supply distinct speaker notes, do not repeat slide text")
        spoken = re.sub(r"\bslide\s+\d+\b|第\s*\d+\s*页", "", text, flags=re.I)
        try:
            check_claim({**claim, "text": spoken}, entries)
            comparisons = validate_comparisons(claim, entries)
        except ValueError as exc:
            raise ValueError(f"{role}: {exc}") from exc
        lines.append(text)
        links.append({**claim, "role": role, "comparison_checks": comparisons})
    if isinstance(notes, dict):
        # The first two lines form the spoken script. Keep the answer to a
        # possible question outside the sequence the speaker reads aloud.
        return f"{lines[0]}\n{lines[2]}\n\nQ&A · {lines[1]}", links
    return "\n".join(lines), links
