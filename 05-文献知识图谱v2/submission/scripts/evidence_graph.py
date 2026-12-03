#!/usr/bin/env python3
"""Offline mechanics only. Semantic extraction and review belong to the host Agent."""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

VERSION = "1.0"
NODE_TYPES = {"researcher", "material", "method", "task", "metric", "conclusion", "dataset", "condition"}
ATTRIBUTIONS = {"direct", "reported", "hypothesis"}
POLARITIES = {"affirmed", "negated", "uncertain"}


class Invalid(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Invalid(message)


def string(value, label):
    require(isinstance(value, str) and bool(value.strip()), f"{label}: nonempty string required")
    return value


def object_value(value, label):
    require(isinstance(value, dict), f"{label}: object required")
    return value


def read_json(path):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, f"duplicate JSON key: {key}")
            result[key] = value
        return result
    def finite_float(text):
        value = float(text)
        require(math.isfinite(value), "JSON number exceeds finite numeric range")
        return value

    def invalid_constant(text):
        raise Invalid(f"non-JSON numeric constant: {text}")

    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=pairs,
                      parse_float=finite_float, parse_constant=invalid_constant)


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Never leave a half-written result if encoding or serialization fails.
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False, suffix=".tmp") as handle:
        temporary = Path(handle.name)
        handle.write(text)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_path(root, relative):
    string(relative, "source.path")
    require(not Path(relative).is_absolute(), "source.path must be relative to source root")
    root = Path(root).resolve()
    path = (root / relative).resolve()
    require(path.is_relative_to(root), f"source escapes root: {relative}")
    require(path.is_file(), f"missing material: {relative}")
    return path


def pointer_value(value, pointer):
    require(isinstance(pointer, str) and (pointer == "" or pointer.startswith("/")), "invalid JSON Pointer")
    if pointer:
        for token in pointer[1:].split("/"):
            require(re.search(r"~(?![01])", token) is None, f"invalid JSON Pointer escape: {pointer}")
            token = token.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                require(re.fullmatch(r"0|[1-9][0-9]*", token) is not None,
                        f"invalid JSON Pointer array index: {pointer}")
                # Compare digit length before int conversion, including arbitrarily large tokens.
                require(len(token) <= len(str(len(value))), f"JSON Pointer index out of range: {pointer}")
                index = int(token)
                require(index < len(value), f"JSON Pointer index out of range: {pointer}")
                value = value[index]
            else:
                require(isinstance(value, dict), f"JSON Pointer cannot traverse a scalar: {pointer}")
                require(token in value, f"JSON Pointer field is missing: {pointer}")
                value = value[token]
    require(isinstance(value, str), f"JSON Pointer must select a text string: {pointer}")
    return value


def validate_paper_sources(sources, resolved_paths=None):
    """One paper cannot become independent evidence through file or source aliases."""
    owners = {}
    for sid, source in index_unique(sources, "source").items():
        path = string(source.get("path"), "source.path")
        sha = string(source.get("sha256"), "source.sha256")
        require(len(sha) == 64 and all(c in "0123456789abcdef" for c in sha), "invalid source SHA-256")
        identities = [("original file", resolved_paths[sid] if resolved_paths is not None else Path(path)),
                      ("source content", sha)]
        if source.get("doi"):
            doi = string(source["doi"], "source.doi").lower().strip()
            for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
                if doi.startswith(prefix):
                    doi = doi[len(prefix):].strip()
            identities.insert(0, ("DOI", doi))
        for kind, value in identities:
            key = (kind, value)
            require(key not in owners, f"same {kind} counted as multiple papers: {sid} and {owners.get(key)}")
            owners[key] = sid


