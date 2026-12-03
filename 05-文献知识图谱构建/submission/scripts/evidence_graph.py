#!/usr/bin/env python3
"""Evidence-bound literature graph; Python 3.10+, jsonschema for schema contracts.
The calling Agent performs semantic extraction. This program does not infer facts.
"""
import argparse
import copy
import csv
import hashlib
import json
import sys
import traceback
from collections import deque
from itertools import islice
from pathlib import Path
from xml.etree import ElementTree as ET


class Invalid(ValueError):
    pass


class OutputContractError(Invalid):
    def __init__(self, message, errors=None):
        super().__init__(message)
        self.validation_errors = errors or []


def require(ok, message):
    if not ok:
        raise Invalid(message)


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def uid(prefix, value):
    return prefix + digest(value)[:24]


def pointer(obj, ptr):
    require(isinstance(ptr, str) and (ptr == "" or ptr.startswith("/")), "Invalid JSON pointer")
    for part in ptr.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def within(root, name):
    root = Path(root).resolve()
    path = (root / name).resolve()
    require(path.is_relative_to(root), "Material path escapes input root")
    require(path.name.lower() != "key.txt", "Credential files are not material")
    require(path.is_file(), f"Missing material: {name}")
    return path


def schema_contract(contract):
    # Determine the dialect once, at the contract root. Business field names in a
    # template must never switch a nested object into JSON Schema interpretation.
    return isinstance(contract, dict) and ("$schema" in contract or
        isinstance(contract.get("properties"), dict) or contract.get("type") == "object")


def skeleton(contract):
    if isinstance(contract, list):
        return {x if isinstance(x, str) else x["name"]: None for x in contract}
    require(isinstance(contract, dict), "output_contract must be mapping, field list or JSON Schema")
    if schema_contract(contract):
        return schema_object(contract)
    return {k: skeleton_value(v) for k, v in contract.items()}


def schema_object(schema):
    fields = schema.get("properties", {})
    require(isinstance(fields, dict), "JSON Schema properties must be an object")
    result = {}
    for key, value in fields.items():
        result[key] = schema_object(value) if isinstance(value, dict) and (
            "properties" in value or value.get("type") == "object") else None
    for key in schema.get("required", []):
        result.setdefault(key, None)
    return result


def skeleton_value(value):
    if isinstance(value, dict):
        return {k: skeleton_value(v) for k, v in value.items()}
    return None


def merge_fields(base, supplied):
    result = copy.deepcopy(base)
    for k, v in supplied.items():
        require(not isinstance(result.get(k), dict) or isinstance(v, dict), f"Contract object cannot be replaced by scalar/null: {k}")
        result[k] = merge_fields(result[k], v) if isinstance(v, dict) and isinstance(result.get(k), dict) else v
    return result


def validate_output_contract(contract, result):
    try:
        json.dumps(result, allow_nan=False)
    except ValueError as exc:
        raise OutputContractError("contract_validation_failed: non-finite JSON number") from exc
    if not schema_contract(contract):
        return {"status": "fields_preserved", "mode": "field_template", "types": "not declared"}
    try:
        from jsonschema import Draft202012Validator, validators
        from jsonschema.exceptions import SchemaError
        from referencing import Registry
        from referencing.exceptions import NoSuchResource
    except ImportError as exc:
        raise OutputContractError("jsonschema==4.26.0 is required for JSON Schema output_contract; "
                                  "use uv run --no-project --with jsonschema==4.26.0 python ...") from exc
    cls = validators.validator_for(contract, default=None) if "$schema" in contract else Draft202012Validator
    require(cls is not None, "Unsupported JSON Schema dialect; provide a supported $schema")
    try:
        cls.check_schema(contract)
    except SchemaError as exc:
        raise OutputContractError("output_contract_schema_invalid: " + exc.message[:800]) from exc

    def reject_remote(uri):
        # Contracts are input data. Never fetch URLs or local files named by them.
        raise NoSuchResource(ref=uri)

    def json_pointer(parts):
        return "".join("/" + str(x).replace("~", "~0").replace("/", "~1") for x in parts)

    try:
        errors = list(islice(cls(contract, registry=Registry(retrieve=reject_remote)).iter_errors(result), 26))
    except Exception as exc:
        raise OutputContractError("output_contract_schema_invalid: external or unresolved ref; "
                                  "embed referenced schemas with local #/$defs pointers. " + str(exc)[:800]) from exc
    if errors:
        details = [{"instance_path": json_pointer(e.absolute_path), "schema_path": json_pointer(e.absolute_schema_path),
                    "validator": e.validator, "message": e.message[:800]} for e in errors[:25]]
        raise OutputContractError("contract_validation_failed: " + details[0]["instance_path"] + ": " +
                                  details[0]["message"] + ("; additional errors omitted" if len(errors) > 25 else ""), details)
    return {"status": "valid", "mode": "json_schema", "dialect": cls.META_SCHEMA.get("$id", cls.META_SCHEMA.get("id")),
            "external_refs": "disabled", "format": "annotation only"}


