#!/usr/bin/env python3
"""Offline evidence checks and nanopublication export, not semantic extraction."""
from __future__ import annotations
import argparse
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import sys

VERSION = '1.1.0'
ROOT = Path(__file__).resolve().parents[1]
VOCAB = 'urn:evidence-nanopub:vocab:'
NP = 'http://www.nanopub.org/nschema#'
PROV = 'http://www.w3.org/ns/prov#'
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
DCT = 'http://purl.org/dc/terms/'


def load(path):
    def unique(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError(f'Duplicate JSON key: {key}')
            out[key] = value
        return out
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=unique,
                      parse_constant=lambda s: (_ for _ in ()).throw(ValueError(f'Invalid JSON {s}')))


def save(path, value):
    save_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def save_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(text, encoding='utf-8')
    temp.replace(path)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def same(a, b):
    return type(a) is type(b) and a == b


def note(code, path, detail):
    return {'code': code, 'path': path, 'detail': detail}


def schema_check(value, schema, path='$'):
    """Explicit JSON Schema subset; never claims full standard compliance."""
    errors = []
    if schema is False:
        return [note('SCHEMA_FALSE', path, 'Value is forbidden by the schema')]
    if not isinstance(schema, dict):
        return errors
    kinds = {'object': dict, 'array': list, 'string': str, 'boolean': bool,
             'integer': int, 'number': (int, float), 'null': type(None)}
    types = schema.get('type', [])
    types = [types] if isinstance(types, str) else types
    def iskind(t):
        return t in kinds and isinstance(value, kinds[t]) and not (t in ('integer', 'number') and isinstance(value, bool))
    if types and not any(iskind(t) for t in types):
        return [note('SCHEMA_TYPE', path, f'Expected {types}')]
    if 'enum' in schema and not any(same(value, x) for x in schema['enum']):
        errors.append(note('SCHEMA_ENUM', path, 'Value is outside allowed vocabulary'))
    if isinstance(value, dict):
        for key in schema.get('required', []):
            if key not in value:
                errors.append(note('SCHEMA_REQUIRED', path + '.' + key, 'Missing field'))
        props = schema.get('properties', {})
        for key, child in value.items():
            if key in props:
                errors.extend(schema_check(child, props[key], path + '.' + key))
            elif schema.get('additionalProperties') is False:
                errors.append(note('SCHEMA_EXTRA', path + '.' + key, 'Unexpected field'))
            elif isinstance(schema.get('additionalProperties'), dict):
                errors.extend(schema_check(child, schema['additionalProperties'], path + '.' + key))
    if isinstance(value, list):
        if len(value) < schema.get('minItems', 0):
            errors.append(note('SCHEMA_MIN_ITEMS', path, 'Array too short'))
        for i, child in enumerate(value):
            errors.extend(schema_check(child, schema.get('items', {}), f'{path}[{i}]'))
    if isinstance(value, str) and len(value.strip()) < schema.get('minLength', 0):
        errors.append(note('SCHEMA_MIN_LENGTH', path, 'Empty or short string'))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 'minimum' in schema and value < schema['minimum']:
            errors.append(note('SCHEMA_MINIMUM', path, 'Number below minimum'))
        if 'maximum' in schema and value > schema['maximum']:
            errors.append(note('SCHEMA_MAXIMUM', path, 'Number above maximum'))
    return errors


def unsupported_schema(schema, path='$'):
    supported = {'$schema', '$id', '$defs', 'title', 'description', 'type', 'required', 'properties',
                 'additionalProperties', 'items', 'enum', 'minLength', 'minItems', 'minimum', 'maximum', 'default'}
    found = []
    if isinstance(schema, dict):
        for key in schema:
            if key not in supported:
                found.append(path + '.' + key)
        for key, child in schema.get('properties', {}).items():
            found += unsupported_schema(child, path + '.' + key)
        if 'items' in schema:
            found += unsupported_schema(schema['items'], path + '[]')
        if isinstance(schema.get('additionalProperties'), dict):
            found += unsupported_schema(schema['additionalProperties'], path + '.*')
    return found


