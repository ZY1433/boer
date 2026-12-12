"""Look up a plotted record in either direction and audit source corrections."""
import argparse
import json
from pathlib import Path
import re
from xml.sax.saxutils import quoteattr

from bundle import digest, verify_bundle


def lookup(ledger, *, gid=None, source=None, sheet=None, row=None, field=None):
    matches = []
    for i, panel in enumerate(ledger, 1):
        if source is not None and source != panel["source"] or sheet is not None and sheet != panel["sheet"]:
            continue
        if field is not None and field not in panel["fields"].values():
            continue
        for mark in panel["marks"] + panel["gaps"]:
            if gid is not None and gid != mark.get("id") or row is not None and row != mark["row"]:
                continue
            matches.append(dict(panel=i, id=mark.get("id"), row=mark["row"], raw=mark["raw"],
                                source=panel["source"], sheet=panel["sheet"], fields=panel["fields"],
                                sha256=panel["sha256"], omission=mark.get("omission")))
    return matches


def attributes(panel, mark):
    attrs = {"data-source": panel["source"], "data-record": str(mark["row"]),
             "data-sheet": panel["sheet"] or "", "data-source-sha256": panel["sha256"],
             "data-fields": json.dumps(panel["fields"], separators=(",", ":"), ensure_ascii=False)}
    for entry in panel.get("svg_series", []):
        if entry["name"] == mark["series"] and "handle_id" in entry:
            attrs.update({"data-series": entry["name"], "data-key": entry["handle_id"],
                          "data-kind": panel["kind"], "data-key-text": entry["text_id"]})
            if "line_id" in entry:
                attrs["data-line"] = entry["line_id"]
            break
    return attrs


def bind_svg(path, ledger):
    # Only Matplotlib's own generated group identifiers are rewritten. Keep the rest byte-stable.
    links = {m["id"]: attributes(p, m) for p in ledger for m in p["marks"]}

    def attach(match):
        attrs = links.pop(match[1])
        return match[0] + "".join(f" {k}={quoteattr(v)}" for k, v in attrs.items())

    svg = path.read_bytes().decode("utf-8")
    svg = re.sub(r'<g id="(p\d+-row\d+)"', attach, svg)
    if links:
        raise ValueError(f"SVG source link missing: {next(iter(links))}")
    path.write_bytes(svg.encode("utf-8"))


def check_links(groups, ledger):
    for panel in ledger:
        if not panel.get("svg_source_links"):  # pre-link exports retain their external row ledger
            continue
        for mark in panel["marks"]:
            node = groups.get(mark["id"])
            if node is None or any(node.get(k) != v for k, v in attributes(panel, mark).items()):
                raise ValueError(f"SVG source reference mismatch: {mark['id']}")


def compare_sources(old, new, before_root, after_root, changes, read_table):
    """Diff all nonempty records and all columns of each selected worksheet, including excluded rows."""
    if not isinstance(changes, list) or not changes:
        raise ValueError("Provide a nonempty list of source cell changes")
    allowed = {}
    for item in changes:
        key = (item["source"], item.get("sheet"), item["row"], item["field"])
        if key in allowed or not isinstance(item.get("evidence"), str) or not item["evidence"].strip():
            raise ValueError(f"Duplicate correction or missing evidence: {key}")
        allowed[key] = item["before"], item["after"]
    seen, changed, touched = set(), set(), set()
    for a, b in zip(old, new, strict=True):
        name, sheet = a["source"], a["sheet"]
        if (name, sheet, a["fields"]) != (b["source"], b["sheet"], b["fields"]):
            raise ValueError("Correction changed source, worksheet or columns")
        if (name, sheet) in seen:
            continue
        seen.add((name, sheet))
        tables = []
        for root, panel in ((before_root, a), (after_root, b)):
            path = (root / name).resolve()
            path.relative_to(root.resolve())
            if digest(path) != panel["sha256"]:
                raise ValueError(f"Wrong source version for {name}")
            tables.append(dict(read_table(path, sheet)[1]))
        original, revised = tables
        if original.keys() != revised.keys():
            raise ValueError(f"{name}: record insertion or deletion requires remapping")
        for row, data in original.items():
            if list(data) != list(revised[row]):
                raise ValueError(f"{name}: column names or order changed")
            for field, before in data.items():
                after = revised[row][field]
                if before == after and type(before) is type(after):
                    continue
                key = (name, sheet, row, field)
                if key not in allowed or allowed[key] != (before, after):
                    raise ValueError(f"Unexpected change in {name}, record {row}, field {field}: {before!r} -> {after!r}")
                changed.add(key)
    if changed != allowed.keys():
        raise ValueError(f"Requested corrections not found in source: {set(allowed) - changed}")
    old_marks, new_marks = lookup(old), lookup(new)
    if len(old_marks) != len(new_marks):
        raise ValueError("Revision changed the selected records")
    affected = []
    for a, b in zip(old_marks, new_marks):
        if (a["panel"], a["id"], a["row"]) != (b["panel"], b["id"], b["row"]):
            raise ValueError("Revision changed mark identities or missingness")
        for role, value in a["raw"].items():
            if value == b["raw"][role] and type(value) is type(b["raw"][role]):
                continue
            key = (a["source"], a["sheet"], a["row"], a["fields"][role])
            if key not in changed or not a["id"]:
                raise ValueError(f"Unverified change at {key}")
            touched.add(key)
            affected.append(a["id"])
    if touched != changed:
        raise ValueError("A correction does not affect any plotted record")
    return dict(changes=changes, affected_marks=sorted(set(affected)),
                unchanged_marks=sum(len(p["marks"]) for p in old)-len(set(affected)),
                previous_source_hashes=[p["sha256"] for p in old], source_hashes=[p["sha256"] for p in new])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--id", dest="gid")
    parser.add_argument("--source")
    parser.add_argument("--row", type=int)
    parser.add_argument("--sheet")
    parser.add_argument("--field")
    args = vars(parser.parse_args())
    folder = args.pop("bundle")
    if not args["gid"] and args["row"] is None and not args["field"]:
        parser.error("Choose --id, --row or --field")
    verify_bundle(folder, ["figure.svg", "mapping.json"])
    results = lookup(json.loads((folder/"mapping.json").read_text(encoding="utf-8")), **args)
    print(json.dumps(results, ensure_ascii=False, indent=2))
    raise SystemExit(0 if results else 1)
