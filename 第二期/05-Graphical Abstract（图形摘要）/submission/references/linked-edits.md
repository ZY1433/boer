# Revising a chart in its original SVG

Use `run.py make edit`. Read the original source, the revised data and the exact change request. Keep the plotting scale if the work order says to preserve it. A smaller result can reverse the conclusion even if the two bars look almost identical.

Below is a synthetic plan fragment. Adapt the IDs and field names to the real inputs. Map `old` and `new` to distinct data rows for the two groups being compared and `request` to the edit instructions. Use the supplied starter's live text. The plan checks both the swatch color and its category name, protects unrelated content, and computes a new sentence from the revised rows.

```json
{
  "bar_updates": [
    {"id":"new-bar","label_id":"new-value","before":"20 mm","source":"new","column":"value","unit_column":"unit","axis":"x","domain":[0,50],"range":[40,540]}
  ],
  "changes": [
    {"id":"new-name","field":"#text","before":"Model A","after":{"source":"new","column":"group"},"refs":["new"]},
    {"id":"new-bar","field":"fill","before":"#237380","after":"#754399","refs":["request"]},
    {"id":"new-key","field":"fill","before":"#237380","after":"#754399","refs":["request"]},
    {"id":"finding","field":"#text","before":"Distance was lower for Control than for Model A.","after":"@comparison","refs":["old","new"]}
  ],
  "edit_checks": {
    "keep":["title","method","control","scope"],
    "legend":[{"label":"new-name","swatch":"new-key","marks":["new-bar"],"source":"new","column":"group"}],
    "conclusion":{
      "id":"finding","direction":"lower","gap":true,
      "chart":{"kind":"measurement","rows":["old","new"],"columns":{"label":"group","measure":"metric","condition":"test","value":"value","unit":"unit"}}
    }
  }
}
```

- `keep` compares each named subtree, position and parent attributes against the starter. Select unchanged, self-contained groups. Recheck external images, referenced styles and the final render visually.
- Each legend entry uses a unique text ID, a swatch and one or more mark IDs. Only explicit six-digit hex colors on plain elements are supported. Use `field` for the marks and `swatch_field` for the key if either uses stroke instead of fill. Check line patterns, gradients, contrast and grayscale readability separately.
- `conclusion` is for the exact two-row sentence generated from the chart. Use one text element with its own ID. Keep applicability, uncertainty and limitations in separate text. `@comparison` requires both source rows in the operation's refs. With --audit-map, include those rows under the same keys. The checker recomputes the sentence and gap from the independent mapping. For complex interpretation author the text yourself, omit this binding and compare the claim against the original evidence.
- Only declared checks run. The evidence map records protected hashes, measured legend colors and comparison operands in `record.edit_checks`. Verify that every modified scientific mark appears in the change record before finalizing.