def checkpoint(case, output):
    require(isinstance(case, dict) and "case_id" in case and "output_contract" in case, "Missing case_id/output_contract")
    output = Path(output)
    if output.exists():
        existing = read(output)
        require(isinstance(existing, dict) and existing.get("case_id") == case["case_id"],
                "Existing output belongs to another case or has no case_id; choose a new output path")
        return existing
    result = skeleton(case["output_contract"])
    result["case_id"] = case["case_id"]
    if "status" in result and not schema_contract(case["output_contract"]):
        result["status"] = "partial"
    workflow = {"status": "partial", "reason": "Material inspection/extraction pending",
        "output_contract": case["output_contract"], "uncertainty": ["No semantic extraction performed"],
        "sources": [], "changes": [], "contract_validation": "pending; checkpoint is not a validated final result"}
    if not schema_contract(case["output_contract"]):
        result["_workflow"] = workflow
    write(output, result)
    write(Path(output).with_name("workflow.json"), workflow)

    return result


def resolve_task(case_path, task_path=None):
    if task_path is not None:
        selected = Path(task_path).resolve()
        require(selected.is_file(), f"Explicit task file not found: {selected}")
        return selected
    parent = Path(case_path).resolve().parent
    candidates = list(dict.fromkeys([parent / "task.md", parent.parent / "task.md",
                                    Path("/app/task.md"), Path.cwd() / "task.md"]))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise Invalid("Task file not found; pass --task PATH. Checked: " + ", ".join(map(str, candidates)))


def inspect_case(case_path, task_path, output):
    case = read(case_path)
    result = checkpoint(case, output)
    selected = resolve_task(case_path, task_path)
    task = selected.read_text(encoding="utf-8-sig")
    return {"case_id": case["case_id"], "contract_fields": list(result), "task": task,
            "task_path": str(selected),
            "input_files": sorted(p.name for p in Path(case_path).parent.iterdir() if p.is_file())}


def prepare(root, spec):
    manifest_path = within(root, spec.get("manifest", "corpus-manifest.json"))
    manifest = read(manifest_path)
    corpus = {"version": 1, "sources": [], "paragraphs": [], "uncertainty": []}
    source_ids, dois, para_ids = set(), set(), set()
    for source in spec["sources"]:
        row = pointer(manifest, source["manifest_pointer"])
        require(isinstance(row, dict), "Manifest source entry must be object")
        metadata = {}
        for key in ("doi", "title", "authors", "license"):
            field = source.get("metadata_fields", {}).get(key, key)
            metadata[key] = pointer(row, field) if field.startswith("/") else row.get(field)
        sid = str(source["source_id"])
        official = row.get(source.get("source_id_field", "source_id"))
        require(official is None or str(official) == sid, "source_id contradicts manifest")
        doi = str(metadata["doi"] or "").lower().removeprefix("https://doi.org/").strip()
        require(sid and sid not in source_ids, "Duplicate/empty independent source_id")
        require(not doi or doi not in dois, "Same DOI is not two independent papers")
        source_ids.add(sid)
        if doi:
            dois.add(doi)
        missing = [k for k, v in metadata.items() if not v]
        if missing:
            corpus["uncertainty"].append({"source_id": sid, "missing_metadata": missing})
        entry = {"source_id": sid, **metadata, "manifest_pointer": source["manifest_pointer"],
                 "manifest_entry_sha256": digest(row), "files": []}
        for group in source["paragraph_sets"]:
            path = within(root, group["path"])
            raw_bytes = path.read_bytes()
            sha = hashlib.sha256(raw_bytes).hexdigest()
            if group.get("expected_sha256"):
                require(sha == group["expected_sha256"], "Material SHA256 mismatch")
            kind = group.get("location_kind", "jats_paragraph")
            require(kind in ("jats_paragraph", "source_paragraph", "text_paragraph"), "This adapter has no verified PDF page mapping")
            entry["files"].append({"path": group["path"], "sha256": sha})
            if path.suffix.lower() == ".json":
                rows = pointer(json.loads(raw_bytes.decode("utf-8-sig")), group["pointer"])
                require(isinstance(rows, list), "Paragraph pointer must select array")
                mapping = {"format": "json", "id_key": group.get("id_key", "paragraph_id"),
                           "text_key": group.get("text_key", "text")}
                if "source_key" in group:
                    mapping.update(source_key=group["source_key"], source_value=group["source_value"])
                selected = []
                for i, item in enumerate(rows):
                    require(isinstance(item, dict), "Paragraph entry must be object")
                    if "source_key" in group and item.get(group["source_key"]) != group["source_value"]:
                        continue
                    selected.append((str(item[group.get("id_key", "paragraph_id")]), item[group.get("text_key", "text")],
                                     {"json_pointer": group["pointer"] + f"/{i}", "section": item.get(group.get("section_key", "section"))}))
            elif path.suffix.lower() == ".xml":
                raw = raw_bytes.decode("utf-8-sig")
                require("<!ENTITY" not in raw, "XML entities not supported")
                mapping = {"format": "xml"}
                selected = [(p.get("id"), "".join(p.itertext()), {"xml_id": p.get("id")}) for p in ET.fromstring(raw).iter()
                            if p.tag.split("}")[-1] == "p" and p.get("id")]
            else:
                raise Invalid("Use JSON paragraph index or JATS XML; see mapping guide for other formats")
            require(selected, f"No paragraphs selected for {sid}/{group['path']}")
            for pid, text, locator in selected:
                require(isinstance(text, str) and text.strip(), "Empty/non-string paragraph")
                require((sid, pid) not in para_ids, "Duplicate paragraph; choose one authoritative source representation")
                para_ids.add((sid, pid))
                corpus["paragraphs"].append({"source_id": sid, "paragraph_id": pid, "text": text,
                    "location_kind": kind, "origin": {"path": group["path"], "sha256": sha, **locator}, "mapping": mapping})
            require(hashlib.sha256(path.read_bytes()).hexdigest() == sha, "Source changed during prepare; retry against a stable input")
        corpus["sources"].append(entry)
    require(corpus["sources"], "No independent sources")
    return corpus


