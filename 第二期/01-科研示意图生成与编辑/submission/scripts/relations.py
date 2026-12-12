"""Check stated edge roles against selected rows or literal terms in located excerpts."""
import re
import unicodedata
from collections import defaultdict


def conditioned_edges(edges, sources):
    """Require evidence-backed, disjoint conditions for opposite effects on the same target."""
    signs = defaultdict(lambda: defaultdict(set))
    for edge in edges:
        if edge["kind"] in {"activate", "inhibit"}:
            condition = edge.get("condition","")
            if not isinstance(condition,str):
                raise ValueError(f"{edge['id']}: condition must be text")
            key = " ".join(unicodedata.normalize("NFKC",condition).casefold().split())
            signs[(edge["from"],edge["to"])][edge["kind"]].add(key)
    for pair, kinds in signs.items():
        if len(kinds)==2 and ("" in kinds["activate"] | kinds["inhibit"] or kinds["activate"] & kinds["inhibit"]):
            raise ValueError(f"{pair}: opposite effects need distinct, nonempty conditions")
    result = []
    for edge in edges:
        condition = edge.get("condition")
        if condition:
            excerpts = []
            for ref in edge["refs"]:
                source = sources[ref]
                excerpts.extend([source.get("excerpt",""), *source.get("row",{}).values(),
                                 source.get("visual_review",{}).get("observation","")])
            if not any(isinstance(value,str) and has_term(value,condition) for value in excerpts):
                raise ValueError(f"{edge['id']}: condition absent from cited evidence")
            label = edge.get("label","")
            edge = dict(edge, display_label=f"{label} ({condition})" if label else condition)
        result.append(edge)
    return result


def has_term(value, term):
    def normalized(s):
        return " ".join(unicodedata.normalize("NFKC", s).casefold().split())
    term = normalized(term)
    if not term:
        return False
    # Keep Latin identifiers whole. CJK phrases can occur within unspaced text.
    left = r"(?<![a-z0-9_])" if re.match(r"[a-z0-9_]", term[0]) else ""
    right = r"(?![a-z0-9_])" if re.match(r"[a-z0-9_]", term[-1]) else ""
    return re.search(left + re.escape(term) + right, normalized(value)) is not None


def check_row(item, sources):
    binding = item["evidence_row"]
    ref = binding["ref"]
    if ref not in item["refs"] or "row" not in sources[ref]:
        raise ValueError(f"{item['id']}: cite the selected relation row")
    columns = binding["columns"]
    if not {"from", "to"} <= columns.keys() <= {"from", "to", "kind", "label", "condition"}:
        raise ValueError(f"{item['id']}: bind both endpoints and optionally kind, label or condition")
    for field, column in columns.items():
        if item[field] != sources[ref]["row"][column]:
            raise ValueError(f"{item['id']}: {field} differs from {ref}.{column}")
    return "matched source row"


def check_terms(edge, sources, records):
    anchors = edge["evidence_terms"]
    ref = anchors["ref"]
    if ref not in edge["refs"] or not sources[ref].get("excerpt"):
        raise ValueError(f"{edge['id']}: select located text or a PDF quotation for evidence_terms")
    terms = {k: v for k, v in anchors.items() if k != "ref"}
    if not terms or not terms.keys() <= {"from", "to", "label"}:
        raise ValueError(f"{edge['id']}: bind terms to from, to, or label")
    visible = {"from": " ".join(records[edge["from"]]["resolved_lines"]),
               "to": " ".join(records[edge["to"]]["resolved_lines"]), "label": edge.get("label", "")}
    for field, words in terms.items():
        if not isinstance(words, list) or not words or not all(isinstance(w,str) for w in words):
            raise ValueError(f"{edge['id']}: provide a nonempty term list for {field}")
        for word in words:
            if not has_term(sources[ref]["excerpt"], word) or not has_term(visible[field], word):
                raise ValueError(f"{edge['id']}: {field} term {word!r} must occur in its visible label and cited excerpt")
    return {"ref": ref, "matched_fields": terms}