def catalog(corpus, root):
    require(isinstance(corpus, dict), "corpus must be an object")
    string(corpus.get("case_id"), "case_id")
    sources, seen, resolved_paths = [], set(), {}
    require(isinstance(corpus.get("sources"), list), "corpus.sources must be an array")
    for source in corpus["sources"]:
        require(isinstance(source, dict), "source must be an object")
        sid = string(source.get("id"), "source.id")
        require(sid not in seen, f"duplicate source_id: {sid}")
        seen.add(sid)
        path = source_path(root, source.get("path"))
        resolved_paths[sid] = path
        raw = path.read_bytes()
        sha = digest(raw)
        if source.get("sha256"):
            require(source["sha256"] == sha, f"source hash mismatch: {sid}")
        require(isinstance(source.get("paragraphs"), list), f"{sid}: paragraphs array required")
        prepared = {k: copy.deepcopy(v) for k, v in source.items() if k != "paragraphs"}
        prepared["sha256"] = sha
        prepared["paragraphs"] = []
        pids = set()
        for paragraph in source["paragraphs"]:
            require(isinstance(paragraph, dict), f"{sid}: paragraph must be an object")
            pid = string(paragraph.get("id"), "paragraph.id")
            require(pid not in pids, f"duplicate paragraph: {sid}/{pid}")
            pids.add(pid)
            loc = paragraph.get("locator", {})
            require(isinstance(loc, dict), f"{sid}/{pid}: locator must be an object")
            modes = [key for key in ("pointer", "xml_id", "start") if key in loc]
            require(len(modes) == 1, f"{sid}/{pid}: one locator mode required")
            if "pointer" in loc:
                text = pointer_value(read_json(path), loc["pointer"])
            elif "xml_id" in loc:
                string(loc["xml_id"], "locator.xml_id")
                # ElementTree does not fetch external entities. Reject DTD declarations explicitly.
                require(b"<!DOCTYPE" not in raw.upper(), "XML DTD is unsupported; use text/JSON anchors")
                found = [node for node in ET.fromstring(raw).iter()
                         if node.get("id", node.get("{http://www.w3.org/XML/1998/namespace}id")) == loc["xml_id"]]
                require(len(found) == 1, f"{sid}/{pid}: XML id must be unique")
                text = "".join(found[0].itertext())
            else:
                original = raw.decode("utf-8-sig")
                start, end = loc.get("start"), loc.get("end")
                require(type(start) is int and type(end) is int and 0 <= start < end <= len(original),
                        f"{sid}/{pid}: invalid Unicode character range")
                text = original[start:end]
            string(text, f"paragraph {sid}/{pid}")
            prepared["paragraphs"].append({"id": pid, "locator": copy.deepcopy(loc), "text": text})
        sources.append(prepared)
    validate_paper_sources(sources, resolved_paths)
    return {"case_id": corpus["case_id"], "sources": sources}


def index_unique(records, kind):
    require(isinstance(records, list), f"{kind}: array required")
    result = {}
    for record in records:
        require(isinstance(record, dict), f"{kind}: object required")
        identifier = string(record.get("id"), f"{kind}.id")
        require(identifier not in result, f"duplicate {kind} id: {identifier}")
        result[identifier] = record
    return result


def grounded(evidences, paragraphs, label, mention=False):
    require(isinstance(evidences, list) and evidences, f"{label}: evidence required")
    result = []
    for evidence in evidences:
        require(isinstance(evidence, dict), f"{label}: evidence must be an object")
        key = (evidence.get("source_id"), evidence.get("paragraph_id"))
        require(key in paragraphs, f"{label}: unknown source/paragraph {key}")
        paragraph, sha = paragraphs[key]
        text = paragraph["text"]
        quote = string(evidence.get("quote"), f"{label}.quote")
        require(len(quote) <= 1200, f"{label}: quote too long; choose a short continuous span")
        start = evidence.get("start")
        if start is None:
            start = text.find(quote)
            require(start >= 0, f"{label}: quote absent from {key}")
            require(text.find(quote, start + 1) < 0, f"{label}: repeated quote needs explicit start")
        require(type(start) is int and 0 <= start and text[start:start + len(quote)] == quote,
                f"{label}: quote/offset mismatch")
        if mention:
            value = string(evidence.get("mention"), f"{label}.mention")
            require(value in quote, f"{label}: mention absent from quote")
        item = copy.deepcopy(evidence)
        item.update(start=start, end=start + len(quote), source_sha256=sha, locator=paragraph["locator"])
        result.append(item)
    return result


