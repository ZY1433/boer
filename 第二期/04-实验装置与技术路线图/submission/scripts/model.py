"""Validate source-linked equipment, ports and process dependencies before layout."""
import csv
import math
import re
from collections import Counter, defaultdict
from graphlib import CycleError, TopologicalSorter
from itertools import combinations, pairwise

from quantities import audit_label
from routing import node_ports, route
from sources import digest, input_path, source_ids

STYLES = {
    "material": ("#12665f", "", "Material"),
    "gas": ("#215988", "12 3", "Gas"),
    "liquid": ("#146753", "", "Liquid"),
    "solid": ("#69508b", "8 2 2 2", "Solid"),
    "energy": ("#ad5019", "8 4", "Energy"),
    "signal": ("#67438b", "2 4", "Signal"),
    "sequence": ("#34495e", "", "Sequence"),
    "return": ("#9d5426", "9 3 2 3", "Return"),
    "assembly": ("#4a555d", "4 3", "Assembly"),
}
SHAPES = {"vessel", "filter", "pump", "sensor", "valve", "mixer", "exchanger",
          "step", "decision", "unit", "milestone"}


def table_check(spec, root):
    """Compare with an independently supplied, optionally scoped, source table."""
    if "connection_table" not in spec:
        return {"status": "no independent table; inspect source direction visually"}
    cfg = spec["connection_table"]
    path = input_path(root, cfg["file"])
    fields = cfg["columns"]
    required = ("from", "to", "kind")
    if not set(required) <= fields.keys() or set(fields) - {*required, "label", "id"}:
        raise ValueError("columns must map from, to, kind; id and label are optional")
    by_connection = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
        where = cfg.get("where", {})
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)):
            raise ValueError("ambiguous duplicate column in connection table")
        if not set(fields.values()).union(where) <= set(headers):
            raise ValueError("connection table is missing a mapped column")
        for row in reader:
            if all(row[k] == v for k,v in where.items()):
                signature = tuple(row[col] for col in fields.values())
                by_connection[signature].append((reader.line_num,row))
    expected = Counter({key:len(rows) for key,rows in by_connection.items()})
    actual = Counter(tuple(edge[k] for k in fields) for edge in spec["edges"])
    if expected != actual:
        raise ValueError(f"connection table differs: missing={dict(expected-actual)} extra={dict(actual-expected)}")
    # A correct set of edges can still carry citations accidentally swapped between edges.
    selectors = {ref:source["select"] for ref,source in spec["sources"].items()
                 if "select" in source and input_path(root,source["file"]) == path}
    bindings = {}
    for edge in spec["edges"]:
        candidates = by_connection[tuple(edge[k] for k in fields)]
        cited = [ref for ref in edge["refs"] if ref in selectors]
        supported = {}
        for ref in cited:
            column, value = selectors[ref]
            matches = [line for line,row in candidates if row.get(column) == value]
            if matches:
                supported[ref] = matches
        if cited and not supported:
            raise ValueError(f"{edge['id']}: cited row {cited} does not support this connection in {cfg['file']}")
        bindings[edge["id"]] = {"candidate_line_ends":[line for line,_ in candidates],
                                "matching_refs":supported}
    return {**cfg, "status":"matched", "rows":expected.total(), "sha256":digest(path), "bindings":bindings}


def analyze(spec, evidence, root):
    ids, nodes, ports, checks = set(), {}, {}, []
    graph = TopologicalSorter()
    for item in [*spec["nodes"], *spec["edges"]]:
        name = item["id"]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9-]*", name) or name in ids:
            raise ValueError(f"duplicate or invalid item id {name}")
        ids.add(name)
        refs = source_ids(item, evidence)
        for line in item.get("lines", []) + [item.get("label", "")]:
            audit_label(name, line, refs, evidence, checks)
    if not spec["nodes"]:
        raise ValueError("no supported entities")
    for n in spec["nodes"]:
        name = n["id"]
        x,y,w,h = n["box"]
        if not all(math.isfinite(v) for v in n["box"]) or min(w,h) <= 0:
            raise ValueError(f"invalid size at {name}")
        if n["shape"] not in SHAPES or not n.get("lines") or not all(n["lines"]):
            raise ValueError(f"missing node shape or label at {name}")
        nodes[name] = n["box"]
        ports.update(node_ports(n))
    for (a,(x,y,w,h)), (b,(xx,yy,ww,hh)) in combinations(nodes.items(),2):
        if x < xx+ww and xx < x+w and y < yy+hh and yy < y+h:
            raise ValueError(f"overlapping units {a} and {b}")
    independent = table_check(spec, root)
    routes, used = {}, []
    # Reserve manual routes first. Draw feedback after the main paths, regardless
    # of how rows were ordered in the source table.
    def routing_order(edge):
        return (edge.get("via") is None, edge["kind"] == "return", edge["id"])

    for e in sorted(spec["edges"], key=routing_order):
        key, kind = e["id"], e["kind"]
        if kind not in STYLES or e["from"] not in ports or e["to"] not in ports or e["from"] == e["to"]:
            raise ValueError(f"{key}: invalid flow type or endpoint")
        start, end = ports[e["from"]], ports[e["to"]]
        if kind != "assembly" and (start.role == "in" or end.role == "out"):
            raise ValueError(f"{key}: port direction conflicts with {e['from']} -> {e['to']}")
        if kind == "sequence":
            graph.add(end.node,start.node)
        path = route(start.envelope,start.side,end.envelope,end.side,list(nodes.values()),used,e.get("via"))
        path[0],path[-1] = start.surface,end.surface
        routes[key] = path
        used.extend(pairwise(path))
    try:
        tuple(graph.static_order())
    except CycleError as exc:
        raise ValueError("cyclic step precedence: check sequence vs explicit return") from exc
    return {edge["id"]:routes[edge["id"]] for edge in spec["edges"]}, checks, independent
