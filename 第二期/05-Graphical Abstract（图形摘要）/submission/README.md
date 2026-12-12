# Evidence-linked graphical abstracts

Make a one-page scientific figure or revise an existing SVG. The workflow keeps source locations, numerical marks, editable text, print files and review status together.

[Agent instructions](SKILL.md) · [Plan and result formats](references/interface.md) · [Synthetic example](examples/abstract.json)

For paired measures, a sourced selection limit or an SVG with unnumbered bars, see [From a table to the page or the original chart](references/table-and-master.md). These options use the same dependencies.

## Run the example

Use Python 3.10 or newer. From this directory, with uv installed, run

```sh
uv run --no-project --with lxml --with pillow --with pymupdf --with jsonschema python -B scripts/self_test.py ../ga-demo
```

If the dependencies are already installed, run `python -B scripts/self_test.py ../ga-demo`. Choose a new destination outside this directory. The script works offline with an existing environment. It copies the example, writes two editable figures and exports each to a single-page PDF and a 300 dpi PNG. It leaves the demonstration in draft status so the examples cannot be mistaken for a reviewed case.

Open `../ga-demo/output/initial/print/figure.png` and `../ga-demo/output/corrected/print/figure.png`. The synthetic correction changes only the Matte denominator. Its rate falls from 24/30 (80%) to 24/60 (40%), so its bar halves and the ordering relative to Gloss (60%) reverses. A third, deliberately damaged copy keeps the new label but restores the old length. The self-test requires the geometry check to flag it. See `../ga-demo/self-test.json` for the observed measurements and failure diagnostic.

## Use a new work order

1. Inspect its contract and source files with `python -B scripts/read_case.py /input/case.json --find Results --find Table`. Identify the exact comparison, panel, unit, scope, and permitted changes.
2. Choose **abstract** for a narrative with a chart or relationships, **build** for a custom diagram, or **edit** to retain the original SVG. See the [interface](references/interface.md) for PDF selection, narrow print layouts, intervals and two-group comparisons. [Linked edits](references/linked-edits.md) covers synchronized bars, claims, legend checks and protected layers.
3. Use `scripts/run.py make` with an actual plan and case field map. Each new revision gets an independent directory. Preserve the original inputs for later verification.
4. Read the figure at final size. Compare claims to source passages, inspect the actual PDF, and verify the edits in context. Use `scripts/run.py finalize` on the reviewed result. Keep incomplete results and describe unresolved evidence when necessary.

The script validates measured values and supported linear geometry. Visual interpretation, scientific comparability, ambiguous headers, OCR and claims of causation still require review. Keep the original file and use native tools for non-SVG artwork or complex transformed marks. The example measures behavior on synthetic input only.
