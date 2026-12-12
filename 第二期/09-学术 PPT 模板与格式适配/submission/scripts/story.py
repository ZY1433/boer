"""Seed a paper-only draft with short, locatable passages from the supplied sources."""
from collections import defaultdict
import re
import unicodedata


HEADINGS = {
    "abstract": r"abstract|summary|摘要",
    "question": r"research questions?|background|introduction|objectives?|aims?|purpose|研究问题|研究目的|目的|背景|引言",
    "method": r"materials and methods|methods?|methodology|experimental setup|study design|approach|方法|实验设计|材料与方法",
    "result": r"(?:experimental )?results?(?: and discussion)?|experiments?|findings|observations|结果与讨论|研究结果|实验结果|结果",
    "limitation": r"limitations?|scope|局限性?|适用范围|研究限制",
    "conclusion": r"conclusions?|implications|结论|小结",
    "references": r"references|bibliography|参考文献",
}
HEADING = re.compile(r"^(?:#{1,6}\s*|\d+(?:\.\d+)*[.)、]?\s+)?(?:" +
                     "|".join(f"(?P<{r}>{v})" for r, v in HEADINGS.items()) +
                     r")\s*(?:[:：.。]\s*|$)", re.I)
REFERENCE = re.compile(r"(?<![A-Za-z])(?P<kind>fig(?:ure)?\.?|table|图|表)\s*"
                       r"(?P<id>S?\d+(?:[-.]\d+)*[a-z]?)(?![A-Za-z0-9])", re.I)
CAPTION = re.compile("^"+REFERENCE.pattern, re.I)
MENTION = re.compile(r"^(?:(?:also\s+)?(?:shows?|compares?|reports?|summari[sz]es?|lists?|illustrates?|"
                     r"presents?|displays?|gives?|depicts?|indicates?|contains?|describes?|provides?|"
                     r"demonstrates?|compared|suggests?|is|are|was|were)\b|(?:中|显示|展示|给出|说明|表明|列出|比较|所示))", re.I)
STOP = set("a an the to of on in and or for by as are how was what with from this that were can have"
           " slide slides paper study table figure fig compare results show please has had at does do".split())


def references(text):
    keys = []
    for match in REFERENCE.finditer(unicodedata.normalize("NFKC", text)):
        kind = "table" if match["kind"].lower() in ("表", "table") else "figure"
        keys.append(kind+" "+match["id"].lower())
    return list(dict.fromkeys(keys))