def verify_sources(graph, input_root):
    """Reopen original bytes and paragraph locators; never trust graph self-consistency alone."""
    validate_graph(graph)
    declared = {(s["source_id"], f["path"]): f["sha256"] for s in graph["sources"] for f in s["files"]}
    snapshots, decoded, paths = {}, {}, {}
    for (sid, name), expected in declared.items():
        if name not in snapshots:
            paths[name] = within(input_root, name)
            snapshots[name] = paths[name].read_bytes()
        require(hashlib.sha256(snapshots[name]).hexdigest() == expected,
                f"source_verification_hash_mismatch: {sid}/{name}")
    for p in graph["paragraphs"]:
        origin, mapping = p["origin"], p.get("mapping")
        name, sid = origin["path"], p["source_id"]
        require((sid, name) in declared and origin["sha256"] == declared[(sid, name)],
                f"source_verification_ownership_mismatch: {sid}/{name}")
        require(isinstance(mapping, dict) and mapping.get("format") in ("json", "xml"),
                "source_verification_mapping_missing: rerun prepare; old graph remains snapshot-only")
        fmt = mapping["format"]
        cache_key = (name, fmt)
        if cache_key not in decoded:
            raw = snapshots[name].decode("utf-8-sig")
            if fmt == "json":
                decoded[cache_key] = json.loads(raw)
            else:
                require("<!ENTITY" not in raw, "XML entities not supported")
                decoded[cache_key] = ET.fromstring(raw)
        material = decoded[cache_key]
        if fmt == "json":
            require(all(k in mapping for k in ("id_key", "text_key")) and "json_pointer" in origin,
                    "source_verification_mapping_missing: JSON id/text fields and locator required")
            item = pointer(material, origin["json_pointer"])
            require(isinstance(item, dict), "source_verification_locator_invalid")
            pid, text = str(item[mapping["id_key"]]), item[mapping["text_key"]]
            if "source_key" in mapping:
                require(item.get(mapping["source_key"]) == mapping["source_value"], "source_verification_source_filter_mismatch")
        else:
            require("xml_id" in origin, "source_verification_mapping_missing: XML id required")
            found = [e for e in material.iter() if e.tag.split("}")[-1] == "p" and e.get("id") == origin["xml_id"]]
            require(len(found) == 1, "source_verification_locator_invalid: XML paragraph ID must be unique")
            pid, text = found[0].get("id"), "".join(found[0].itertext())
        require(pid == p["paragraph_id"] and text == p["text"],
                f"source_verification_paragraph_mismatch: {sid}/{p['paragraph_id']}")
    # Include empty query results: no result is exempt from checking its original input.
    for name, raw in snapshots.items():
        require(hashlib.sha256(paths[name].read_bytes()).digest() == hashlib.sha256(raw).digest(),
                f"source_verification_changed_during_read: {name}")
    return {"status": "verified", "paragraph_count": len(graph["paragraphs"]),
            "files": [{"path": name, "sha256": hashlib.sha256(raw).hexdigest()} for name, raw in sorted(snapshots.items())],
            "scope": "Original file bytes, mapped paragraph IDs/text, and read-window stability; not semantic entailment"}


def evidence_check(evidence, corpus, allowed=None):
    require(isinstance(evidence, list) and evidence, "Missing evidence")
    paragraphs = {(p["source_id"], p["paragraph_id"]): p for p in corpus["paragraphs"]}
    out = []
    for e in evidence:
        key = (e["source_id"], e["paragraph_id"])
        require(key in paragraphs, f"Unknown evidence source/paragraph: {key}")
        require(allowed is None or key[0] in allowed, "Evidence crosses assertion source boundary")
        quote = e["quote"]
        require(isinstance(quote, str) and quote.strip() and len(quote) <= 1000, "Evidence must be nonempty short quote <=1000 characters")
        text = paragraphs[key]["text"]
        require(quote in text, f"Quote not in original paragraph: {key}")
        start = e.get("start")
        if start is None:
            require(text.count(quote) == 1, "Repeated quote requires exact start character offset")
            start = text.index(quote)
        require(isinstance(start, int) and start >= 0 and text[start:start + len(quote)] == quote, "Quote offset mismatch")
        require("end" not in e or e["end"] == start + len(quote), "Quote end offset mismatch")
        require("origin" not in e or e["origin"] == paragraphs[key]["origin"], "Evidence origin differs from mapped paragraph")
        require("location_kind" not in e or e["location_kind"] == paragraphs[key]["location_kind"], "Evidence location kind mismatch")
        out.append({"source_id": key[0], "paragraph_id": key[1], "quote": quote, "start": start, "end": start + len(quote),
                    "location_kind": paragraphs[key]["location_kind"], "origin": paragraphs[key]["origin"]})
    return out


