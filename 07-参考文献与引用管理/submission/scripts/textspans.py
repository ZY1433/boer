"""Conservative Markdown non-prose ranges; no rewriting inside code or links.

This is a bounded scanner, not a full CommonMark/Pandoc AST implementation.
Ranges are Python Unicode offsets in the original text.
"""
import re


def escaped(text, index):
    start = index - 1
    while start >= 0 and text[start] == "\\":
        start -= 1
    return (index - start - 1) % 2 == 1


def protected_spans(text):
    spans, fence, offset = [], None, 0
    for line in text.splitlines(keepends=True):
        content = re.sub(r"^(?: {0,3}> ?)+", "", line)
        if fence:
            spans.append((offset, offset + len(line)))
            if re.match(r" {0,3}" + re.escape(fence[0]) + "{" + str(fence[1]) + r",}[ \t]*(?:\r?\n)?$", content):
                fence = None
        else:
            opening = re.match(r" {0,3}(`{3,}|~{3,})", content)
            if opening:
                token = opening.group(1)
                fence = (token[0], len(token))
                spans.append((offset, offset + len(line)))
            elif re.match(r"(?: {4}|\t)", content) or re.match(r" {0,3}\[[^\]\n]+\]:", content):
                spans.append((offset, offset + len(line)))
        offset += len(line)
    def covered(pos):
        return any(a <= pos < b for a, b in spans)
    # HTML comments / code containers / tags, autolinks, and ordinary URLs.
    patterns = [r"<!--(?:[\s\S]*?-->|[\s\S]*$)",
                r"(?is)<(?:pre|code)\b[^>]*>.*?(?:</(?:pre|code)\s*>|$)",
                r"</?[A-Za-z][A-Za-z0-9:-]*(?:\s+[^>\n]*)?/?>",
                r"<(?:https?://|mailto:)[^>\n]+>", r"https?://[^\s<>]+"]
    for pattern in patterns:
        spans.extend((m.start(), m.end()) for m in re.finditer(pattern, text))
    # A code span ends only at a backtick run of the same length.
    cursor = 0
    while cursor < len(text):
        opening = re.search(r"`+", text[cursor:])
        if not opening:
            break
        a, b = cursor + opening.start(), cursor + opening.end()
        cursor = b
        if covered(a) or escaped(text, a):
            continue
        closing = re.search(r"(?<!`)" + "`" * (b - a) + r"(?!`)", text[b:])
        if closing:
            end = b + closing.end()
            spans.append((a, end))
            cursor = end
    # Protect complete inline links, including citation-looking link labels.
    cursor = 0
    while cursor < len(text):
        a = text.find("[", cursor)
        if a < 0:
            break
        cursor = a + 1
        if covered(a) or escaped(text, a):
            continue
        depth, b = 1, a + 1
        while b < len(text) and depth:
            if not escaped(text, b):
                depth += (text[b] == "[") - (text[b] == "]")
            b += 1
        if depth or b >= len(text):
            continue
        if text[b] == "(":
            depth, end = 1, b + 1
            while end < len(text) and depth:
                if not escaped(text, end):
                    depth += (text[end] == "(") - (text[end] == ")")
                end += 1
            if not depth:
                spans.append((a, end))
                cursor = end
        elif text[b] == "[":
            end = text.find("]", b + 1)
            if end >= 0:
                spans.append((a, end + 1))
                cursor = end + 1
    for match in re.finditer(r"\[[^\]\n]*\]", text):
        if escaped(text, match.start()):
            spans.append((match.start(), match.end()))
    merged = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def mask_protected(text):
    parts, start = [], 0
    for a, b in protected_spans(text):
        parts.extend((text[start:a], re.sub(r"[^\n]", " ", text[a:b])))
        start = b
    parts.append(text[start:])
    return "".join(parts)