def combine_records(base, delta):
    object_value(base, "base records")
    require(isinstance(delta, dict), "records must be an object")
    combined = {}
    added = {}
    for key in ("nodes", "edges", "alignments", "conflicts", "uncertainties"):
        existing = index_unique(base.get(key, []), key)
        incoming = index_unique(delta.get(key, []), key)
        added[key] = []
        for identifier, record in incoming.items():
            if identifier in existing:
                require(existing[identifier] == record, f"immutable {key} record changed: {identifier}; use a new ID")
            else:
                existing[identifier] = copy.deepcopy(record)
                added[key].append(identifier)
        combined[key] = list(existing.values())
    return combined, added


def build(corpus, records, root, base=None):
    cat = catalog(corpus, root)
    if base is not None:
        object_value(base, "base graph")
        require(base.get("schema_version") == VERSION, "unsupported base graph version")
        require(base["case_id"] == cat["case_id"], "base belongs to another case")
        prior_sources = index_unique(base["sources"], "base source")
        new_sources = {s["id"]: s for s in cat["sources"]}
        for sid, old in prior_sources.items():
            require(sid in new_sources, f"base source removed: {sid}; corpus must include old and new sources")
            require(old == new_sources[sid], f"base source changed: {sid}; preserve source identity and anchors")
    raw, added = combine_records(base["records"] if base else {}, records)
    paragraphs = {(s["id"], p["id"]): (p, s["sha256"]) for s in cat["sources"] for p in s["paragraphs"]}
    nodes = copy.deepcopy(index_unique(raw["nodes"], "node"))
    for nid, node in nodes.items():
        string(node.get("label"), f"{nid}.label")
        require(node.get("type") in NODE_TYPES, f"{nid}: invalid node type")
        require(node.get("scope") in {"concept", "instance"}, f"{nid}: scope must be concept or instance")
        node["evidence"] = grounded(node.get("evidence"), paragraphs, nid, mention=True)
        if node["scope"] == "instance":
            require(len({e["source_id"] for e in node["evidence"]}) == 1, f"{nid}: instance cannot span papers")
        if node["type"] in {"conclusion", "condition", "researcher"}:
            require(node["scope"] == "instance", f"{nid}: {node['type']} must be source-scoped")
    parent = {nid: nid for nid in nodes}

    def canonical(nid):
        while parent[nid] != nid:
            nid = parent[nid]
        return nid

    decisions = copy.deepcopy(raw["alignments"])
    for decision in decisions:
        did = decision["id"]
        left, right = decision.get("left"), decision.get("right")
        require(left in nodes and right in nodes and left != right, f"{did}: alignment endpoints invalid")
        require(decision.get("decision") in {"merge", "keep_separate", "uncertain"}, f"{did}: unknown decision")
        string(decision.get("reason"), f"{did}.reason")
        decision["evidence"] = grounded(decision.get("evidence"), paragraphs, did)
        supporting = {e["source_id"] for e in decision["evidence"]}
        needed = {e["source_id"] for n in (left, right) for e in nodes[n]["evidence"]}
        require(needed <= supporting, f"{did}: alignment needs evidence for both objects' sources")
        if decision["decision"] == "merge":
            require(nodes[left]["type"] == nodes[right]["type"], f"{did}: cannot merge different types")
            require(nodes[left]["scope"] == nodes[right]["scope"], f"{did}: cannot merge concept and instance")
            if nodes[left]["scope"] == "instance":
                require(len(needed) == 1, f"{did}: cannot merge instances across papers")
            a, b = canonical(left), canonical(right)
            if a != b:
                # Original insertion order wins, preserving existing identifiers on incremental builds.
                rank = {nid: i for i, nid in enumerate(nodes)}
                keep, other = sorted((a, b), key=rank.get)
                parent[other] = keep
    for decision in decisions:
        if decision["decision"] != "merge":
            require(canonical(decision["left"]) != canonical(decision["right"]),
                    f"{decision['id']}: merge contradicts separation/uncertain decision")
    redirects = {nid: canonical(nid) for nid in nodes if canonical(nid) != nid}
    groups = {}
    for nid, node in nodes.items():
        cid = canonical(nid)
        if cid not in groups:
            groups[cid] = {k: copy.deepcopy(v) for k, v in nodes[cid].items() if k != "evidence"}
            groups[cid].update(member_ids=[], evidence=[], aliases=[])
        group = groups[cid]
        group["member_ids"].append(nid)
        group["evidence"].extend(node["evidence"])
        for e in node["evidence"]:
            if e["mention"] not in group["aliases"]:
                group["aliases"].append(e["mention"])
    edges = copy.deepcopy(raw["edges"])
    for edge in edges:
        eid = edge["id"]
        require(edge.get("subject") in nodes and edge.get("object") in nodes, f"{eid}: dangling endpoint")
        for field in ("relation", "statement", "conditions"):
            string(edge.get(field), f"{eid}.{field}")
        require(edge.get("attribution") in ATTRIBUTIONS, f"{eid}: invalid attribution")
        require(edge.get("polarity") in POLARITIES, f"{eid}: invalid polarity")
        require(edge.get("strength") in {"explicit", "indirect", "uncertain"}, f"{eid}: invalid strength")
        edge["evidence"] = grounded(edge.get("evidence"), paragraphs, eid)
        for side in ("subject", "object"):
            edge["original_" + side] = edge[side]
            edge[side] = canonical(edge[side])
            available = {e["source_id"] for e in groups[edge[side]]["evidence"]}
            require({e["source_id"] for e in edge["evidence"]} <= available,
                    f"{eid}: endpoint lacks a mention in the relation's source")
    edge_ids = {e["id"] for e in edges}
    conflicts = copy.deepcopy(raw["conflicts"])
    for conflict in conflicts:
        require(isinstance(conflict.get("edge_ids"), list) and len(set(conflict["edge_ids"])) >= 2
                and set(conflict["edge_ids"]) <= edge_ids, f"{conflict['id']}: conflict needs at least two known edges")
        string(conflict.get("reason"), "conflict.reason")
    uncertainties = copy.deepcopy(raw["uncertainties"])
    for item in uncertainties:
        string(item.get("reason"), "uncertainty.reason")
        require(item.get("kind") in {"not_reported", "ambiguous", "missing_material", "parse_failure", "conflict", "coverage"},
                "uncertainty.kind is invalid")
        if item.get("evidence"):
            item["evidence"] = grounded(item["evidence"], paragraphs, item["id"])
    changes = copy.deepcopy(base.get("change_records", []) if base else [])
    if not base or any(added.values()) or len(cat["sources"]) != len(base["sources"]):
        changes.append({"revision": len(changes) + 1, "added": added,
                        "new_source_ids": [s["id"] for s in cat["sources"] if not base or s["id"] not in prior_sources],
                        "redirects": redirects.copy()})
    return {"schema_version": VERSION, "case_id": cat["case_id"], "sources": cat["sources"],
            "nodes": list(groups.values()), "edges": edges, "alignments": decisions,
            "redirects": redirects, "conflicts": conflicts, "uncertainties": uncertainties,
            "change_records": changes, "records": raw,
            "validation": "Exact text and structural checks only; host semantic review is required."}


