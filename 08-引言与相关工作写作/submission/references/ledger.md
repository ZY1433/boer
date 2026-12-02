# Internal ledger

The original case has no prescribed schema. After reading it, the host creates this intermediate object. Paths are absolute or relative to `--input-root`; extracted text may live under `--work`. No network retrieval is performed. Text is UTF-8 (BOM accepted).

Required top-level fields: case_id, title, language (zh/en), citation_style (numeric/author-year/source-key), sources, evidence, claims, groups, gaps, contributions, sections, uncertainty, changes. groups/gaps/contributions can be empty outside requested scope. Optional task_scope, presentation, edit, derivations and limitations are described below.

Records:

- sources: `{id, kind: "literature"|"own_work", path, title, authors: [names], year, venue, url?, required?}`. Metadata must come from sources. Optional binary extraction fields: extracted_path, extraction_method, original_sha256, extraction_verified. Set verified only after inspecting original pages. The checker verifies original hash and extracted quotes, not extraction fidelity.
- evidence: `{id, source_id, quote, locator, start_line?, end_line?}`. Exact fragment; locator always required, optional line range is one-based inclusive. Include original PDF page/table when extracted. Whitespace only is normalized. Keep uncertain OCR in uncertainty.
- claims: `{id, text, kind: "fact"|"author_judgment", evidence_ids: [ids], review: {verdict: "supported"|"uncertain"|"unsupported", reason}}`. Both kinds require evidence. Each sentence/short paragraph has one coherent evidence scope. The helper never makes semantic judgments on the host's behalf.
- groups: `{name, basis, source_ids, comparison}`. Comparison records same dimensions and evidence IDs.
- gaps: `{claim_id, premise_claim_ids, reasoning}`. Premises must be different supported claims, traceable to literature evidence.
- contributions: `{claim_id, own_evidence_ids, scope}`. Own evidence must be bound to that claim and reference own_work sources.
- sections: `{key, title, claim_ids}` using only requested internal elements background, related_work, gap, contributions. Default is all four. These do not dictate visible headings.
- uncertainty: array of concrete unresolved items. changes: array of `{location, reason}`.

Do not embed citation markers in claim text; renderer attaches them from evidence. Required sources must be used. Source excerpts and hashes are exported for review. Numbers must occur in their own evidence or pass the structured derivation below. This lexical check cannot decide numerical meaning.

## Scope and presentation

Only related work:

```json
"task_scope": {"required_sections": ["related_work"], "instruction_quote": "只改写相关工作。"}
```

The quotation must occur in actual task.md passed to prepare. Keep only requested sections and claims; unrelated headings are not added. A contributions-only task need not invent a literature library. Full work defaults to four internal elements. Honor the whole task, not a cherry-picked quotation.

A complete introduction in exactly two untitled paragraphs:

```json
"presentation": {
  "include_title": false, "headings": false, "bibliography": "sidecar",
  "paragraphs": [["C1", "C2"], ["C3", "C4"]],
  "citation_labels": {"S1": "[@L1]", "S2": "[@L2]", "OWN": "[@Study]"}
}
```

Every used claim appears once in paragraphs. Sidecar bibliography remains in references.md, preserving the requested paragraph count. Citation labels map actual source IDs; omitted labels use citation_style defaults. For local edits use supplied labels or stable source-key/author-year marks, avoiding automatic-number conflicts with surrounding text.

## Byte-preserving local edits

```json
"edit": {"source_path": "draft.md", "original_sha256": "SHA256_OF_ORIGINAL_BYTES", "start_byte": 100, "end_byte": 250}
```

Offsets are zero-based UTF-8 bytes, end exclusive, not characters/UTF-16. Locate the user's exact selected text and calculate encoded prefix lengths. The range must lie within the file at character boundaries. Set task_scope and suitable presentation (usually no titles/headings, sidecar references). build replaces only this interval, retaining prefix and suffix byte-for-byte, including CRLF/whitespace. finalize checks protected bytes even if manuscript review hash is updated. Changing the allowed range requires task authorization.

## Recomputable differences

Only subtract with exactly two operands is supported. Each operand references evidence already bound to that claim. context_quote must occur in the evidence quote; text must be an explicit quantity inside that context. Supported units: percent (%/％), percentage_points (个百分点/percentage points), ms (ms/毫秒), s (s/秒), count (个/次), score (分/points). Units must match. Percent subtraction yields percentage_points; other differences preserve units. Decimal subtraction is deterministic; no eval or formula execution.

```json
"derivations": [{
  "id": "D1", "claim_id": "C4", "operation": "subtract",
  "operands": [
    {"evidence_id": "E6", "text": "12%", "unit": "percent", "context_quote": "固定阈值误报率为12%"},
    {"evidence_id": "E6", "text": "8%", "unit": "percent", "context_quote": "校准方法为8%"}
  ],
  "result": {"text": "4个百分点", "unit": "percentage_points"},
  "interpretation": "绝对下降，由报告值计算，不是新增实验观测。"
}]
```

The result text with unit must appear in C4. Wrong operands/results/operations/units fail. audit.json records computed values and evidence IDs. Arithmetic cannot establish scientific comparability; review the settings and denominators. Do not create fake source files to pass numeric checks.

## Study limits versus unmet tasks

uncertainty remains blocking. For supported study boundaries already visible in the requested manuscript and not themselves unmet requirements:

```json
"limitations": [{"claim_id": "C4", "evidence_ids": ["E7"], "disclosed_text": "跨传感器迁移效果尚未评估", "reason": "Task requires an accurate summary, not a transfer experiment; this boundary is disclosed."}]
```

The claim must be used, evidence must exist and be bound to it, and disclosed_text must occur verbatim in the claim. Such limits are nonblocking. Missing required evidence or sections still fail ordinary checks. Do not hide absent mandatory experiments or source access in limitations.

build returns 0 for a clean mechanical audit, 2 for warnings/errors; useful partial artifacts are still saved. A clean audit does not establish scientific correctness or quality gains. Unknown target-language formatting rules require host review.
