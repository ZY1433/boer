# From a table to the page or the original chart

Use the normal [commands and case field map](interface.md). The fragments below use synthetic engineering data. Replace them with the actual column names, evidence and scope. Never infer a target or a safety threshold from the highest plotted number.

## Compare two measures on one page

Use `make abstract` for 2–5 labeled settings with two independent units or scales on a wide sheet. Select a condition and two measure names from a long CSV or TSV. Each (condition, measure, label) must occur once and both sets of labels must match. No row IDs or SVG coordinates are needed.

For a minimal exercise, save this table as `readings.csv`.

```csv
label,condition,measure,unit,value,low,high,interval
Belt,Bench,Speed,m/s,3,2,4,min-max
Chain,Bench,Speed,m/s,4,3,5,min-max
Direct,Bench,Speed,m/s,5,4,6,min-max
Direct,Bench,Power,W,7,6,9,min-max
Chain,Bench,Power,W,7,6,8,min-max
Belt,Bench,Power,W,5,4,6,min-max
```

Save the criterion as `limits.csv`.

```csv
measure,unit,cap
Power,W,8
```

Save `notes.txt` with one statement per line.

```text
Which drive has the highest median speed within the power cap?
Test each drive at the same load.
Record speed and power.
Values are medians and ranges across trials. The power cap applies to every trial.
Only these drives and this bench load were compared.
```

Use the actual case identifier. This plan is for the synthetic files above.

```json
{
  "case_id":"bench", "size_mm":[180,105], "min_font_pt":8, "language":"en",
  "sources":{
    "q":{"file":"notes.txt","lines":[1,1]},
    "test":{"file":"notes.txt","lines":[2,3]},
    "stats":{"file":"notes.txt","lines":[4,4]},
    "scope":{"file":"notes.txt","lines":[5,5]},
    "cap":{"file":"limits.csv","select":{"measure":"Power","unit":"W"}}
  },
  "question":{"text":"Which drive has the highest median speed within the power cap?","refs":["q"]},
  "method":[
    {"text":"Test each drive at the same load.","refs":["test"]},
    {"text":"Record speed and power.","refs":["test"]}
  ],
  "result":{"pair":{
    "file":"readings.csv","condition":"Bench","metrics":["Speed","Power"],
    "statistic":"median","refs":["stats"],"objective":"higher",
    "limit":{"source":"cap","column":"cap","stat":"high","op":"<="}
  }},
  "conclusion":{"scope":{"text":"Only these drives and this bench load were compared.","refs":["scope"]}}
}
```

The expected choice is Chain. The faster Direct drive reached 9 W in at least one trial. The objective applies to the first metric's reported value. The optional limit tests the second metric's `low`, `high` or `value` with `<`, `<=`, `>` or `>=`. Omit the limit if the question asks for the overall highest or lowest value. Choose `objective` as `higher` or `lower`. For a descriptive trade-off without a ranking question, use a custom narrative instead of assigning an objective.

- Required headers are `label, condition, measure, unit, value`. To use different headers, add e.g. `"columns":{"label":"Mode","measure":"Metric"}` inside `pair`. Limit rows use `measure` and `unit` by default. Override them with `measure_column` and `unit_column` inside `limit`.
- Preserve any supplied `low, high, interval` together. Use one common statistic (`median`, `mean` or `value`) and interval convention. Check the cited passage yourself. Confidence limits do not describe the worst observed run. Never turn an omitted or rounded endpoint into proof of eligibility. Resolve borderline cases against the original precision.
- The software ranks the supplied summaries without fitting a model. It records row numbers, hashes and the decision in the source map and checks the serialized SVG against the table. Review the meaning of the units, sample comparability, declared directions, caption and scope. For lengthy labels, incompatible intervals, more groups or narrow artboards, use a custom layout with the same evidence. Preserve all required data.

## Locate a bar without IDs or coordinates

Use `make edit` when the requested change affects only a horizontal rectangular bar and its numeric label. The following fragment assumes a supplied original with a panel headed `Power (W)`, a labeled row `Direct`, a value such as `7 W`, plain numeric axis ticks including zero, and the exact caption shown here.

```json
{
  "case_id":"bench","original":"original.svg","min_font_pt":8,
  "sources":{"fixed":{"file":"readings.csv","select":{"condition":"Bench","measure":"Power","label":"Direct"}}},
  "match_bars":[{"source":"fixed","column":"high","context":"Maximum across trials","before":"7 W"}]
}
```

The selector matches all fields literally. Supply the requested column. `before` and `context` are optional additional guards. Specify `panel` for a different exact heading containing the metric. Override `label_column`, `measure_column` or `unit_column` if needed. Ensure the statistic and condition are consistent with that panel.

The locator uses the heading's enclosing group, left-side row label, same-baseline number with unit and one row of at least two linear ticks. It solves for the original rectangle and checks the old length before resizing. It accepts nested translations, scaling and axis-aligned matrices with a positive horizontal scale. It records the actual paths and ticks. Restoring the changed fields must recover the full original canonical XML.

Use a fresh isolated revision without `changes`, `bar_updates` or `--audit-map`. Keep the original master. Review both renders at full size. For missing anchors, duplicate labels, unsupported transforms, CSS stylesheets, images requiring repackaging, clipped or hidden marks, signed or stacked bars and dependent changes, switch to [explicit edits](linked-edits.md) or the native editor. Never guess a scale, choose a duplicate by order or redraw unaffected panels.