def run_query(graph, spec):
    object_value(graph, "graph")
    object_value(spec, "query")
    validate_paper_sources(graph["sources"])
    string(spec.get("id"), "query.id")
    string(spec.get("question"), "query.question")
    kind = string(spec.get("kind"), "query.kind")
    require(kind in {"neighbors", "relation", "shared", "conflicts"}, "unknown query kind")
    allowed = {"id", "question", "kind", "node_id", "term", "direction", "relation", "source_id", "polarity", "attribution"}
    require(set(spec) <= allowed, f"unknown query options: {set(spec) - allowed}")
    for key, value in spec.items():
        string(value, f"query.{key}")
    require(not ("term" in spec and "node_id" in spec), "query must use either term or node_id, not both")
    for key, options in (("direction", {"in", "out", "both"}), ("polarity", POLARITIES), ("attribution", ATTRIBUTIONS)):
        if key in spec:
            require(spec[key] in options, f"invalid query {key}")
    object_value(graph.get("redirects"), "graph.redirects")
    node_map = index_unique(graph["nodes"], "graph node")
    index_unique(graph["edges"], "graph edge")
    index_unique(graph["conflicts"], "graph conflict")
    for node in node_map.values():
        string(node.get("label"), "node.label")
        require(isinstance(node.get("aliases"), list), "node.aliases must be an array")
        for alias in node["aliases"]:
            string(alias, "node.alias")
    selected = set()
    for node in graph["nodes"]:
        if "node_id" in spec:
            if node["id"] == graph["redirects"].get(spec["node_id"], spec["node_id"]):
                selected.add(node["id"])
        elif "term" in spec:
            # Search can ignore case; identity resolution never does so implicitly.
            if spec["term"].casefold() in {a.casefold() for a in [node["label"]] + node["aliases"]}:
                selected.add(node["id"])
        else:
            selected.add(node["id"])
    if kind == "shared":
        selected = {nid for nid in selected if len({e["source_id"] for e in node_map[nid]["evidence"]}) >= 2}
        if "source_id" in spec:
            selected = {nid for nid in selected if spec["source_id"] in {e["source_id"] for e in node_map[nid]["evidence"]}}
    if kind == "neighbors":
        require("node_id" in spec or "term" in spec, "neighbors needs node_id or exact term")
    if kind == "relation":
        string(spec.get("relation"), "relation query filter")
    conflict_edges = {eid for c in graph["conflicts"] for eid in c["edge_ids"]}
    edges = []
    for edge in graph["edges"]:
        direction = spec.get("direction", "both")
        matches = (direction in {"out", "both"} and edge["subject"] in selected) or (
            direction in {"in", "both"} and edge["object"] in selected)
        if not matches:
            continue
        if kind == "conflicts" and edge["id"] not in conflict_edges:
            continue
        if any(key in spec and spec[key] != edge[key] for key in ("relation", "polarity", "attribution")):
            continue
        if "source_id" in spec and spec["source_id"] not in {e["source_id"] for e in edge["evidence"]}:
            continue
        edges.append(edge)
    included = {nid for e in edges for nid in (e["subject"], e["object"])}
    if kind == "shared":
        included |= selected
    elif kind == "neighbors" and not any(k in spec for k in ("relation", "source_id", "polarity", "attribution")):
        included |= selected
    subnodes = [n for n in graph["nodes"] if n["id"] in included]
    evidence = []
    seen = set()
    for item in subnodes + edges:
        for e in item["evidence"]:
            key = (e["source_id"], e["paragraph_id"], e["start"], e["end"])
            if key not in seen:
                evidence.append(e)
                seen.add(key)
    matched = bool(selected) if kind == "shared" else bool(edges)
    uncertainty = copy.deepcopy(graph["uncertainties"])
    uncertainty.extend({"id": a["id"], "kind": "ambiguous", "reason": a["reason"], "evidence": a["evidence"]}
                       for a in graph["alignments"] if a["decision"] == "uncertain")
    if not matched:
        uncertainty.append({"kind": "not_reported", "reason": "No matching recorded relation/concept; this is not evidence of absence."})
    return {"query": spec, "status": "ok" if matched else "no_result",
            "matched_node_ids": [nid for nid in node_map if nid in selected], "nodes": subnodes, "edges": edges,
            "evidence": evidence, "uncertainty": uncertainty,
            "conflicts": [c for c in graph["conflicts"] if set(c["edge_ids"]) & {e["id"] for e in edges}],
            "interpretation": "Graph lookup only; polarity, attribution and conditions remain attached."}


