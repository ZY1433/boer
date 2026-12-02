"""Run actual case inputs, retain unknown contract fields, finalize reviewed values."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys
import time

from parse_pdf import write_json


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def schema_for(contract):
    """Support JSON Schema, field-descriptor mappings, fields/required_fields lists.

    Unknown descriptors remain fields with no invented type or value.
    """
    if isinstance(contract, dict):
        if 'properties' in contract or contract.get('type') == 'object' or '$schema' in contract:
            return copy.deepcopy(contract)
        if 'schema' in contract and isinstance(contract['schema'], dict):
            return copy.deepcopy(contract['schema'])
        if 'fields' in contract or 'required_fields' in contract:
            schema = schema_for(contract.get('fields', contract.get('required_fields')))
            required = contract.get('required_fields')
            if isinstance(required, list) and all(isinstance(x, str) for x in required):
                schema['required'] = required
                for key in required:
                    schema['properties'].setdefault(key, {})
            return schema
        props = {}
        for key, descriptor in contract.items():
            if isinstance(descriptor, dict):
                if any(k in descriptor for k in ('type','properties','$ref','enum','anyOf','oneOf','allOf')):
                    props[key] = copy.deepcopy(descriptor)
                elif set(descriptor) <= {'description','title','required','example','examples','default','notes'}:
                    props[key] = {'description': descriptor.get('description','')}
                else:
                    props[key] = schema_for(descriptor)
            else:
                props[key] = {}
        return {'type': 'object', 'properties': props, 'required': list(props)}
    if isinstance(contract, list):
        props = {}
        for field in contract:
            if isinstance(field, str):
                props[field] = {}
            elif isinstance(field, dict):
                key = field.get('name', field.get('key', field.get('field')))
                if not isinstance(key, str):
                    raise ValueError('Contract list object requires name/key/field')
                props[key] = {k: v for k, v in field.items() if k not in ('name','key','field')}
            else:
                raise ValueError('Unsupported contract field descriptor')
        return {'type': 'object', 'properties': props, 'required': list(props)}
    if contract is None:
        return {'type': 'object', 'properties': {}}
    raise ValueError('Unsupported output_contract; inspect actual contract before finalization')


def scaffold(schema):
    if 'properties' in schema or schema.get('type') == 'object':
        return {k: scaffold(v) for k, v in schema.get('properties', {}).items()}
    return None


def get_pointer(value, pointer):
    if pointer == '':
        return copy.deepcopy(value)
    if not pointer.startswith('/'):
        raise ValueError(f'JSON pointer must begin with /: {pointer}')
    for key in pointer[1:].split('/'):
        key = key.replace('~1', '/').replace('~0', '~')
        value = value[int(key)] if isinstance(value, list) else value[key]
    return copy.deepcopy(value)


def set_pointer(value, pointer, mapped):
    if not pointer.startswith('/'):
        raise ValueError('Target must be a non-root JSON pointer')
    keys = [k.replace('~1', '/').replace('~0', '~') for k in pointer[1:].split('/')]
    target = value
    for key in keys[:-1]:
        if isinstance(target, list):
            target = target[int(key)]
        else:
            if target.get(key) is None:
                target[key] = {}
            target = target[key]
    if isinstance(target, list):
        target[int(keys[-1])] = mapped
    else:
        target[keys[-1]] = mapped


def merge_values(base, values):
    for key, value in values.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge_values(base[key], value)
        else:
            base[key] = copy.deepcopy(value)


def null_paths(value, prefix=''):
    if value is None:
        return [prefix]
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in null_paths(v, prefix + '/' + k)]
    if isinstance(value, list):
        return [p for k, v in enumerate(value) for p in null_paths(v, prefix + '/' + str(k))]
    return []


def unresolved_fields(schema, value, prefix=''):
    """Inspect declared output fields, not legitimate nulls inside raw artifacts."""
    if value is None:
        allowed = schema.get('type', [])
        if allowed == 'null' or (isinstance(allowed, list) and 'null' in allowed):
            return []
        if 'enum' in schema and None in schema['enum']:
            return []
        return [prefix]
    if isinstance(value, dict):
        return [p for key, definition in schema.get('properties', {}).items()
                for p in unresolved_fields(definition, value.get(key), prefix + '/' + key)]
    if isinstance(value, list) and isinstance(schema.get('items'), dict):
        return [p for index, item in enumerate(value)
                for p in unresolved_fields(schema['items'], item, prefix + '/' + str(index))]
    return []


def check_contract(schema, value):
    # Refuse external schema resolution: documents cannot induce network reads.
    def references(node):
        if isinstance(node, dict):
            return [v for k, v in node.items() if k == '$ref'] + [r for v in node.values() for r in references(v)]
        if isinstance(node, list):
            return [r for v in node for r in references(v)]
        return []
    if any(not str(ref).startswith('#') for ref in references(schema)):
        return ['External $ref not resolved; supply a local expanded schema']
    try:
        import jsonschema
        validator = jsonschema.validators.validator_for(schema)
        validator.check_schema(schema)
        return [f'/{"/".join(str(p) for p in e.absolute_path)}: {e.message}'
                for e in validator(schema).iter_errors(value)]
    except ImportError:
        return ['jsonschema unavailable; full contract validation not performed']
    except Exception as error:
        return [f'Invalid contract: {type(error).__name__}: {error}']


def discover(case, base, explicit):
    strings = []
    def collect(value):
        if isinstance(value, str) and value.lower().endswith('.pdf'):
            strings.append(value)
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, dict):
            for item in value.values():
                collect(item)
    if explicit:
        strings = explicit
    else:
        for key in ('materials','files','input_files','documents','source_files','pdf','pdf_path','source','inputs'):
            collect(case.get(key))
    if not strings:
        return sorted(base.rglob('*.pdf'))
    paths = []
    for item in strings:
        path = Path(item)
        resolved = (path if path.is_absolute() else base / path).resolve()
        if resolved not in paths:
            paths.append(resolved)
    return paths


def build_result(case, payload, values=None, mappings=None):
    contract = case.get('output_contract')
    schema = schema_for(contract)
    result = scaffold(schema)
    if not isinstance(result, dict):
        raise ValueError('The top-level output contract must be an object')
    defaults = {'case_id': case.get('case_id'), 'status': payload['status'],
                'documents': payload['documents'], 'main_result': {'documents': payload['documents']},
                'sources': payload['sources'], 'evidence': payload['sources'],
                'uncertainty': payload['uncertainties'], 'uncertainties': payload['uncertainties'],
                'change_records': payload['change_records'], 'artifacts': payload['artifacts']}
    if not schema.get('properties'):
        result.update(defaults)
    else:
        for key in result:
            if key in defaults:
                if isinstance(result[key], dict) and isinstance(defaults[key], dict):
                    merge_values(result[key], defaults[key])
                else:
                    result[key] = defaults[key]
    if values:
        merge_values(result, values)
    for target, origin in (mappings or {}).items():
        set_pointer(result, target, get_pointer(payload, origin))
    result['case_id'] = case.get('case_id')
    validation = {'schema': schema, 'errors': check_contract(schema, result),
                  'null_paths': null_paths(result), 'original_output_contract': contract,
                  'unresolved_fields': unresolved_fields(schema, result),
                  'field_mapping': mappings or {}, 'note': 'Schema validity does not prove content accuracy'}
    return result, validation


def run(args):
    started = time.monotonic()
    output, work, case_path = Path(args.output).resolve(), Path(args.work).resolve(), Path(args.case).resolve()
    output.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    payload = {'status': 'partial', 'documents': [], 'sources': [], 'uncertainties': [],
               'change_records': [], 'artifacts': [], 'errors': [], 'review': None}
    try:
        case = read_json(case_path)
        if not isinstance(case, dict):
            raise ValueError('case.json must contain an object')
        if 'case_id' not in case:
            payload['errors'].append('case_id missing; no identifier invented')
        task_path = Path(args.task) if args.task else case_path.parent / 'task.md'
        task = task_path.read_text(encoding='utf-8-sig') if task_path.exists() else None
        if task is None:
            payload['uncertainties'].append({'reason': 'task.md missing; task completion needs review'})
        payload['task_file'] = str(task_path)
        payload['input_case'] = str(case_path)
        write_json(work / 'input-inspection.json', {'case': case, 'task': task})
        result, validation = build_result(case, payload)
        write_json(output / 'result.json', result)
        write_json(output / 'contract-check.json', validation)
        paths = discover(case, case_path.parent, args.pdf)
        if not paths:
            payload['errors'].append('missing_material: no PDF found')
        for index, path in enumerate(paths, 1):
            remaining = args.budget - (time.monotonic() - started)
            if remaining <= 5:
                payload['errors'].append(f'time_budget: unprocessed {path.name}')
                continue
            doc_id = f'd{index:03}'
            destination = output / doc_id
            command = [sys.executable, '-B', str(Path(__file__).with_name('parse_pdf.py')),
                       str(path), '--output', str(destination), '--doc-id', doc_id,
                       '--ocr', args.ocr, '--language', args.language,
                       '--max-pages', str(args.max_pages), '--budget', str(max(1, remaining-3)),
                       '--ocr-max-units', str(args.ocr_max_units)]
            if args.anydoc:
                command.append('--anydoc')
            if args.no_render:
                command.append('--no-render')
            try:
                completed = subprocess.run(command, capture_output=True, timeout=remaining)
                (work / f'{doc_id}-stdout.log').write_bytes(completed.stdout)
                (work / f'{doc_id}-stderr.log').write_bytes(completed.stderr)
                if completed.returncode:
                    payload['errors'].append(f'{doc_id}: parser exit {completed.returncode}; see work logs')
            except subprocess.TimeoutExpired:
                payload['errors'].append(f'{doc_id}: parser timeout; completed pages retained')
            doc_path = destination / 'document.json'
            if not doc_path.exists():
                payload['errors'].append(f'{doc_id}: no parser output')
                continue
            doc = read_json(doc_path)
            payload['documents'].append(doc)
            payload['sources'].append({'document_id': doc_id, 'path': str(path), 'sha256': doc['sha256'],
                                        'physical_pages': [p['page'] for p in doc['pages']],
                                        'evidence_index': f'{doc_id}/document.json'})
            payload['uncertainties'].extend({'document_id': doc_id, **u} for u in doc['uncertainties'])
            payload['errors'].extend({'document_id': doc_id, **e} for e in doc['errors'])
            payload['change_records'].extend({'document_id': doc_id, **c} for c in doc['change_records'])
            payload['artifacts'].append(f'{doc_id}/document.json')
            write_json(output / 'run.json', payload)
            result, validation = build_result(case, payload)
            write_json(output / 'result.json', result)
            write_json(output / 'contract-check.json', validation)
        payload['uncertainties'].append({'reason': 'agent_review_pending: inspect task, previews, reading order, and contract fields'})
        if not any(d.get('pages') for d in payload['documents']):
            payload['status'] = 'failed'
        result, validation = build_result(case, payload)
    except Exception as error:
        payload['status'] = 'failed'
        payload['errors'].append(f'{type(error).__name__}: {error}')
        result = {'case_id': locals().get('case', {}).get('case_id') if isinstance(locals().get('case'), dict) else None,
                  'status': 'failed', 'errors': payload['errors']}
        validation = {'errors': ['Case/contract initialization failed; inspect run.json']}
    payload['elapsed_seconds'] = round(time.monotonic()-started, 3)
    write_json(output / 'run.json', payload)
    write_json(output / 'result.json', result)
    write_json(output / 'contract-check.json', validation)
    print(json.dumps({'status': payload['status'], 'documents': len(payload['documents']),
                      'contract_errors': validation['errors']}, ensure_ascii=False))
    return 1 if payload['status'] == 'failed' else 0


def finalize(args):
    output = Path(args.output)
    case, payload = read_json(args.case), read_json(output / 'run.json')
    values = read_json(args.values) if args.values else {}
    mappings = read_json(args.field_map) if args.field_map else {}
    review = read_json(args.review) if args.review else {}
    pages = {p['id'] for d in payload['documents'] for p in d['pages']}
    reviewed = set(review.get('reviewed_pages', []))
    errors = []
    if not pages or pages - reviewed:
        errors.append('Visual review missing for pages: ' + ', '.join(sorted(pages-reviewed)))
    if reviewed - pages:
        errors.append('Review names unknown pages')
    if not review.get('task_checked'):
        errors.append('task_checked must confirm all actual task requirements reviewed')
    if payload['errors']:
        errors.append('Parsing/input errors remain; final status must be partial or failed')
    if not review.get('notes'):
        errors.append('Review notes with evidence locations required')
    pending = [u for u in payload['uncertainties'] if not str(u.get('reason','')).startswith('agent_review_pending')]
    # Warnings are preserved even after review. Caller may explicitly document how
    # every remaining warning was assessed, without rewriting raw extraction.
    if pending and not review.get('uncertainty_assessment'):
        errors.append('Document uncertainty_assessment before declaring success')
    payload['review'] = review
    payload['status'] = 'success' if not errors else ('failed' if not pages else 'partial')
    if not errors:
        payload['uncertainties'] = pending
    payload['change_records'].append({'operation': 'agent_finalize', 'review_file': args.review,
                                       'values_file': args.values, 'field_map': mappings,
                                       'raw_documents_unchanged': True})
    result, validation = build_result(case, payload, values, mappings)
    if result.get('status') == 'success' and errors:
        result['status'] = payload['status']
    validation['review_errors'] = errors
    if validation['errors'] or validation['unresolved_fields']:
        payload['status'] = 'partial'
        if 'status' in result and result['status'] == 'success':
            result['status'] = 'partial'
        validation['errors'] = check_contract(validation['schema'], result)
    if result.get('status') in ('partial', 'failed'):
        payload['status'] = result['status']
    # Preserve previous results without deleting evidence or silently overwriting history.
    n = 1
    while (output / f'result.before-finalize-{n}.json').exists():
        n += 1
    write_json(output / f'result.before-finalize-{n}.json', read_json(output / 'result.json'))
    write_json(output / 'result.json', result)
    write_json(output / 'contract-check.json', validation)
    write_json(output / 'run.json', payload)
    print(json.dumps({'status': payload['status'], 'review_errors': errors,
                      'contract_errors': validation['errors'], 'unresolved_fields': validation['unresolved_fields']}, ensure_ascii=False))
    return 0 if payload['status'] == 'success' else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='action', required=True)
    run_parser = subs.add_parser('run')
    run_parser.add_argument('--case', default='/input/case.json')
    run_parser.add_argument('--task')
    run_parser.add_argument('--output', default='/app/output')
    run_parser.add_argument('--work', default='/app/work')
    run_parser.add_argument('--pdf', action='append')
    run_parser.add_argument('--ocr', choices=['auto','off','always'], default='auto')
    run_parser.add_argument('--language', default='eng')
    run_parser.add_argument('--max-pages', type=int, default=80)
    run_parser.add_argument('--budget', type=float, default=650)
    run_parser.add_argument('--no-render', action='store_true')
    run_parser.add_argument('--anydoc', action='store_true')
    run_parser.add_argument('--ocr-max-units', type=int, default=100)
    final_parser = subs.add_parser('finalize')
    final_parser.add_argument('--case', default='/input/case.json')
    final_parser.add_argument('--output', default='/app/output')
    final_parser.add_argument('--values')
    final_parser.add_argument('--field-map')
    final_parser.add_argument('--review')
    args = parser.parse_args()
    return run(args) if args.action == 'run' else finalize(args)


if __name__ == '__main__':
    raise SystemExit(main())
