"""Check explicit spellings and direct signed statements, not arbitrary prose."""
import re
import unicodedata
from itertools import combinations

from relations import has_term


def normal(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def check_name(item, lines, sources):
    """A selected entity row is authoritative for its name, not for quantities."""
    names = []
    for ref in item["refs"]:
        row = sources[ref].get("row", {})
        for key, cell in row.items():
            if cell and normal(key) in {"label", "name", "entity", "名称", "实体名", "alias", "别名"}:
                names.append(cell.strip())
    if not names:
        return
    text = " ".join(lines)
    if any(has_term(text, name) for name in names):
        return
    if any(has_term(sources[ref].get("excerpt", ""), text) for ref in item["refs"]):
        return
    # A reading or annotation in place of the primary label has a separate unit audit.
    if any(re.fullmatch(r"[^\W\d_]+(?:[-_][^\W\d_]+)*", s) for s in lines) or (
            item.get("category") and not re.search(r"\d", text)):
        raise ValueError(f"{item['id']}: label {text!r} differs from cited names {names}; "
                         "bind the label column or cite the displayed alias")


ACT = r"activat(?:e|es|ed|ing|ion)|激活"
INH = r"inhibit(?:s|ed|ing|ion)?|suppress(?:es|ed|ing|ion)?|抑制"
VERB = rf"(?P<verb>{ACT}|{INH})"


def entity(text):
    text = normal(text)
    if not text:
        raise ValueError("empty relation endpoint")
    left = r"(?<![a-z0-9_])" if text[0].isascii() else ""
    right = r"(?![a-z0-9_])" if text[-1].isascii() else ""
    return left + re.escape(text) + right


def effect(verb):
    return "activate" if re.fullmatch(ACT, verb) else "inhibit"


def check_role_pairs(edges, sources):
    """Catch reciprocal swaps only when both roles have distinct literal evidence."""
    candidates = []
    for edge in edges:
        label = re.sub(r"[\(（][^()（）]*[\)）]", " ", edge.get("label", ""))
        tokens = set(re.findall(r"[a-z][a-z0-9_-]{2,}|[\u3400-\u9fff]{2,}", normal(label)))
        tokens -= {"the", "and", "from", "into", "for", "with", "via", "through", "of", "per"}
        evidence = [sources[k].get("quote") or sources[k].get("excerpt", "") for k in edge["refs"]]
        if tokens and any(evidence) and not any(has_term(s,t) for t in tokens for s in evidence):
            candidates.append((edge,tokens,evidence))
    for (a,left,first), (b,right,second) in combinations(candidates,2):
        if a["to"] != b["to"] and a["from"] != b["from"]:
            continue
        if (not left & right and any(all(has_term(s,t) for t in left) for s in second)
                and any(all(has_term(s,t) for t in right) for s in first)):
            raise ValueError(f"{a['id']} / {b['id']}: possible swapped roles; each label occurs only "
                             "in the other edge's evidence. Check the original passages and endpoints.")


def signed_evidence(edge, records, sources):
    """Compare canonical relation rows and direct statements with the displayed direction."""
    kind = edge["kind"]
    key = edge["id"]
    for field in ("label", "display_label"):
        word = normal(edge.get(field) or "")
        if re.fullmatch(VERB, word) and effect(word) != kind:
            raise ValueError(f"{key}: {field} {word!r} conflicts with {kind} terminal")
    anchors = edge.get("evidence_terms", {})
    def names(role):
        label = " ".join(records[edge[role]]["resolved_lines"])
        return entity(" ".join(anchors[role]) if anchors.get(role) else label), {normal(edge[role]),normal(label)}
    (src,src_names),(dst,dst_names) = names("from"),names("to")
    ambiguous = src == dst and edge["from"] != edge["to"]
    observed = set()
    for ref in edge["refs"]:
        source = sources[ref]
        row = source.get("row", {})
        if {"from", "to"} <= row.keys():
            start,end = normal(row["from"]),normal(row["to"])
            relation = normal(row.get("kind") or "")
            if relation not in {"flow","sequence","associate","activate","inhibit"}:
                relation = kind  # Only the endpoint direction is available.
            forward = start in src_names and end in dst_names
            reverse = start in dst_names and end in src_names
            if forward or reverse:
                if row.get("condition") and normal(row["condition"]) != normal(edge.get("condition") or ""):
                    raise ValueError(f"{key}: condition differs from {ref}.condition")
                observed.add((not forward and relation!="associate", relation, ref))
            elif row.get("kind") in {"flow","sequence","associate","activate","inhibit"} and len(edge["refs"])==1:
                raise ValueError(f"{key}: neither endpoint pair matches {ref}.from/to; use source IDs")
        if ambiguous:
            continue
        quote = normal(source.get("quote") or source.get("excerpt", ""))
        for clause in re.split(r"[;.!?。；！？]", quote):
            if edge.get("condition") and not has_term(clause, edge["condition"]):
                continue
            for reverse, a, b in ((False, src, dst), (True, dst, src)):
                if kind=="flow":
                    obj = r"(?:(?:a |the )?(?:signal|pulse|reading|message)s? |data )?"
                    if (re.search(rf"{a} (?:sends?|transmits?) {obj}to (?:the )?{b}",clause)
                            or re.search(rf"{b} receives? {obj}from (?:the )?{a}",clause)
                            or re.search(rf"{a}\s*向\s*{b}\s*(?:发送|传输)",clause)):
                        observed.add((reverse and src!=dst, "flow", ref))
                active = rf"{a}\s*(?P<neg>(?:does |did |do )?not |未|不|没有)?{VERB}\s*(?:the |a )?{b}"
                passive = rf"{b}\s+(?:is|was|are|were)\s+(?P<neg>not )?{VERB} by (?:the |a )?{a}"
                for pattern in (active, passive):
                    match = re.search(pattern, clause)
                    if match:
                        if match["neg"]:
                            raise ValueError(f"{key}: negated statement in {ref} cannot establish {kind}")
                        observed.add((reverse and src != dst, effect(match["verb"]), ref))
    if not observed:
        if kind not in {"activate","inhibit"} and not ambiguous:
            return None
        return {"status": "review", "reason": "no unambiguous direct statement; check cited context"}
    if not any(not reverse and sign == kind for reverse, sign, _ in observed):
        raise ValueError(f"{key}: direction or effect {kind} contradicts {sorted(observed)}")
    if any(not reverse and sign != kind for reverse, sign, _ in observed):
        raise ValueError(f"{key}: conflicting evidence; cite distinct conditions or narrower excerpts")
    return {"status": "matched", "refs": sorted({ref for reverse, _, ref in observed if not reverse})}