def query_batch(graph, specs):
    object_value(graph, "graph")
    string(graph.get("case_id"), "graph.case_id")
    index_unique(specs, "query")
    return {"case_id": graph["case_id"], "graph_sha256": digest(json.dumps(graph, sort_keys=True, ensure_ascii=False).encode()),
            "results": [run_query(graph, q) for q in specs]}


SCHEMA_KEYS = {"type", "properties", "required", "additionalProperties", "items", "enum", "const",
               "minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum",
               "anyOf", "oneOf", "allOf", "$schema", "title", "description", "default", "examples"}
SCHEMA_MARKERS = SCHEMA_KEYS | {"$ref", "$defs", "definitions", "pattern", "format", "not", "if", "then", "else",
                              "patternProperties", "unevaluatedProperties", "dependentRequired", "dependentSchemas",
                              "prefixItems", "additionalItems", "contains", "uniqueItems", "multipleOf",
                              "exclusiveMinimum", "exclusiveMaximum", "minProperties", "maxProperties"}
REVIEW_FIELDS = {"status", "reason", "uncertainty", "semantic_review"}
RUN_STATUSES = {"success", "partial", "unable_to_determine", "refused"}


def contract_schema(contract):
    """Normalize field-name contracts without interpreting schema keywords as fields."""
    if isinstance(contract, bool):
        return contract
    if isinstance(contract, list):
        require(all(isinstance(x, str) and x for x in contract), "contract list must contain field names")
        return {"type": "object", "required": list(dict.fromkeys(contract))}
    require(isinstance(contract, dict), "unsupported output_contract; host must inspect actual contract")
    if "fields" in contract:
        require(set(contract) == {"fields"}, "fields wrapper must not mix schema constraints")
        fields = contract["fields"]
        return contract_schema(list(fields) if isinstance(fields, dict) else fields)
    if not contract or set(contract) & SCHEMA_MARKERS or any(k.startswith("$") for k in contract):
        return contract
    return contract_schema(list(contract))