def contract_fields(contract):
    if isinstance(contract, list):
        return {x if isinstance(x, str) else x['name']: {} for x in contract}
    if isinstance(contract, dict):
        if 'properties' in contract or contract.get('type') == 'object':
            return {k: contract.get('properties', {}).get(k, {}) for k in
                    dict.fromkeys([*contract.get('properties', {}), *contract.get('required', [])])}
        if isinstance(contract.get('fields'), list):
            return contract_fields(contract['fields'])
        if isinstance(contract.get('required_fields'), list):
            result = contract_fields(contract['required_fields'])
            result.update({k: {} for k in contract if k not in ('required_fields', 'description')})
            return result
        return {k: template_schema(v) for k, v in contract.items()}
    if contract is None:
        return {k: {} for k in ('case_id', 'status', 'main_result', 'sources', 'uncertainty', 'change_records')}
    raise ValueError('Unsupported output_contract shape; Agent must interpret it explicitly')


def template_schema(value):
    # A template object's keys describe output shape; scalar descriptions are not answers.
    if isinstance(value, dict):
        return {'type': 'object', 'properties': {k: template_schema(v) for k, v in value.items()}}
    return {}


def skeleton(schema):
    if isinstance(schema, dict) and (schema.get('type') == 'object' or 'properties' in schema):
        props = schema.get('properties', {})
        return {k: skeleton(props.get(k, {})) for k in dict.fromkeys([*props, *schema.get('required', [])])}
    return None


def empty_paths(value, path):
    if value is None:
        return [path]
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in empty_paths(v, path + '.' + k)]
    return []


def merge(base, actual):
    if isinstance(base, dict) and isinstance(actual, dict):
        out = copy.deepcopy(base)
        for key, value in actual.items():
            out[key] = merge(out.get(key), value)
        return out
    return copy.deepcopy(actual)


def init(case, output):
    if not isinstance(case, dict) or 'case_id' not in case:
        raise ValueError('case.json has no case_id; do not invent one')
    invalidate_exports(output, case['case_id'], 'partial', 'Processing not finished')
    contract = case.get('output_contract')
    fields = contract_fields(contract)
    result = {key: skeleton(value) for key, value in fields.items()}
    result['case_id'] = case['case_id']
    if 'status' in result:
        result['status'] = 'partial'
    if 'uncertainty' in result:
        result['uncertainty'] = ['Processing not finished; inspect validation.json']
    save(Path(output) / 'result.json', result)
    save(Path(output) / 'contract.snapshot.json', contract)
    save(Path(output) / 'validation.json', {'status': 'partial', 'errors': [], 'warnings': [
        note('NOT_FINISHED', '$', 'Material reading and semantic extraction still required')]})
    return result


def invalidate_exports(output, case_id, status, reason):
    """Replace this tool's previous exports before starting or reporting a failed run."""
    output = Path(output)
    save_text(output / 'nanopublications.nq', '')
    save(output / 'nanopublications.json', {'schema_version': VERSION, 'case_id': case_id,
         'status': status, 'assertions': [], 'candidate_assertions': [], 'sources': [],
         'uncertainty': [reason], 'change_records': []})


def text_units(text):
    units = []
    page_offset = 0
    for page_no, page in enumerate(text.split('\f'), 1):
        paragraph = 0
        for m in re.finditer(r'\S[\s\S]*?(?=\n[ \t]*\n|\Z)', page):
            content = m.group().rstrip()
            if not content:
                continue
            paragraph += 1
            start = page_offset + m.start()
            units.append({'id': f'p{page_no}.para{paragraph}', 'page': page_no,
                          'paragraph': paragraph, 'text': content, 'char_start': start,
                          'char_end': start + len(content)})
        page_offset += len(page) + 1
    return units


