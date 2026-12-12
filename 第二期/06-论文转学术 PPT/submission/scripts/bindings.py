"""Check the physical row and column of cited data, even when numbers repeat."""
from collections import defaultdict
import re
import unicodedata

import fitz

def data_cells(block):
    """Yield the two displayed axis labels and the evidence for each data cell."""
    if block["kind"] == "chart":
        for series in block["series"]:
            for cat, point in zip(block["categories"], series["points"], strict=True):
                yield series["name"], str(cat), point["ref"]
    else:
        rows = block["rows"]
        for row in rows[1:]:
            for head, cell in zip(rows[0][1:], row[1:], strict=True):
                for key in cell["refs"]:
                    yield row[0]["text"], head["text"], key


def tokens(label):
    return re.findall(r"[^\W_]+|[^\w\s]", unicodedata.normalize("NFKC", label).casefold())


def match_label(text, labels):
    words = tokens(text)
    matches = []
    for name, pattern in labels.items():
        if pattern and any(words[i:i+len(pattern)] == pattern for i in range(len(words))):
            matches.append(name)
    if matches:
        longest = max(len(labels[k]) for k in matches)
        best = [k for k in matches if len(labels[k]) == longest]
        if len(best) == 1:
            return best[0]
    return None


def pdf_headers(path, page_number, cells, labels):
    """Read labels from the physical page. Never infer a location from a number."""
    with fitz.open(path) as doc:
        page = doc[page_number-1]
        width, height = page.rect.width, page.rect.height
        rects = {key: fitz.Rect(x0*width, y0*height, x1*width, y1*height) * page.derotation_matrix
                 for key, (x0, y0, x1, y1) in cells.items()}
        words = page.get_text("words")
    top = min(r.y0 for r in rects.values())
    left = min(r.x0 for r in rects.values())
    # Short phrases can be spread across words, or split between PDF text runs.
    bands = []
    for word in sorted(words, key=lambda w: w[1]+w[3]):
        mid = (word[1]+word[3])/2
        if not bands or mid-bands[-1][0] > 3:
            bands.append((mid, []))
        bands[-1][1].append(word)
    headers = []
    for mid, line in bands:
        line.sort(key=lambda w: w[0])
        if mid >= top or top-mid > 250:
            continue
        for i, first in enumerate(line):
            if first[2] < left-25:
                continue
            phrase = []
            for last in line[i:i+6]:
                if phrase and last[0]-phrase[-1][2] > 12:
                    break
                phrase.append(last)
                parts = tokens(" ".join(w[4] for w in phrase))
                for label, target in labels.items():
                    if parts == target:
                        headers.append((mid, (first[0]+last[2])/2, label))
    result = {}
    for key, rect in rects.items():
        x, y = (rect.x0+rect.x1)/2, (rect.y0+rect.y1)/2
        row = " ".join(w[4] for mid, line in bands if abs(mid-y) <= 4
                       for w in line if w[2] <= left+1)
        candidates = [(round(top-mid), abs(x-hx), label) for mid, hx, label in headers
                      if abs(x-hx) <= min(16, max(7, rect.width/2))]
        col = min(candidates)[2] if candidates else None
        result[key] = (match_label(row, labels), col)
    return result


def audit_grid(block, entries, sources):
    """A recognized conflicting label is an error. An unresolved label needs review."""
    aliases = block.get("source_labels", {})
    pairs = list(data_cells(block))
    labels = {label: tokens(aliases.get(label, label)) for a, b, _ in pairs for label in (a, b)}
    if aliases and len({tuple(v) for v in labels.values()}) != len(labels):
        raise ValueError("ambiguous source_labels: different displayed labels map to one source label")
    pages = defaultdict(dict)
    found = {}
    for _, _, key in pairs:
        e = entries[key]
        if "cell_box" in e:
            pages[e["source"], e["at"]][key] = e["cell_box"]
        elif "column" in e:
            header, *rows = sources[e["source"]]["records"]
            row = rows[e["at"]-2]
            row_key = block.get("row_key", header[0])
            if header.count(row_key) != 1 or header.index(row_key) >= len(row):
                raise ValueError(f"{key}: missing or ambiguous row_key {row_key}")
            found[key] = (match_label(row[header.index(row_key)], labels), match_label(e["column"], labels))
    for (sid, page), cells in pages.items():
        found.update(pdf_headers(sources[sid]["path"], page, cells, labels))

    checks = []
    for a, b, key in pairs:
        row, column = found.get(key, (None, None))
        # Accept charts with categories on rows or on columns, including reordering.
        if not any((row is None or row == r) and (column is None or column == c)
                   for r, c in ((a, b), (b, a))):
            raise ValueError(f"{key}: axis mismatch, source row/column {row!r}/{column!r}, "
                             f"display {a!r}/{b!r}. Check source_labels or point references")
        if key in found:
            checks.append({"ref": key, "display": [a, b], "row": row, "column": column,
                           "status": "matched" if row and column else "review"})
        elif block["kind"] == "chart":
            checks.append({"ref": key, "display": [a, b], "status": "review"})
    return checks