def json_equal(left, right):
    """JSON equality treats 2 and 2.0 equally, but never equates true and 1."""
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(json_equal(left[k], right[k]) for k in left)
    return left == right


def check_schema(schema, path="output_contract"):
    """Check the entire supported subset, including branches unused by this instance."""
    if isinstance(schema, bool):
        return
    require(isinstance(schema, dict), f"{path}: schema must be an object or boolean")
    require(set(schema) <= SCHEMA_KEYS,
            f"{path}: unsupported schema keywords {sorted(set(schema) - SCHEMA_KEYS)}; host must validate this contract explicitly")
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        require(types and all(isinstance(t, str) and t in {"object", "array", "string", "integer", "number", "boolean", "null"} for t in types),
                f"{path}: unsupported schema type")
        require(len(types) == len(set(types)), f"{path}: duplicate schema types")
    if "required" in schema:
        value = schema["required"]
        require(isinstance(value, list) and all(isinstance(k, str) for k in value) and len(set(value)) == len(value),
                f"{path}: required must be an array of unique field names")
    if "properties" in schema:
        require(isinstance(schema["properties"], dict), f"{path}: properties must be an object")
        for key, child in schema["properties"].items():
            check_schema(child, f"{path}.properties.{key}")
    for key in ("additionalProperties", "items"):
        if key in schema:
            check_schema(schema[key], f"{path}.{key}")
    for key in ("allOf", "anyOf", "oneOf"):
        if key in schema:
            require(isinstance(schema[key], list) and schema[key], f"{path}: invalid {key}")
            for i, child in enumerate(schema[key]):
                check_schema(child, f"{path}.{key}[{i}]")
    if "enum" in schema:
        require(isinstance(schema["enum"], list) and schema["enum"], f"{path}: enum must be a nonempty array")
    for key in ("minItems", "maxItems", "minLength", "maxLength"):
        if key in schema:
            require(type(schema[key]) is int and schema[key] >= 0, f"{path}: {key} must be a nonnegative integer")
    for key in ("minimum", "maximum"):
        if key in schema:
            require(type(schema[key]) in (int, float) and (type(schema[key]) is int or math.isfinite(schema[key])),
                    f"{path}: {key} must be a finite number")


def schema_fields(schema, required_only=False):
    """Required fields intersect alternative branches; optional properties stay optional."""
    if isinstance(schema, bool):
        return set()
    names = set(schema.get("required", []))
    if not required_only:
        names.update(schema.get("properties", {}))
    for child in schema.get("allOf", []):
        names.update(schema_fields(child, required_only))
    for kind in ("anyOf", "oneOf"):
        if kind in schema:
            branches = [schema_fields(child, required_only) for child in schema[kind]]
            names.update(set.intersection(*branches) if required_only else set.union(*branches))
    return names


