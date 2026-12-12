"""Wrap each logical label inside its existing node while retaining editable text."""
from functools import lru_cache
import math
import re
import unicodedata


@lru_cache(maxsize=32)
def metric_font(family):
    try:
        from PIL import ImageFont
        aliases = ("Arial.ttf", "LiberationSans-Regular.ttf") if family.lower() in {"arial","helvetica","sans-serif"} else ()
        for candidate in (family, family + ".ttf", *aliases, "DejaVuSans.ttf"):
            try:
                return ImageFont.truetype(candidate, 100)
            except OSError:
                continue
    except ImportError:
        pass
    return None


def advance(text, size, font):
    if font is not None and text.isascii():
        # Reserve width for substitution when the editor and the PDF backend
        # resolve the family's narrow glyphs differently.
        return max(font.getlength(text) / 100, len(text)*.56) * size
    return size * sum(1 if unicodedata.east_asian_width(c) in "WF" else .65 for c in text)


def wrap(text, width, size, font):
    if advance(text, size, font) <= width:
        return [text]
    # Break a long hyphenated word only when the intact word cannot fit.
    # Preserve the hyphen and never split a signed value or a numeric range.
    words = []
    for token in re.findall(r"\s+|[\u3000-\u9fff]|[^\s\u3000-\u9fff]+",text):
        if advance(token,size,font)>width:
            words.extend(re.split(r"(?<=[A-Za-z]-)(?=[A-Za-z])",token))
        else:
            words.append(token)
    pieces = []
    current = ""
    for word in words:
        if current.strip() and not word.isspace() and advance(current+word, size, font) > width:
            pieces.append(current.rstrip())
            current = ""
        current += word
    pieces.append(current.rstrip())
    return pieces


def fit_label(item, lines, family, min_size):
    _, _, w, h = item["box"]
    size = item.get("size", 17)
    if not math.isfinite(size) or size <= 0:
        raise ValueError(f"{item['id']}: invalid text size")
    floor = min(size, min_size)
    font = metric_font(family)
    while True:
        rows = [(i, j, part) for i, line in enumerate(lines, 1)
                for j, part in enumerate(wrap(line, w-10, size, font), 1)]
        if (size*(1+1.25*(len(rows)-1)) <= h-4
                and all(advance(row[2], size, font) <= w-10 for row in rows)):
            return rows, size
        if size <= floor:
            raise ValueError(f"{item['id']}: label does not fit box {item['box']}; enlarge the box or canvas")
        size = max(floor, size - 0.5)