def terms(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    # Office chart caches can serialize the same value as 20, 20.0 or 20.00.
    tokens = {t.rstrip("0").rstrip(".") if "." in t else t
              for t in re.findall(r"[a-z]+[0-9]*|\d+(?:\.\d+)?", text)} - STOP
    for word in re.findall(r"[\u3400-\u9fff]+", text):
        tokens.update(word[n:n+2] for n in range(len(word)-1))
    return tokens


def relevance(query, text):
    return sum(3 if term[0].isdigit() else 1 for term in query & terms(text))


def passage_units(item):
    if "pdf_blocks" in item:
        for at, blocks in enumerate(item["pdf_blocks"], 1):
            for n, block in enumerate(blocks, 1):
                yield at, block, {"pdf_block": n}
    else:
        for at, unit in enumerate(item["units"], 1):
            yield at, unit, {}


def source_passages(sid, item):
    """Keep each excerpt in one physical text block, line or paragraph."""
    if item["unit"] not in {"PDF page", "line", "paragraph"}:
        return {}
    picked, seen = defaultdict(list), set()
    role = None
    for at, unit, locator in passage_units(item):
        pending = []

        def collect(section, parts):
            if not section or section == "references":
                return
            text = " ".join(parts)
            phrases = [text] if section in ("visual","mention") else re.split(r"(?<=[。！？])|(?<=[.!?])\s+(?=[A-Z])", text)
            for phrase in phrases:
                phrase = phrase.strip()
                if section in ("visual","mention"):
                    phrase = phrase[:260].rstrip()
                    identity = (at, phrase)
                else:
                    if not 8 <= len(phrase) <= 260:
                        continue
                    identity = phrase
                if identity in seen:
                    continue
                seen.add(identity)
                picked[section].append({"source": sid, "at": at, "quote": phrase, **locator,
                                        "label": (CAPTION.match(phrase).group() if section in ("visual","mention") else section)})

        for offset, line in enumerate(unit.strip().splitlines()):
            line = line.strip()
            heading = HEADING.match(line)
            caption = CAPTION.match(line)
            strong = caption and line[caption.end():].startswith((".", ":", "：", "。", "—"))
            if heading:
                collect(role, pending)
                role = heading.lastgroup
                pending = [line[heading.end():].strip()]
            elif caption and (not locator or offset == 0) and (role != "references" or (strong and locator)):
                collect(role, pending)
                # Preserve a wrapped caption in a single PDF block. A title and data can share a block.
                tail = " ".join(unit.strip().split()) if locator and unit.strip().startswith(line) else line
                continuation = tail[caption.end():].lstrip()
                collect("mention" if MENTION.match(continuation) else "visual", [tail])
                pending = []
                if role != "references":
                    role = None
            elif not line:
                collect(role, pending)
                pending = []
            else:
                pending.append(line)
        collect(role, pending)
    return picked


def paper_roles(n, explicit):
    if isinstance(explicit, list) and len(explicit) == n and all(isinstance(r,str) and r.strip() for r in explicit):
        return list(explicit)
    if n <= 3:
        return {1: ["result"], 2: ["question", "result"], 3: ["question", "result", "limitation"]}[n]
    return ["question", "method", *(["result"] * (n-3)), "limitation"]


def role_key(name):
    cleaned = name.strip().lower()
    heading = HEADING.fullmatch(cleaned)
    return heading.lastgroup if heading else cleaned


def speaking_times(roles, duration):
    if not duration:
        return [None] * len(roles)
    weights = [{"result": 3, "method": 2}.get(r, 1) for r in roles]
    total = sum(weights)
    if type(duration) is int and duration >= len(roles):
        # Give each page one second, then distribute the rest by cumulative rounding.
        extra = duration - len(roles)
        times, used, cumulative = [], 0, 0
        for weight in weights:
            cumulative += weight
            end = round(extra * cumulative / total)
            times.append(1 + end - used)
            used = end
        return times
    return [duration * w / total for w in weights]


def candidates(plan, materials, query):
    options = defaultdict(list)
    requested = references(query)
    words = terms(REFERENCE.sub(" ", query))
    for sid, item in materials:
        for role, entries in source_passages(sid, item).items():
            if role not in ("visual","mention"):
                entries = sorted(entries, key=lambda e: -relevance(words, e["quote"]))[:max(6, len(plan["slides"]))]
            for i, entry in enumerate(entries, 1):
                key = f"{sid}_{role}_{i}"
                plan["evidence"][key] = entry
                options[role].append(key)
    ev = plan["evidence"]
    for group in options.values():
        group.sort(key=lambda k: -relevance(words, ev[k]["quote"]))
    focused = []
    review = plan["draft_review"]
    review["requested_visuals"] = {}
    review["discussion_refs"] = {}
    for k in options.get("mention", []):
        for name in references(ev[k]["label"]):
            review["discussion_refs"].setdefault(name, []).append(k)
    for name in requested:
        possible = [k for k in options.get("visual", []) if name in references(ev[k]["label"])]
        review["requested_visuals"][name] = possible
        if len(possible) == 1:
            focused.extend(possible)
        else:
            review["unresolved"].append({"requested": name, "candidates":possible,
                                         "action":"locate the requested panel or disambiguate its source"})
    if requested:
        options["result"] = focused
    else:
        # An abstract measurement is a better starting point than an unrelated appendix result.
        summary = [k for k in options.get("abstract", [])
                   if re.search(r"\d(?:\.\d+)?\s*(?:%|‰)|\d+\.\d+\s+[a-zA-Z]", ev[k]["quote"])]
        results = options.get("result", [])
        if summary:
            options["result"] = sorted(summary+results, key=lambda k: -relevance(words, ev[k]["quote"]))
    return dict(options)


def seed_paper(plan, materials, explicit_roles, query=""):
    options = candidates(plan, materials, query)
    pages = plan["slides"]
    roles = paper_roles(len(pages), explicit_roles)
    keys = [role_key(r) for r in roles]
    times = speaking_times(keys, plan["duration_seconds"])
    used = defaultdict(int)
    for number,(page, role, key, seconds) in enumerate(zip(pages, roles, keys, times, strict=True), 1):
        page.update(role=role, seconds=seconds)
        include = [key]
        if len(pages) <= 3:
            if key == "question" and "method" not in keys:
                include.append("method")
            if key == "result" and "limitation" not in keys:
                include.append("limitation")
        lines = []
        for section in include:
            refs = options.get(section, [])
            k = used[section]
            if k < len(refs):
                ref = refs[k]
                used[section] += 1
                lines.append({"text": plan["evidence"][ref]["quote"], "refs": [ref]})
        if lines:
            page["blocks"][0]["lines"] = lines
        if not any(line["refs"][0] in options.get(key, []) for line in lines):
            plan["draft_review"]["unresolved"].append(
                {"slide":number, "role":role,
                 "action":"locate a primary excerpt for this role; inspect the paper and state any evidence gap"})
    return options