def index(manifest_path, output):
    manifest_path = Path(manifest_path).resolve()
    manifest = load(manifest_path)
    sources, ids = [], set()
    for entry in manifest['sources']:
        item = copy.deepcopy(entry)
        sid = item['id']
        if not isinstance(sid, str) or not sid.strip() or sid in ids:
            raise ValueError('Empty or duplicate source id')
        ids.add(sid)
        path = (manifest_path.parent / item['path']).resolve()
        original = (manifest_path.parent / item.get('origin_file', item['path'])).resolve()
        text = path.read_text(encoding='utf-8-sig')
        units = text_units(text)
        if not units:
            raise ValueError(f'No readable text for {sid}; OCR or material inspection required')
        item.update({'path': str(path), 'origin_file': str(original), 'text_sha256': digest(path),
                     'origin_sha256': digest(original), 'units': units})
        for key, default in [('title', None), ('authors', []), ('year', None), ('version', None),
                             ('identifiers', {}), ('metadata_missing', []), ('extraction', None)]:
            item.setdefault(key, copy.deepcopy(default))
        for key in ('title', 'authors', 'year', 'version', 'identifiers', 'extraction'):
            if not item[key]:
                item['metadata_missing'].append(f'{key}: not reported or not supplied')
        sources.append(item)
    save(output, {'schema_version': VERSION, 'sources': sources})


def validate_sources(bundle):
    errors, warnings, by_id = [], [], {}
    if not isinstance(bundle, dict) or not isinstance(bundle.get('sources'), list):
        return [note('SOURCES_SHAPE', '$.sources', 'Expected sources array')], warnings, by_id
    for i, source in enumerate(bundle['sources']):
        path = f'$.sources[{i}]'
        if not isinstance(source, dict) or not isinstance(source.get('id'), str):
            errors.append(note('SOURCE_ID', path, 'Missing string source id'))
            continue
        sid = source['id']
        if sid in by_id:
            errors.append(note('DUPLICATE_SOURCE_ID', path, sid))
            continue
        by_id[sid] = source
        try:
            if digest(source['path']) != source['text_sha256'] or digest(source['origin_file']) != source['origin_sha256']:
                errors.append(note('SOURCE_CHANGED', path, 'Source hash mismatch; re-read and re-index'))
            actual = text_units(Path(source['path']).read_text(encoding='utf-8-sig'))
            if source['units'] != actual:
                errors.append(note('INDEX_CHANGED', path, 'Indexed positions or text differ from actual file'))
        except (KeyError, TypeError, OSError, UnicodeError) as exc:
            errors.append(note('SOURCE_UNAVAILABLE', path, str(exc)))
        if source.get('metadata_missing'):
            warnings.append(note('METADATA_MISSING', path, '; '.join(source['metadata_missing'])))
    return errors, warnings, by_id