def unique_extend(old, new):
    known = {digest(x) for x in old}
    added = []
    for value in new:
        if digest(value) not in known:
            old.append(value)
            added.append(value)
            known.add(digest(value))
    return added


def canonical(graph, node_id):
    visited = set()
    while node_id in graph["redirects"]:
        require(node_id not in visited, "Redirect cycle")
        visited.add(node_id)
        node_id = graph["redirects"][node_id]
    return node_id


def build(corpus, extraction, previous=None):
    corpus, extraction = copy.deepcopy(corpus), copy.deepcopy(extraction)
    graph = copy.deepcopy(previous) if previous else {"version": 1, "sources": [], "paragraphs": [], "nodes": [], "edges": [],
        "alignments": [], "redirects": {}, "changes": [], "uncertainty": []}
    old_ids = {n["id"] for n in graph["nodes"]}
    changes = {"added_sources": [], "added_nodes": [], "added_edges": [], "alignment_ids": [],
               "mapping_updates": [], "updated_nodes": [], "added_uncertainty": []}
    for kind, keys in (("sources", ("source_id",)), ("paragraphs", ("source_id", "paragraph_id"))):
        known = {tuple(x[k] for k in keys): x for x in graph[kind]}
        for item in corpus[kind]:
            key = tuple(item[k] for k in keys)
            if key in known:
                old = known[key]
                if kind == "paragraphs" and "mapping" not in old and "mapping" in item:
                    require(old == {k: v for k, v in item.items() if k != "mapping"}, "Existing paragraph changed during mapping upgrade")
                    old["mapping"] = copy.deepcopy(item["mapping"])
                    changes["mapping_updates"].append(list(key))
                else:
                    require(old == item, f"Existing {kind} changed; version source explicitly")
            else:
                graph[kind].append(item)
                known[key] = item
                if kind == "sources":
                    changes["added_sources"].append(item["source_id"])
    source_ids = {s["source_id"] for s in graph["sources"]}
    lookup = {n["source_id"] + ":" + n["key"]: n["id"] for n in graph["nodes"]}
    nodes = {n["id"]: n for n in graph["nodes"]}
    for item in extraction.get("nodes", []):
        sid, key = item["source_id"], item["key"]
        require(sid in source_ids and isinstance(key, str) and key, "Unknown node source/empty key")
        require(item["level"] in ("concept", "instance", "claim", "result"), "Invalid node level")
        require(all(isinstance(item[k], str) and item[k].strip() for k in ("type", "label")), "Missing entity type/label")
        nid = uid("n_", [sid, key])
        n = {k: item[k] for k in ("source_id", "key", "label", "type", "level")}
        n.update(id=nid, evidence=evidence_check(item["evidence"], graph, {sid}), aliases=[])
        for alias in item.get("aliases", []):
            ev = evidence_check(alias["evidence"], graph, {sid})
            require(alias["label"] and any(alias["label"] in e["quote"] for e in ev), "Alias spelling missing from evidence")
            n["aliases"].append({"label": alias["label"], "evidence": ev})
        if nid in nodes:
            old = nodes[nid]
            require(all(n[k] == old[k] for k in ("source_id", "key", "label", "type", "level")), "Stable key reused for different identity")
            added_evidence = unique_extend(old["evidence"], n["evidence"])
            added_aliases = unique_extend(old["aliases"], n["aliases"])
            if added_evidence or added_aliases:
                changes["updated_nodes"].append({"id": nid, "added_evidence": added_evidence, "added_aliases": added_aliases})
        else:
            graph["nodes"].append(n)
            nodes[nid] = n
            changes["added_nodes"].append(nid)
        lookup[sid + ":" + key] = nid
    def resolve(value):
        nid = lookup.get(value, value)
        require(nid in nodes, f"Unknown node reference: {value}")
        return nid
    edges = {e["id"] for e in graph["edges"]}
    for item in extraction.get("edges", []):
        sid = item["source_id"]
        require(sid in source_ids, "Unknown edge source")
        e = {k: item[k] for k in ("type", "source_id", "conditions", "attribution", "polarity", "evidence_strength")}
        require(isinstance(e["conditions"], dict), "conditions must be object; use not_reported explicitly")
        require(e["attribution"] in ("author_result", "author_method", "cited", "hypothesis"), "Invalid attribution")
        require(e["polarity"] in ("positive", "negative", "uncertain"), "Invalid polarity")
        require(e["evidence_strength"] in ("direct", "indirect", "tentative"), "Invalid evidence strength")
        require(isinstance(e["type"], str) and e["type"], "Missing relation type")
        e["from"], e["to"] = resolve(item["from"]), resolve(item["to"])
        require(all(nodes[e[k]]["source_id"] == sid for k in ("from", "to")), "Edge endpoints must belong to assertion paper; align concepts separately")
        e["evidence"] = evidence_check(item["evidence"], graph, {sid})
        e["id"] = uid("e_", e)
        if e["id"] not in edges:
            graph["edges"].append(e)
            edges.add(e["id"])
            changes["added_edges"].append(e["id"])
    for item in extraction.get("alignments", []):
        left, right = resolve(item["left"]), resolve(item["right"])
        require(left != right, "Cannot align node with itself")
        decision = item["decision"]
        require(decision in ("merge", "keep_separate", "uncertain"), "Bad alignment decision")
        require(isinstance(item["reason"], str) and item["reason"].strip(), "Alignment reason required")
        sources = {nodes[left]["source_id"], nodes[right]["source_id"]}
        ev = evidence_check(item["evidence"], graph, sources)
        require(sources <= {e["source_id"] for e in ev}, "Alignment needs both papers' evidence")
        a = {"left": left, "right": right, "decision": decision, "reason": item["reason"], "basis": item["basis"], "evidence": ev}
        a["id"] = uid("a_", a)
        if any(x["id"] == a["id"] for x in graph["alignments"]):
            continue
        lroot, rroot = canonical(graph, left), canonical(graph, right)
        if decision == "merge":
            require(nodes[left]["level"] == nodes[right]["level"] == "concept", "Only concepts can merge; instances/results/claims remain source-scoped")
            require(nodes[left]["type"] == nodes[right]["type"], "Incompatible entity types")
            require(item["basis"] in ("explicit_alias", "definition_match", "external_identifier"), "Name similarity alone is not merge evidence")
            for prior in graph["alignments"]:
                if prior["decision"] == "keep_separate":
                    require({canonical(graph, prior['left']), canonical(graph, prior['right'])} != {lroot, rroot}, "Merge contradicts keep_separate")
            if lroot != rroot:
                winner = min((lroot, rroot), key=lambda x: (x not in old_ids, x))
                graph["redirects"][rroot if winner == lroot else lroot] = winner
        elif decision == "keep_separate":
            require(lroot != rroot, "Already merged; explicit migration required")
        graph["alignments"].append(a)
        changes["alignment_ids"].append(a["id"])
    changes["added_uncertainty"] = unique_extend(graph["uncertainty"], corpus.get("uncertainty", []))
    changes["added_uncertainty"] += unique_extend(graph["uncertainty"], extraction.get("uncertainty", []))
    if any(changes.values()):
        graph["changes"].append(changes)
    validate_graph(graph)
    return graph


