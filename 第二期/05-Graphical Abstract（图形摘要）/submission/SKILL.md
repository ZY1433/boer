---
name: evidence-graphical-abstract
description: Create or revise a single-page scientific graphical abstract from a paper, source tables and an editable figure. Connect the research question, method, key result and bounded interpretation with traceable visual elements and verified SVG, PDF and PNG deliverables.
---

# Evidence-linked graphical abstracts

**Read the work order first.** Work offline. Read task.md, /input/case.json and the actual source files. Record the case_id, required output_contract fields, print dimensions, minimum type size, language, formats and requested edits. In Harbor use /app/work for drafts and /app/output for the deliverables. Locate scripts relative to this SKILL.md.

```sh
S=/skills/weekly-skill
python -B "$S/scripts/read_case.py" /input/case.json --find Results --find Table --find Figure
```

## Choose the evidence and the page

Inspect the original panels, captions and printed headers. Write one sentence answering the research question before drawing. State the actual comparison, the measured quantity and direction, and where the finding applies. Give each claim, mark and edge its own source row, page and passage, or panel and region. Check denominator definitions, units, uncertainty and the distinction between association and causation. Identify which source governs conflicting values and record both locations in uncertainty. Verify OCR against the rendered page.

Choose a route from the [interface](references/interface.md). Save a usable draft early.

Two shortcuts avoid a hand-built map when the materials support them. Use the [table and original-figure guide](references/table-and-master.md) only for these routes.

- **Two measures on the same groups.** For 2–5 settings use `abstract` with `result.pair`. Choose the primary metric from the question and any eligibility limit from the source. Check whether the limit applies to an estimate or to an endpoint. The script joins by condition and label, draws separate scales and computes the finding, including ties and no qualifying group. Keep all required groups visible.
- **Unnumbered bars in a supplied SVG.** For an isolated horizontal bar correction try `edit` with `match_bars` and an exact table selector. The visible title, row label, printed ticks and old value must agree. A failure identifies where manual review is needed. If the change affects the conclusion, legend or related panels, handle those dependencies together via the linked edit route below.

- **Edit a supplied master.** Use `edit` on the original SVG. List objects to change and to preserve. Use `bar_updates` for a revised scalar and its linear bar. Use [edit_checks](references/linked-edits.md) to protect named groups, pair each color key with its data label and marks, and recompute a comparison sentence. For other linear bars supply --audit-map with source rows and the original axis. Keep both versions and the change log. Edit native non-SVG artwork in its original format, retain the source and render real previews. Identify any flattened content.
- **Make a one-page comparison.** Use `abstract` with a question, method, result and scoped conclusion. Use actual data rows or the [PDF table selector](references/interface.md). For a mechanism beside a chart use method.relations and result.chart. Trace arrows from provider to recipient. A shared recipient must denote the same entity. Use direct labels, one common scale and the paper's interval type and limits where supplied. For a two-row finding use conclusion.compare = two_groups. Set direction to lower or higher to match the question. Set gap to true only if subtraction is meaningful. Keep scope in a separate text/refs item.
- **Show spatial or branching relationships.** Use `build` or native editable artwork for explicit compartments, topology, matched crops and scale bars. Preserve the spatial context and clinical or experimental qualifiers actually requested. Use descriptive group names, real text, and distinguish reading order from scientific direction. Keep a source and version map for custom geometry.

## Render and review

Start from the [example plan](examples/abstract.json) and [field map](examples/fields.json), replacing the example keys with the actual contract. Use a fresh revision directory. Substitute the chosen mode and requested DPI.

```sh
python -B "$S/scripts/run.py" make abstract /input/case.json /app/work/plan.json /input /app/work/fields.json /app/output --revision v1 --dpi 300
```

1. At thumbnail size, identify the question, approach, main comparison and conclusion in order. Keep the population, condition and limits visible. Shorten wording before reducing type. Preserve the work order's dimensions, denominators, signs, scales, group names and uncertainty.
2. Open the PNG at full resolution and inspect the actual PDF. Check type_check, font faces, page size, units, clipping, legend contrast in grayscale and arrow endpoints. Check marks against the original table. For edits compare both renders and verify untouched objects. Re-render after every change.
3. State the actual review and unresolved issues in the case result or a linked record. Save the reviewed candidate in /app/work. On failure keep usable artifacts, a partial or failed status, the exact problem and any missing evidence.

```sh
python -B "$S/scripts/run.py" finalize /input/case.json /app/work/reviewed-result.json /app/output/v1/run.json
```

Preserve the real case_id and all required fields in /app/output/result.json. If paths are prescribed, put the verified files there and validate those exact paths with scripts/check_result.py. Budget for review within 64 model requests and 900 seconds.

**Local example only.** From this directory run `python -B scripts/run.py make abstract examples/case.json examples/abstract.json examples examples/fields.json ../ga-first`. Synthetic Gloss 18/30 and Matte 24/30 produce a layered SVG, PDF, PNG, evidence map and partial result. [Installation and self-test](README.md) · [Input data](examples/inspection.csv)