def validate_claims(case, claims, sources):
    errors = schema_check(claims, load(ROOT / 'references' / 'schema.json'))
    warnings, valid = [], []
    if not isinstance(claims, dict):
        return errors, warnings, valid
    if not same(case.get('case_id'), claims.get('case_id')):
        errors.append(note('CASE_ID_MISMATCH', '$.case_id', 'Keep original value and type'))
    ids, keys = set(), set()
    for i, item in enumerate(claims.get('assertions', []) if isinstance(claims.get('assertions'), list) else []):
        path = f'$.assertions[{i}]'
        local = [e for e in errors if e['path'].startswith(path + '.') or e['path'] == path]
        if local:
            continue
        aid = item['id']
        if aid in ids:
            errors.append(note('DUPLICATE_ASSERTION_ID', path, aid))
            continue
        ids.add(aid)
        key = canon({k: item[k] for k in ('subject', 'relation', 'object', 'qualifiers', 'polarity', 'modality')})
        if key in keys:
            warnings.append(note('DUPLICATE_CLAIM', path, 'Review duplicate proposition and merge its evidence'))
        keys.add(key)
        checked = copy.deepcopy(item)
        for j, evidence in enumerate(checked['evidence']):
            ep = path + f'.evidence[{j}]'
            source = sources.get(evidence['source_id'])
            if source is None:
                local.append(note('UNKNOWN_SOURCE', ep, evidence['source_id']))
                continue
            unit = next((u for u in source.get('units', []) if u['id'] == evidence['unit_id']), None)
            if unit is None:
                local.append(note('UNKNOWN_UNIT', ep, evidence['unit_id']))
                continue
            quote, text = evidence['quote'], unit['text']
            hits = [m.start() for m in re.finditer('(?=' + re.escape(quote) + ')', text)]
            start, end = evidence.get('char_start'), evidence.get('char_end')
            if start is not None or end is not None:
                if type(start) is not int or type(end) is not int or not (0 <= start < end <= len(text)) or text[start:end] != quote:
                    local.append(note('QUOTE_OFFSET_MISMATCH', ep, 'Explicit span does not select quote'))
                    continue
            elif len(hits) != 1:
                local.append(note('QUOTE_NOT_FOUND' if not hits else 'QUOTE_AMBIGUOUS', ep,
                                  'Provide one exact contiguous quote and unambiguous position'))
                continue
            else:
                start, end = hits[0], hits[0] + len(quote)
            locator = evidence.get('locator', {})
            if any(k in locator and locator[k] != unit[k] for k in ('page', 'paragraph')):
                local.append(note('LOCATOR_MISMATCH', ep, 'Supplied page/paragraph conflicts with indexed unit'))
                continue
            evidence['resolved_locator'] = {'page': unit['page'], 'paragraph': unit['paragraph'],
                'char_start': start, 'char_end': end, 'text_char_start': unit['char_start'] + start,
                'text_char_end': unit['char_start'] + end}
        review = item['review']
        if item['status'] == 'accepted':
            if not item['evidence'] or not any(e['role'] == 'supports' for e in item['evidence']):
                local.append(note('NO_SUPPORT', path, 'Accepted claim needs supporting evidence'))
            if any(e['role'] == 'contradicts' for e in item['evidence']):
                local.append(note('CONFLICT_ACCEPTED', path, 'Resolve contradiction or mark contradicted/uncertain'))
            if not review['atomic'] or not review['scope_preserved'] or review['entailment'] != 'supported':
                local.append(note('REVIEW_NOT_ACCEPTED', path, 'Atomicity, scope and direct support must pass Agent review'))
        if item['status'] != 'accepted' and not item['uncertainty']:
            local.append(note('MISSING_LIMITATION', path, 'Non-accepted claim must explain its limitation'))
        if re.search(r'\b(and|or)\b|以及|并且|且', item['text'], re.I):
            warnings.append(note('ATOMICITY_REVIEW', path, 'Conjunction needs semantic review; not automatically a defect'))
        errors.extend(local)
        if not local:
            valid.append(checked)
    return errors, warnings, valid


def literal(value):
    # N-Triples string escaping (JSON \b and \f are not legal N-Triples escapes).
    text = str(value)
    out = ''
    for c in text:
        out += {'\\': '\\\\', '"': '\\"', '\n': '\\n', '\r': '\\r', '\t': '\\t'}.get(
            c, f'\\u{ord(c):04X}' if ord(c) < 32 or ord(c) == 127 else c)
    return '"' + out + '"'