def permits_extra_field(schema, key):
    """Only used to strip legacy review controls forbidden by closed object branches."""
    if isinstance(schema, bool):
        return schema
    if key not in schema.get("properties", {}) and schema.get("additionalProperties") is False:
        return False
    if any(not permits_extra_field(child, key) for child in schema.get("allOf", [])):
        return False
    for kind in ("anyOf", "oneOf"):
        if kind in schema and not any(permits_extra_field(child, key) for child in schema[kind]):
            return False
    return True


def validate_schema(value, schema, path="result"):
    """Small explicit JSON Schema subset. Unsupported constraints fail closed."""
    check_schema(schema)
    _validate_schema(value, schema, path)


def _validate_schema(value, schema, path):
    if isinstance(schema, bool):
        require(schema, f"{path}: schema forbids this value")
        return
    checks = {"object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list),
              "string": lambda x: isinstance(x, str),
              "integer": lambda x: type(x) is int or (type(x) is float and math.isfinite(x) and x.is_integer()),
              "number": lambda x: type(x) is int or (type(x) is float and math.isfinite(x)),
              "boolean": lambda x: type(x) is bool,
              "null": lambda x: x is None}
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        require(any(checks[t](value) for t in types), f"{path}: expected type {types}")
    if "enum" in schema:
        require(any(json_equal(value, item) for item in schema["enum"]), f"{path}: value outside enum")
    if "const" in schema:
        require(json_equal(value, schema["const"]), f"{path}: const mismatch")
    for combinator in ("anyOf", "oneOf", "allOf"):
        if combinator in schema:
            alternatives = schema[combinator]
            passes = 0
            for alternative in alternatives:
                try:
                    _validate_schema(value, alternative, path)
                    passes += 1
                except Invalid:
                    pass
            require((passes > 0 if combinator == "anyOf" else passes == 1 if combinator == "oneOf" else passes == len(alternatives)),
                    f"{path}: {combinator} failed")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        require(all(k in value for k in required), f"{path}: missing output_contract fields: {[k for k in required if k not in value]}")
        for key, item in value.items():
            if key in properties:
                _validate_schema(item, properties[key], f"{path}.{key}")
            elif "additionalProperties" in schema:
                _validate_schema(item, schema["additionalProperties"], f"{path}.{key}")
    if isinstance(value, list):
        if "items" in schema:
            for i, item in enumerate(value):
                _validate_schema(item, schema["items"], f"{path}[{i}]")
        for key, check in (("minItems", lambda n: len(value) >= n), ("maxItems", lambda n: len(value) <= n)):
            if key in schema:
                require(check(schema[key]), f"{path}: {key} failed")
    if isinstance(value, str):
        for key, check in (("minLength", lambda n: len(value) >= n), ("maxLength", lambda n: len(value) <= n)):
            if key in schema:
                require(check(schema[key]), f"{path}: {key} failed")
    if type(value) in (int, float):
        for key, check in (("minimum", lambda n: value >= n), ("maximum", lambda n: value <= n)):
            if key in schema:
                require(check(schema[key]), f"{path}: {key} failed")