def validate_graph(graph):
    sids = [s["source_id"] for s in graph["sources"]]
    require(len(sids) == len(set(sids)), "Duplicate sources")
    paras = [(p["source_id"], p["paragraph_id"]) for p in graph["paragraphs"]]
    require(len(paras) == len(set(paras)), "Duplicate paragraphs")
    require(all(s in sids for s, _ in paras), "Unknown paragraph source")
    nodes = {n["id"]: n for n in graph["nodes"]}
    require(len(nodes) == len(graph["nodes"]), "Duplicate nodes")
    for n in nodes.values():
        require(n["source_id"] in sids, "Unknown node source")
        evidence_check(n["evidence"], graph, {n["source_id"]})
        for a in n["aliases"]:
            evidence_check(a["evidence"], graph, {n["source_id"]})
    require(len({e["id"] for e in graph["edges"]}) == len(graph["edges"]), "Duplicate edge IDs")
    for e in graph["edges"]:
        require(e["from"] in nodes and e["to"] in nodes, "Dangling edge")
        require(all(nodes[e[k]]["source_id"] == e["source_id"] for k in ("from", "to")), "Cross-paper assertion")
        evidence_check(e["evidence"], graph, {e["source_id"]})
    for a in graph["alignments"]:
        require(a["left"] in nodes and a["right"] in nodes, "Dangling alignment")
        evidence_check(a["evidence"], graph)
    for src, dst in graph["redirects"].items():
        require(src in nodes and dst in nodes, "Dangling redirect")
        require(nodes[src]["level"] == nodes[dst]["level"] == "concept", "Instance redirect forbidden")
        canonical(graph, src)
    return {"valid": True, "sources": len(sids), "nodes": len(nodes), "edges": len(graph["edges"]), "semantic_entailment_verified": False}


def matching_nodes(graph, selector):
    selected = set()
    for n in graph["nodes"]:
        names = [n["id"], n["source_id"] + ":" + n["key"], n["label"]] + [a["label"] for a in n["aliases"]]
        if selector in names:
            selected.add(n["id"])
    return selected


def select_nodes(graph, selector):
    selected = {canonical(graph, nid) for nid in matching_nodes(graph, selector)}
    return {n["id"] for n in graph["nodes"] if canonical(graph, n["id"]) in selected}


