"""Editable, sentence-aligned batch drafts for the translation ledger."""
import re


FORMAT = "literature-translation-draft/1"
# Split protected text, so punctuation inside formulas and references is opaque.
BOUNDARY = re.compile(r"""[。！？!?]+[”’"']*|\.(?:[”’"']*)(?=\s|$)""")
ABBREVIATION = re.compile(r"(?:\b(?:figs?|eqs?|refs?|dr|prof|vs|e\.g|i\.e|et al)|\b[A-Z])\.$", re.I)


def sentences(text):
    parts, start = [], 0
    for match in BOUNDARY.finditer(text):
        stop = match.end()
        if match.group().startswith(".") and ABBREVIATION.search(text[:stop].rstrip('”’"\'')):
            continue
        parts.append(text[start:stop].strip())
        start = stop
    if text[start:].strip():
        parts.append(text[start:].strip())
    return [part for part in parts if part]


def template(batch, fingerprint):
    rows = []
    for segment in batch:
        rows.append({
            "id": segment["id"], "source_hash": segment["source_hash"],
            "location": segment["location"],
            "locks": {m["token"]: [m["source"], m["target"]] for m in segment["protection"]},
            "sentences": [{"source": part, "target": ""} for part in sentences(segment["protected_source"])],
            "basis": "", "reviewed_all": False, "uncertainty": [],
        })
    return {"format": FORMAT, "fingerprint": fingerprint, "translations": rows}


class IncompleteDraft(ValueError):
    """Source-aligned progress from an unfinished or damaged draft."""

    def __init__(self, progress):
        self.progress = progress
        saved = sum(s["target_quote"] is not None for s in progress)
        problems = [s["error"] for s in progress if "error" in s]
        super().__init__("; ".join([f"draft_incomplete:{saved}/{len(progress)} sentences saved", *problems]))


def expand(row, segment, restore, quotes_cover, review_keys, invariant_signature):
    """Expand actual agent translations, deriving both quotations from one entry."""
    pairs = row.get("sentences")
    if not isinstance(pairs, list) or not pairs or not all(
        isinstance(p, dict) and isinstance(p.get("source"), str) and isinstance(p.get("target"), str) for p in pairs
    ):
        raise ValueError("draft_sentences_malformed")
    if not quotes_cover(segment["protected_source"], [p["source"] for p in pairs]):
        raise ValueError("draft_source_coverage_mismatch")
    progress = []
    for index, pair in enumerate(pairs, 1):
        marks = [m for m in segment["protection"] if m["token"] in pair["source"]]
        source = restore(pair["source"], [{**m, "target": m["source"]} for m in marks])
        entry = {"index": index, "source_quote": source, "target_quote": None, "status": "untranslated"}
        if pair["target"].strip():
            try:
                target = restore(pair["target"].strip(), marks)
                if invariant_signature(restore(pair["source"], marks)) != invariant_signature(target):
                    raise ValueError("sentence_invariant_mismatch")
            except ValueError as exc:
                entry.update(status="needs_repair", error=f"draft_sentence_{index}: {exc}")
            else:
                entry.update(status="draft", target_quote=target)
        progress.append(entry)
    if not quotes_cover(segment["source"], [s["source_quote"] for s in progress]):
        raise ValueError("draft_source_coverage_mismatch")
    if any(s["target_quote"] is None for s in progress):
        raise IncompleteDraft(progress)
    alignment = [{"source_quote": s["source_quote"], "target_quote": s["target_quote"]} for s in progress]
    # This opt-in is a human/agent attestation after reviewing all listed dimensions.
    review = row.get("review", {})
    if row.get("reviewed_all") is True and "review" not in row:
        review = dict.fromkeys(review_keys, "verified")
    return {**row, "target": " ".join(p["target"].strip() for p in pairs), "review": review,
            "sentence_alignment": alignment}