def rdf_export(case_id, assertions, sources, timestamp):
    lines = []
    def triple(s, p, o, graph, iri=False):
        lines.append(f'<{s}> <{p}> ' + (f'<{o}>' if iri else literal(o)) + f' <{graph}> .')
    for item in assertions:
        if item['status'] != 'accepted':
            continue
        provenance_identity = {ev['source_id']: {k: v for k, v in sources[ev['source_id']].items()
                               if k != 'units'} for ev in item['evidence']}
        token = hashlib.sha256(canon([VERSION, case_id, item, provenance_identity, timestamp]).encode()).hexdigest()
        uri = 'urn:evidence-nanopub:sha256:' + token
        head, assertion, provenance, pubinfo = [uri + ':' + x for x in ('head', 'assertion', 'provenance', 'pubinfo')]
        triple(uri, RDF + 'type', NP + 'Nanopublication', head, True)
        for predicate, graph in [('hasAssertion', assertion), ('hasProvenance', provenance), ('hasPublicationInfo', pubinfo)]:
            triple(uri, NP + predicate, graph, head, True)
        claim_uri = uri + ':claim'
        triple(claim_uri, RDF + 'type', VOCAB + 'Claim', assertion, True)
        for key in ('text', 'subject', 'relation', 'relation_label', 'object', 'polarity', 'modality'):
            triple(claim_uri, VOCAB + key, item[key], assertion)
        triple(claim_uri, VOCAB + 'qualifiersJSON', canon(item['qualifiers']), assertion)
        for j, evidence in enumerate(item['evidence']):
            source = sources[evidence['source_id']]
            source_uri = 'urn:evidence-nanopub:source:' + source['origin_sha256']
            ev_uri = uri + ':evidence:' + str(j)
            triple(assertion, PROV + 'wasDerivedFrom', source_uri, provenance, True)
            triple(assertion, VOCAB + 'evidence', ev_uri, provenance, True)
            triple(ev_uri, PROV + 'wasDerivedFrom', source_uri, provenance, True)
            triple(ev_uri, VOCAB + 'quote', evidence['quote'], provenance)
            triple(ev_uri, VOCAB + 'role', evidence['role'], provenance)
            triple(ev_uri, VOCAB + 'locatorJSON', canon({'unit_id': evidence['unit_id'], **evidence['resolved_locator'], 'supplied': evidence['locator']}), provenance)
            triple(source_uri, VOCAB + 'metadataJSON', canon({k: v for k, v in source.items() if k != 'units'}), provenance)
        triple(uri, DCT + 'created', timestamp, pubinfo)
        triple(uri, VOCAB + 'createdBySoftware', 'evidence-nanopub/' + VERSION, pubinfo)
        triple(uri, VOCAB + 'caseIdJSON', canon(case_id), pubinfo)
        triple(uri, VOCAB + 'reviewJSON', canon(item['review']), pubinfo)
        triple(uri, VOCAB + 'confidenceJSON', canon(item['confidence']), pubinfo)
        if 'evidence_review' in item:
            triple(uri, VOCAB + 'evidenceReviewJSON', canon(item['evidence_review']), pubinfo)
        triple(uri, VOCAB + 'publicationStatus', 'local unsigned export; not published', pubinfo)
    return '\n'.join(dict.fromkeys(lines)) + ('\n' if lines else '')


FACETS = ('subject', 'relation', 'object', 'quantities', 'conditions', 'polarity_modality')


def fingerprint(value):
    return hashlib.sha256(canon(value).encode('utf-8')).hexdigest()


def review_context(case, sources, task):
    if task is None:
        raise ValueError('Actual task file is required for a bound review')
    identity = [{k: v for k, v in source.items() if k not in ('path', 'origin_file', 'units')}
                for source in sources['sources']]
    return fingerprint({'case': case, 'task_sha256': digest(task),
                        'sources': sorted(identity, key=lambda source: source['id'])})


def review_template(case, sources, claims, task):
    """Prepare bindings and unresolved fields; never infer or approve scientific support."""
    return {'case_id': case['case_id'], 'input_fingerprint': review_context(case, sources, task),
            'coverage': {'scope': '', 'expected_minimum': None, 'reviewed_claim_ids': [],
                         'reviewed_units': [], 'omissions': [], 'complete': False, 'rationale': ''},
            'assertions': {item['id']: {'fingerprint': fingerprint(item), 'decision': 'pending',
                          'facets': {name: {'status': 'unresolved', 'evidence': [], 'reason': ''}
                                     for name in FACETS}} for item in claims['assertions']}}