def query(graph, request, input_root=None):
    limits = {"max_nodes": 200, "max_edges": 500, "max_evidence": 1000, "max_scan": 50000, "max_bytes": 256000}
    hard_limits = {"max_nodes": 2000, "max_edges": 5000, "max_evidence": 10000, "max_scan": 500000, "max_bytes": 2000000}
    supplied_limits = request.get("limits", {})
    require(isinstance(supplied_limits, dict) and set(supplied_limits) <= set(limits), "Invalid query limits")
    limits.update(supplied_limits)
    for name, value in limits.items():
        require(type(value) is int and 1 <= value <= hard_limits[name], f"Invalid query limit: {name}")
    scan_count = len(graph["nodes"]) + len(graph["edges"]) + len(graph["alignments"])
    require(scan_count <= limits["max_scan"], "query_limit_exceeded: max_scan; narrow the graph or explicitly raise limits")
    validate_graph(graph)
    verification = verify_sources(graph, input_root) if input_root is not None else {"status": "snapshot_only", "reason": "Original files were not reopened; pass --input-root for current-source verification"}
    kind = request["kind"]
    selected, edges, aligns = set(), [], []
    merge_links = {}
    for alignment in sorted(graph["alignments"], key=lambda a: a["id"]):
        if alignment["decision"] == "merge":
            merge_links.setdefault(alignment["left"], []).append((alignment["right"], alignment))
            merge_links.setdefault(alignment["right"], []).append((alignment["left"], alignment))

    def alignment_proof(left, right):
        """Explain an identity jump with actual merge records, including transitive links."""
        nonlocal scan_count
        if left == right:
            return []
        root = canonical(graph, left)
        require(root == canonical(graph, right), "Missing alignment proof between distinct concepts")
        queue, visited = deque([(left, [])]), {left}
        while queue:
            current, proof = queue.popleft()
            for neighbor, alignment in merge_links.get(current, []):
                scan_count += 1
                require(scan_count <= limits["max_scan"], "query_limit_exceeded: max_scan during alignment proof")
                if neighbor in visited or canonical(graph, neighbor) != root:
                    continue
                route = proof + [alignment]
                if neighbor == right:
                    return route
                visited.add(neighbor)
                queue.append((neighbor, route))
        raise Invalid("Missing alignment proof for concept redirect")

    filters = request.get("filters", {})
    require(set(filters) <= {"type", "source_id", "polarity", "attribution", "evidence_strength", "conditions"}, "Unsupported query filter")
    def accepts(e):
        for key, value in filters.items():
            if key == "conditions":
                if any(e["conditions"].get(k) != v for k, v in value.items()):
                    return False
            elif e[key] != value:
                return False
        return True
    if kind == "neighborhood":
        selected = select_nodes(graph, request["entity"])
        seeds = matching_nodes(graph, request["entity"])
        for nid in sorted(selected - seeds):
            seed = next(s for s in sorted(seeds) if canonical(graph, s) == canonical(graph, nid))
            unique_extend(aligns, alignment_proof(seed, nid))
        direction = request.get("direction", "both")
        require(direction in ("in", "out", "both"), "Invalid direction")
        edges = [e for e in graph["edges"] if accepts(e) and
                 ((direction in ("out", "both") and e["from"] in selected) or
                  (direction in ("in", "both") and e["to"] in selected))]
    elif kind == "relations":
        edges = [e for e in graph["edges"] if accepts(e)]
    elif kind == "cross_source":
        groups = {}
        for n in graph["nodes"]:
            groups.setdefault(canonical(graph, n["id"]), []).append(n)
        for group in groups.values():
            if len({n["source_id"] for n in group}) > 1:
                selected.update(n["id"] for n in group)
        aligns = list(graph["alignments"])
        for a in aligns:
            selected.update((a["left"], a["right"]))
        edges = [e for e in graph["edges"] if accepts(e) and (e["from"] in selected or e["to"] in selected)]
    elif kind == "path":
        start, target = matching_nodes(graph, request["from"]), matching_nodes(graph, request["to"])
        hops = request.get("max_hops", 3)
        require(isinstance(hops, int) and 1 <= hops <= 8, "max_hops must be 1..8")
        frontier = deque((n, [], n) for n in sorted(start))
        targets = {canonical(graph, n) for n in target}
        seen = set()
        adjacency = {}
        for edge in graph["edges"]:
            if accepts(edge):
                adjacency.setdefault(canonical(graph, edge["from"]), []).append(edge)
        while frontier:
            current, path, seed = frontier.popleft()
            current_root = canonical(graph, current)
            if current_root in targets:
                edges = path
                destination = current if current in target else next(n for n in sorted(target) if canonical(graph, n) == current_root)
                selected.update((seed, destination))
                position = seed
                for edge in path:
                    unique_extend(aligns, alignment_proof(position, edge["from"]))
                    position = edge["to"]
                unique_extend(aligns, alignment_proof(position, destination))
                break
            if current_root in seen or len(path) >= hops:
                continue
            seen.add(current_root)
            for e in adjacency.get(current_root, []):
                scan_count += 1
                require(scan_count <= limits["max_scan"], "query_limit_exceeded: max_scan during path search")
                frontier.append((e["to"], path + [e], seed))
    else:
        raise Invalid(f"Unsupported query kind: {kind}")
    for e in edges:
        selected.update((e["from"], e["to"]))
    for alignment in aligns:
        selected.update((alignment["left"], alignment["right"]))
    nodes = [n for n in graph["nodes"] if n["id"] in selected]
    require(len(nodes) <= limits["max_nodes"], "query_limit_exceeded: max_nodes; narrow the query")
    require(len(edges) <= limits["max_edges"], "query_limit_exceeded: max_edges; narrow the query")
    evidence = []
    for obj in nodes + edges + aligns:
        unique_extend(evidence, obj["evidence"])
        require(len(evidence) <= limits["max_evidence"], "query_limit_exceeded: max_evidence; narrow the query")
    uncertainty = ["Quote membership and graph integrity checked; semantic entailment requires Agent review.",
                   "Empty result means no match in the extracted graph, not absence in science."]
    if kind == "path":
        uncertainty.append("A path is not a causal/transitive conclusion; inspect each source and condition.")
    if any(e["polarity"] != "positive" or e["attribution"] in ("cited", "hypothesis") for e in edges):
        uncertainty.append("Negative, uncertain, cited or hypothetical assertions present; do not promote to direct findings.")
    if input_root is not None:
        verification = verify_sources(graph, input_root)
    else:
        uncertainty.append(verification["reason"])
    result = {"request": request, "status": "matched" if nodes or edges else "no_match", "complete": True,
            "subgraph": {"nodes": nodes, "edges": edges, "alignments": aligns,
                         "redirects": {k: v for k, v in graph["redirects"].items() if k in selected and v in selected}},
            "evidence": evidence, "uncertainty": graph["uncertainty"] + uncertainty,
            "source_verification": verification, "bounds": {"limits": limits, "scanned_items": scan_count}}
    require(len(json.dumps(result, ensure_ascii=False).encode("utf-8")) <= limits["max_bytes"], "query_limit_exceeded: max_bytes; narrow the query")
    return result