def finalize(case, graph, queries, answers, review=None):
    for label, value in (("case", case), ("graph", graph), ("queries", queries), ("answers", answers)):
        object_value(value, label)
    string(case.get("case_id"), "case.case_id")
    require(case.get("case_id") == graph["case_id"] == queries.get("case_id"), "case_id mismatch")
    expected = digest(json.dumps(graph, sort_keys=True, ensure_ascii=False).encode())
    require(queries.get("graph_sha256") == expected, "queries are stale for this graph")
    results = queries.get("results")
    require(isinstance(results, list) and len(results) >= 3, "at least three executed queries required")
    require(all(isinstance(item, dict) and isinstance(item.get("query"), dict) for item in results),
            "query results must contain complete query specifications")
    # Re-execution proves the delivered subgraphs and evidence match these requests.
    replayed = query_batch(graph, [item["query"] for item in results])
    require(queries == replayed, "query results do not match a complete deterministic replay")
    require(isinstance(answers, dict), "answers must be an object")
    controls = answers if review is None else review
    require(isinstance(controls, dict), "review must be an object")
    status = controls.get("status")
    if review is None and isinstance(status, dict):
        status = status.get("state")
    require(isinstance(status, str) and status in RUN_STATUSES,
            "review.status required; use --review for contract-specific status shapes")
    require(isinstance(controls.get("uncertainty"), list), "review.uncertainty must be an array; use --review for contract-specific shapes")
    string(controls.get("reason"), "review.reason")
    require(answers.get("case_id", case["case_id"]) == case["case_id"], "answers.case_id mismatch")
    result = copy.deepcopy(answers)
    schema = contract_schema(case.get("output_contract"))
    check_schema(schema)
    result["case_id"] = case["case_id"]
    defaults = {"graph": graph, "queries": queries["results"], "sources": graph["sources"], "change_records": graph["change_records"]}
    defaults["evidence_graph_artifacts"] = copy.deepcopy(defaults)
    for field in sorted(schema_fields(schema, required_only=True)):
        if field not in result and field in defaults:
            result[field] = defaults[field]
    if review is None:
        declared = schema_fields(schema)
        for field in REVIEW_FIELDS:
            if field not in declared and not permits_extra_field(schema, field):
                result.pop(field, None)
    if status == "success":
        require(bool(graph["nodes"]), "empty graph cannot be successful")
        require(controls.get("semantic_review") is True, "success requires explicit host semantic_review: true")
    _validate_schema(result, schema, "result")
    return result


def export_csv(graph, out):
    object_value(graph, "graph")
    for kind in ("nodes", "edges"):
        index_unique(graph[kind], "graph " + kind)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for kind, fields in (("nodes", ["id", "label", "type", "scope", "aliases", "member_ids", "evidence"]),
                         ("edges", ["id", "subject", "relation", "object", "conditions", "polarity", "attribution", "strength", "statement", "evidence"])):
        with (out / (kind + ".csv")).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for row in graph[kind]:
                values = {}
                for key in fields:
                    value = row.get(key, "")
                    if isinstance(value, (list, dict)):
                        value = json.dumps(value, ensure_ascii=False)
                    # Avoid formula execution when someone opens a paper title in a spreadsheet.
                    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
                        value = "'" + value
                    values[key] = value
                writer.writerow(values)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("catalog", "build"):
        sub = commands.add_parser(name)
        sub.add_argument("--corpus", required=True)
        sub.add_argument("--source-root", required=True)
        sub.add_argument("--out", required=True)
        if name == "build":
            sub.add_argument("--records", required=True)
            sub.add_argument("--base")
    sub = commands.add_parser("query")
    sub.add_argument("--graph", required=True)
    sub.add_argument("--specs", required=True)
    sub.add_argument("--out", required=True)
    sub = commands.add_parser("export")
    sub.add_argument("--graph", required=True)
    sub.add_argument("--out-dir", required=True)
    sub = commands.add_parser("finalize")
    for arg in ("case", "graph", "queries", "answers", "out"):
        sub.add_argument("--" + arg, required=True)
    sub.add_argument("--review", help="Separate host review controls from contract-shaped answers")
    args = parser.parse_args(argv)
    try:
        if args.command == "catalog":
            result = catalog(read_json(args.corpus), args.source_root)
        elif args.command == "build":
            result = build(read_json(args.corpus), read_json(args.records), args.source_root,
                           read_json(args.base) if args.base else None)
        elif args.command == "query":
            result = query_batch(read_json(args.graph), read_json(args.specs))
        elif args.command == "finalize":
            result = finalize(read_json(args.case), read_json(args.graph), read_json(args.queries), read_json(args.answers),
                              read_json(args.review) if args.review else None)
        else:
            export_csv(read_json(args.graph), args.out_dir)
            print(json.dumps({"status": "ok", "output": args.out_dir}))
            return 0
        write_json(args.out, result)
        print(json.dumps({"status": "ok", "output": args.out}))
        return 0
    except (Invalid, OSError, ValueError, KeyError, TypeError, IndexError, ET.ParseError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc), "action": "Inspect actual inputs; existing output is preserved."}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