def validate_review(case, sources, claims, review, task):
    errors, warnings, approved = [], [], {}
    coverage = {}
    if not isinstance(review, dict):
        return errors, [note('REVIEW_MISSING', '$', 'Bound evidence review and task coverage are required')], approved, coverage
    try:
        context = review_context(case, sources, task)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return errors, [note('REVIEW_TASK_UNAVAILABLE', '$', str(exc))], approved, coverage
    if not same(review.get('case_id'), case['case_id']) or review.get('input_fingerprint') != context:
        return [note('REVIEW_STALE', '$', 'Case, actual task or source version differs from the reviewed snapshot')], warnings, approved, coverage
    candidates = claims.get('assertions', []) if isinstance(claims, dict) else []
    if not isinstance(candidates, list):
        return errors, warnings, approved, coverage
    entries = review.get('assertions', {})
    entries = entries if isinstance(entries, dict) else {}
    for index, item in enumerate(candidates):
        if not isinstance(item, dict) or item.get('status') != 'accepted':
            continue
        aid = item.get('id')
        entry = entries.get(aid)
        path = f'$.review.assertions[{index}]'
        if not isinstance(entry, dict) or entry.get('fingerprint') != fingerprint(item):
            errors.append(note('CLAIM_REVIEW_STALE', path, 'Claim or evidence changed, or no matching review exists'))
            continue
        if entry.get('decision') != 'approved':
            warnings.append(note('CLAIM_REVIEW_PENDING', path, 'Claim has not passed the evidence review'))
            continue
        facets = entry.get('facets', {})
        evidence = item.get('evidence', [])
        evidence = evidence if isinstance(evidence, list) else []
        complete = isinstance(facets, dict)
        for name in FACETS:
            facet = facets.get(name) if isinstance(facets, dict) else None
            if not isinstance(facet, dict) or not isinstance(facet.get('reason'), str) or not facet['reason'].strip():
                complete = False
                continue
            refs = facet.get('evidence')
            if facet.get('status') == 'not_applicable' and name in ('quantities', 'conditions') and refs == []:
                continue
            if (facet.get('status') != 'supported' or not isinstance(refs, list) or not refs
                    or any(type(ref) is not int or not 0 <= ref < len(evidence)
                           or not isinstance(evidence[ref], dict)
                           or evidence[ref].get('role') not in ('supports', 'context') for ref in refs)):
                complete = False
        if complete:
            approved[aid] = {'input_fingerprint': context, **copy.deepcopy(entry)}
        else:
            errors.append(note('EVIDENCE_REVIEW_INCOMPLETE', path, 'Every applicable facet needs a reason and valid supporting/context evidence indices'))
    coverage = review.get('coverage', {})
    coverage = coverage if isinstance(coverage, dict) else {}
    actual_ids = [item.get('id') for item in candidates if isinstance(item, dict)]
    reviewed_ids = coverage.get('reviewed_claim_ids')
    valid_ids = (all(isinstance(x, str) for x in actual_ids)
                 and isinstance(reviewed_ids, list) and all(isinstance(x, str) for x in reviewed_ids)
                 and len(reviewed_ids) == len(actual_ids) and set(reviewed_ids) == set(actual_ids)
                 and len(set(reviewed_ids)) == len(reviewed_ids))
    available = {(source['id'], unit['id']) for source in sources['sources'] for unit in source.get('units', [])}
    visited = coverage.get('reviewed_units', [])
    valid_units = isinstance(visited, list) and bool(visited) and all(
        isinstance(unit, dict) and isinstance(unit.get('source_id'), str) and isinstance(unit.get('unit_id'), str)
        and (unit['source_id'], unit['unit_id']) in available for unit in visited)
    needed = {(ev.get('source_id'), ev.get('unit_id')) for item in candidates if isinstance(item, dict)
              for ev in (item.get('evidence', []) if isinstance(item.get('evidence'), list) else []) if isinstance(ev, dict)
              and isinstance(ev.get('source_id'), str) and isinstance(ev.get('unit_id'), str)}
    if valid_units:
        valid_units = needed.issubset({(unit['source_id'], unit['unit_id']) for unit in visited})
    minimum = coverage.get('expected_minimum')
    minimum_ok = minimum is None or type(minimum) is int and minimum >= 0 and len(candidates) >= minimum
    text_ok = all(isinstance(coverage.get(key), str) and coverage[key].strip() for key in ('scope', 'rationale'))
    if not (valid_ids and valid_units and minimum_ok and text_ok and coverage.get('complete') is True and coverage.get('omissions') == []):
        warnings.append(note('TASK_COVERAGE_INCOMPLETE', '$.review.coverage', 'Task scope, reviewed units/claims, minimum count or unresolved omissions are incomplete'))
    return errors, warnings, approved, coverage