def export(graph, directory):
    validate_graph(graph)
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    write(out / "graph.json", graph)
    for kind in ("nodes", "edges"):
        columns = (["id", "source_id", "label", "type", "level", "evidence", "aliases"] if kind == "nodes" else
                   ["id", "from", "to", "type", "source_id", "conditions", "attribution", "polarity", "evidence_strength", "evidence"])
        with (out / (kind + ".csv")).open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            for item in graph[kind]:
                writer.writerow({k: json.dumps(item[k], ensure_ascii=False) if isinstance(item[k], (list, dict)) else item[k] for k in columns})
    ns = "http://graphml.graphdrawing.org/xmlns"
    ET.register_namespace("", ns)
    root = ET.Element("{" + ns + "}graphml")
    ET.SubElement(root, "{" + ns + "}key", {"id": "record", "for": "all", "attr.name": "record", "attr.type": "string"})
    g = ET.SubElement(root, "{" + ns + "}graph", {"id": "literature", "edgedefault": "directed"})
    for item in graph["nodes"]:
        el = ET.SubElement(g, "{" + ns + "}node", {"id": item["id"]})
        ET.SubElement(el, "{" + ns + "}data", {"key": "record"}).text = json.dumps(item, ensure_ascii=False)
    for item in graph["edges"]:
        el = ET.SubElement(g, "{" + ns + "}edge", {"id": item["id"], "source": item["from"], "target": item["to"]})
        ET.SubElement(el, "{" + ns + "}data", {"key": "record"}).text = json.dumps(item, ensure_ascii=False)
    ET.ElementTree(root).write(out / "graph.graphml", encoding="utf-8", xml_declaration=True)
    write(out / "alignment-audit.json", {"alignments": graph["alignments"], "redirects": graph["redirects"], "changes": graph["changes"]})


def finalize(case, graph, queries, payload, workflow_out=None, input_root=None):
    validate_graph(graph)
    require("case_id" in case and "output_contract" in case, "Missing input contract")
    contract = case["output_contract"]
    is_schema = schema_contract(contract)
    fields = skeleton(contract)
    supplied = {k: v for k, v in payload.items() if k != "semantic_review" or k in fields}
    # Schema optional fields may be absent; inserting null can violate their type.
    # Required fields and composed schemas are checked by the actual validator.
    result = copy.deepcopy(supplied) if is_schema else merge_fields(fields, supplied)
    result["case_id"] = case["case_id"]
    actual = [query(graph, q["request"] if "request" in q else q, input_root) for q in queries]
    missing = []
    def check_nulls(obj, prefix=""):
        for k, v in obj.items():
            if v is None:
                missing.append(prefix + k)
            elif isinstance(v, dict):
                check_nulls(v, prefix + k + ".")
    check_nulls(result)
    uncertainty = list(graph["uncertainty"])
    verification = verify_sources(graph, input_root) if input_root is not None else {"status": "snapshot_only", "reason": "Final result did not reopen original sources"}
    if input_root is None:
        uncertainty.append(verification["reason"])
    if missing:
        uncertainty.append({"unfilled_contract_fields": missing})
    if len(actual) < 3:
        uncertainty.append("Fewer than three executed queries")
    if len(graph["sources"]) < 2:
        uncertainty.append("Fewer than two independent papers; cross-paper coverage incomplete")
    review = payload.get("semantic_review", {})
    if not review.get("completed") or not review.get("notes"):
        uncertainty.append("Agent semantic review not documented")
    if not graph["nodes"]:
        uncertainty.append("No entities extracted")
    uncovered = {s["source_id"] for s in graph["sources"]} - {n["source_id"] for n in graph["nodes"]}
    if uncovered:
        uncertainty.append({"sources_without_entities": sorted(uncovered)})
    status = "partial" if uncertainty else "success"
    if status == "partial" and str(result.get("status", "")).lower() in ("success", "succeeded", "completed", "ok", "成功"):
        result["status"] = "部分完成" if result["status"] == "成功" else "partial"
    contract_validation = validate_output_contract(contract, result)
    workflow = {"status": status, "output_contract": case["output_contract"],
        "graph": graph, "queries": actual, "sources": graph["sources"], "uncertainty": uncertainty,
        "changes": graph["changes"], "semantic_review": review, "validation": validate_graph(graph), "source_verification": verification,
        "contract_validation": contract_validation}
    if workflow_out:
        write(workflow_out, workflow)
    if not is_schema:
        result["_workflow"] = workflow
    return result


def save_diagnostic(args, value):
    target = Path(getattr(args, "out", None) or getattr(args, "graph", "/app/work/graph.json"))
    directory = target if args.command == "export" else target.parent
    path = directory / (args.command + "-diagnostics.json")
    try:
        write(path, {"command": args.command, **value})
    except OSError as exc:
        print(json.dumps({"diagnostic_write_error": str(exc), "path": str(path)}, ensure_ascii=False), file=sys.stderr)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("inspect")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--task", help="Explicit task path; omitted: discover beside case.json, its parent, /app, or cwd")
    p.add_argument("--out", default="/app/output/result.json")
    p = sub.add_parser("prepare")
    p.add_argument("--input-root", default="/input")
    p.add_argument("--spec", required=True)
    p.add_argument("--out", default="/app/work/corpus.json")
    p = sub.add_parser("build")
    p.add_argument("--corpus", required=True)
    p.add_argument("--extraction", required=True)
    p.add_argument("--previous")
    p.add_argument("--out", default="/app/work/graph.json")
    p = sub.add_parser("query")
    p.add_argument("--graph", required=True)
    p.add_argument("--requests", required=True)
    p.add_argument("--input-root")
    p.add_argument("--out", default="/app/output/queries.json")
    p = sub.add_parser("verify-sources")
    p.add_argument("--graph", required=True)
    p.add_argument("--input-root", default="/input")
    p.add_argument("--out", default="/app/work/source-verification.json")
    p = sub.add_parser("validate")
    p.add_argument("--graph", required=True)
    p = sub.add_parser("export")
    p.add_argument("--graph", required=True)
    p.add_argument("--out", default="/app/output")
    p = sub.add_parser("finalize")
    p.add_argument("--case", default="/input/case.json")
    p.add_argument("--graph", required=True)
    p.add_argument("--queries", required=True)
    p.add_argument("--payload", required=True)
    p.add_argument("--input-root")
    p.add_argument("--out", default="/app/output/result.json")
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            value = inspect_case(args.case, args.task, args.out)
        elif args.command == "prepare":
            value = prepare(args.input_root, read(args.spec))
            write(args.out, value)
            value = {"sources": len(value["sources"]), "paragraphs": len(value["paragraphs"])}
        elif args.command == "build":
            value = build(read(args.corpus), read(args.extraction), read(args.previous) if args.previous else None)
            write(args.out, value)
            value = validate_graph(value)
        elif args.command == "query":
            graph = read(args.graph)
            value = [query(graph, q, args.input_root) for q in read(args.requests)]
            write(args.out, value)
            value = [{"kind": q["request"]["kind"], "status": q["status"], "edges": len(q["subgraph"]["edges"])} for q in value]
        elif args.command == "validate":
            value = validate_graph(read(args.graph))
        elif args.command == "verify-sources":
            value = verify_sources(read(args.graph), args.input_root)
            write(args.out, value)
        elif args.command == "export":
            export(read(args.graph), args.out)
            value = {"exported": args.out}
        else:
            case = read(args.case)
            checkpoint(case, args.out)
            workflow_path = Path(args.out).with_name("workflow.json")
            value = finalize(case, read(args.graph), read(args.queries), read(args.payload), workflow_path, args.input_root)
            write(args.out, value)
            value = {"case_id": value["case_id"], "status": read(workflow_path)["status"]}
        save_diagnostic(args, {"status": "ok"})
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        diagnostic = {"status": "error", "exception_type": type(exc).__name__, "error": str(exc),
                      "traceback": traceback.format_exc(),
                      "action": "Inspect diagnostics and correct input/mapping; the final result was not successfully regenerated"}
        if isinstance(exc, OutputContractError):
            diagnostic["validation_errors"] = exc.validation_errors
        path = save_diagnostic(args, diagnostic)
        print(json.dumps({**diagnostic, "diagnostics_path": str(path)}, ensure_ascii=False), file=sys.stderr)
        return 2 if isinstance(exc, (Invalid, KeyError, IndexError, TypeError, ValueError, OSError, ET.ParseError)) else 1


if __name__ == "__main__":
    sys.exit(main())