def build(case, sources, claims, values, output, review=None, task=None):
    output = Path(output)
    init(case, output)
    se, sw, by_id = validate_sources(sources)
    ce, cw, valid = validate_claims(case, claims, by_id)
    errors, warnings = se + ce, sw + cw
    if se or any(e['code'] in ('CASE_ID_MISMATCH', 'DUPLICATE_ASSERTION_ID') for e in errors):
        valid = []  # Global identity or source integrity failure cannot yield an accepted RDF.
    re_errors, re_warnings, approved, coverage = ([], [], {}, {}) if se else validate_review(case, sources, claims, review, task)
    errors += re_errors
    warnings += re_warnings
    for item in valid:
        if item['status'] == 'accepted':
            if item['id'] in approved:
                item['evidence_review'] = approved[item['id']]
            else:
                item['status'] = 'uncertain'
                item['uncertainty'].append('Evidence review is absent, incomplete or stale; this claim is withheld from RDF')
    if not isinstance(values, dict):
        raise ValueError('contract values must be an object')
    if 'case_id' in values and not same(case['case_id'], values['case_id']):
        errors.append(note('CASE_ID_OVERRIDE', '$.case_id', 'Attempt to replace case_id rejected'))
    assertions = claims.get('assertions', []) if isinstance(claims, dict) else []
    uncertainty = list(claims.get('uncertainty', [])) if isinstance(claims, dict) and isinstance(claims.get('uncertainty'), list) else []
    if not assertions:
        uncertainty.append('No claims extracted; task remains unresolved')
    for item in valid:
        uncertainty.extend(item['uncertainty'])
    accepted = [a for a in valid if a['status'] == 'accepted']
    fields = contract_fields(case.get('output_contract'))
    unfilled = [k for k in fields if k not in values and k not in ('case_id', 'status', 'assertions', 'main_result', 'sources', 'uncertainty', 'change_records')]
    for key in unfilled:
        warnings.append(note('CONTRACT_UNFILLED', '$.' + key, 'Agent must map actual task result to this field'))
    changes = list(claims.get('change_records', [])) if isinstance(claims, dict) and isinstance(claims.get('change_records'), list) else []
    changes.append('Checked schema, source hashes, evidence offsets, bound review and task coverage; exported accepted claims only')
    source_records = sources.get('sources', []) if isinstance(sources, dict) else []
    auto = {'case_id': case['case_id'], 'status': 'partial', 'assertions': valid,
            'main_result': {'assertions': valid}, 'sources': source_records,
            'uncertainty': uncertainty, 'change_records': changes}
    result = {k: merge(skeleton(s), values.get(k, auto.get(k))) for k, s in fields.items()}
    result.update({k: v for k, v in values.items() if k not in result})
    result['case_id'] = case['case_id']
    for key in ('assertions', 'sources', 'change_records'):
        if key in result:
            if key in values and not same(values[key], auto[key]):
                errors.append(note('DERIVED_FIELD_OVERRIDE', '$.' + key, 'Use validated data; a contract value cannot replace this derived field'))
            result[key] = copy.deepcopy(auto[key])
    if isinstance(result.get('main_result'), dict):
        for key in ('assertions', 'sources'):
            if key in result['main_result']:
                if not same(result['main_result'][key], auto[key]):
                    errors.append(note('DERIVED_FIELD_OVERRIDE', '$.main_result.' + key, 'Use validated assertions/sources in the standard nested field'))
                result['main_result'][key] = copy.deepcopy(auto[key])
    if 'uncertainty' in values:
        if isinstance(values['uncertainty'], list) and all(isinstance(x, str) for x in values['uncertainty']):
            uncertainty.extend(values['uncertainty'])
        else:
            errors.append(note('UNCERTAINTY_SHAPE', '$.uncertainty', 'Additional limitations must be a string array'))
    for key, shape in fields.items():
        for path in empty_paths(result[key], '$.' + key):
            if key in unfilled:
                continue
            warnings.append(note('CONTRACT_UNFILLED', path, 'Null field requires explicit task-specific review'))
    contract = case.get('output_contract')
    is_schema = isinstance(contract, dict) and ('properties' in contract or contract.get('type') == 'object')
    if is_schema:
        unknown = unsupported_schema(contract)
        if unknown:
            warnings.append(note('CONTRACT_SCHEMA_PARTIAL', '$', 'Unsupported keywords: ' + ', '.join(unknown)))

    def finalize_state():
        limitations = list(dict.fromkeys([*uncertainty, *[f"{x['code']}: {x['path']}: {x['detail']}"
                          for x in errors + warnings if x['code'] != 'ATOMICITY_REVIEW']]))
        state = ('success' if assertions and len(accepted) == len(assertions) and not errors and not limitations
                 else 'partial' if valid else 'unable_to_determine')
        if 'status' in result:
            requested = values.get('status')
            # A task-specific status spelling remains an Agent mapping, never a validation verdict.
            builtin = ('success', 'partial', 'unable_to_determine', 'failed')
            result['status'] = (copy.deepcopy(requested) if 'status' in values
                                and not (isinstance(requested, str) and requested in builtin) else state)
        if 'uncertainty' in result:
            result['uncertainty'] = copy.deepcopy(limitations)
        return state, limitations

    state, limitations = finalize_state()
    if is_schema:
        errors.extend(schema_check(result, contract))
        state, limitations = finalize_state()
        # State changes can themselves invalidate a restricted status enum.
        for error in schema_check(result, contract):
            if error not in errors:
                errors.append(error)
        state, limitations = finalize_state()
    record = {'schema_version': VERSION, 'case_id': case['case_id'], 'status': state,
              'assertions': valid, 'candidate_assertions': assertions, 'sources': source_records,
              'coverage': coverage, 'uncertainty': limitations, 'change_records': changes}
    report = {'status': state, 'errors': errors, 'warnings': warnings,
              'candidate_count': len(assertions), 'accepted_export_count': len(accepted),
              'coverage': coverage, 'reviewed_accepted_count': len(accepted),
              'semantic_validation': 'Agent facet review bound to actual inputs; script checks bindings and references, not scientific truth'}
    timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
    save(output / 'nanopublications.json', record)
    save_text(output / 'nanopublications.nq', rdf_export(case['case_id'], valid, by_id, timestamp))
    save(output / 'validation.json', report)
    save(output / 'result.json', result)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'index', 'review-plan', 'build'):
        sub = subs.add_parser(name)
        sub.add_argument('--output', default={'index': '/app/work/sources.json',
                         'review-plan': '/app/work/review-plan.json'}.get(name, '/app/output'))
        if name == 'index':
            sub.add_argument('--manifest', required=True)
        else:
            sub.add_argument('--case', default='/input/case.json')
        if name in ('build', 'review-plan'):
            sub.add_argument('--sources', required=True)
            sub.add_argument('--claims', required=True)
            sub.add_argument('--task', help='Actual task.md; defaults to task_file next to case.json')
        if name == 'build':
            sub.add_argument('--values')
            sub.add_argument('--review', help='Agent-completed bound review, prepared with review-plan')
    args = parser.parse_args()
    case = None
    try:
        if args.command == 'index':
            index(args.manifest, args.output)
        elif args.command == 'init':
            case = load(args.case)
            init(case, args.output)
        else:
            # Persist partial before reading remaining files, including malformed inputs.
            case = load(args.case)
            if not isinstance(case, dict):
                raise ValueError('case.json must be an object')
            task = Path(args.task) if args.task else Path(args.case).resolve().parent / case.get('task_file', 'task.md')
            if args.command == 'review-plan':
                save(args.output, review_template(case, load(args.sources), load(args.claims), task))
                print(json.dumps({'status': 'review_required', 'output': args.output}))
                return 0
            init(case, args.output)
            report = build(case, load(args.sources), load(args.claims), load(args.values) if args.values else {}, args.output,
                           load(args.review) if args.review else None, task)
            print(json.dumps({'status': report['status'], 'errors': len(report['errors']), 'accepted': report['accepted_export_count']}))
            return 2 if report['errors'] else 0
        print(json.dumps({'status': 'ok', 'command': args.command}))
        return 0
    except (OSError, ValueError, KeyError, TypeError, UnicodeError) as exc:
        if args.command in ('init', 'build'):
            report = {'status': 'failed', 'errors': [note('RUNTIME_FAILURE', '$', str(exc))], 'warnings': []}
            invalidate_exports(args.output, case.get('case_id') if isinstance(case, dict) else None, 'failed', str(exc))
            save(Path(args.output) / 'validation.json', report)
            path = Path(args.output) / 'result.json'
            try:
                result = {key: skeleton(shape) for key, shape in contract_fields(case.get('output_contract')).items()} if isinstance(case, dict) else {}
            except (ValueError, KeyError, TypeError):
                result = {}
            result['case_id'] = case.get('case_id') if isinstance(case, dict) else None
            result['status'] = 'failed'
            result['uncertainty'] = [str(exc)]
            save(path, result)
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
