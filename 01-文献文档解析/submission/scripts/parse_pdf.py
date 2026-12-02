"""Evidence-preserving PDF parser. No network or model calls."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import statistics
import time

from ocr_regions import OcrSession, page_regions


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)


def box(items):
    return [round(min(x['bbox'][0] for x in items), 3),
            round(min(x['bbox'][1] for x in items), 3),
            round(max(x['bbox'][2] for x in items), 3),
            round(max(x['bbox'][3] for x in items), 3)]


def segments(words):
    """Cluster baseline rows; large horizontal gaps create separate line fragments."""
    rows = []
    for word in sorted(words, key=lambda w: (w['bbox'][1], w['bbox'][0])):
        center = (word['bbox'][1] + word['bbox'][3]) / 2
        row = next((r for r in reversed(rows[-4:]) if abs(r[0] - center) <=
                    max(2, min(word['size'], statistics.median(w['size'] for w in r[1])) * .45)), None)
        if row is None:
            rows.append([center, [word]])
        else:
            row[1].append(word)
    result = []
    for _, row in rows:
        chunks = [[]]
        for w in sorted(row, key=lambda w: w['bbox'][0]):
            if chunks[-1] and w['bbox'][0] - chunks[-1][-1]['bbox'][2] > max(20, w['size'] * 2.2):
                chunks.append([])
            chunks[-1].append(w)
        for chunk in chunks:
            result.append({'bbox': box(chunk), 'text': ' '.join(w['text'] for w in chunk),
                           'word_ids': [w['id'] for w in chunk],
                           'size': statistics.median(w['size'] for w in chunk),
                           'font': Counter(w.get('font', '') for w in chunk).most_common(1)[0][0]})
    return result


def reading_order(blocks, width, depth=0):
    """Choose supported vertical whitespace, splitting flow at crossing lines.

    This is a geometric heuristic, never a claim that every layout is solved.
    """
    if len(blocks) < 6 or depth > 2:
        return sorted(blocks, key=lambda b: (b['bbox'][1], b['bbox'][0])), []
    low = min(b['bbox'][0] for b in blocks)
    high = max(b['bbox'][2] for b in blocks)
    candidates = []
    for i in range(20, 81):
        cut = low + (high - low) * i / 100
        left = [b for b in blocks if b['bbox'][2] <= cut - 3]
        right = [b for b in blocks if b['bbox'][0] >= cut + 3]
        cross = [b for b in blocks if b not in left and b not in right]
        if min(len(left), len(right)) < 3 or len(cross) > len(blocks) * .25:
            continue
        overlap = min(max(b['bbox'][3] for b in left), max(b['bbox'][3] for b in right)) - max(
            min(b['bbox'][1] for b in left), min(b['bbox'][1] for b in right))
        gap = min(b['bbox'][0] for b in right) - max(b['bbox'][2] for b in left)
        if overlap < 25 or gap < max(16, width * .025):
            continue
        score = min(len(left), len(right)) * 3 - len(cross) * 4 + min(gap, 55) / 10
        candidates.append((score, -abs(cut - (low + high) / 2), cut, left, right, cross))
    if not candidates:
        return sorted(blocks, key=lambda b: (b['bbox'][1], b['bbox'][0])), []
    _, _, cut, left, right, cross = max(candidates, key=lambda c: c[:2])
    ordered, decisions = [], [{'cut_x': round(cut, 3), 'method': 'gutter-with-spanning-bands',
                               'left_lines': len(left), 'right_lines': len(right),
                               'spanning_lines': len(cross), 'review_required': True}]
    pending = left + right
    for span in sorted(cross, key=lambda b: (b['bbox'][1], b['bbox'][0])) + [None]:
        before = [b for b in pending if span is None or b['bbox'][1] < span['bbox'][1]]
        for column in ([b for b in before if b['bbox'][2] <= cut],
                       [b for b in before if b['bbox'][2] > cut]):
            ordered_column, extra = reading_order(column, width / 2, depth + 1)
            ordered.extend(ordered_column)
            decisions.extend(extra)
        pending = [b for b in pending if b not in before]
        if span is not None:
            ordered.append(span)
    return ordered, decisions


def classify(block, body_size):
    text = block['text'].strip()
    if re.match(r'^(Figure|Fig\.?|Table|图|表)\s*[\d一二三四五]', text, re.I):
        return 'caption_candidate', None
    numbered = re.match(r'^(\d+(?:\.\d+)*)(?:\.?\s+)\S', text)
    if len(text) < 160 and (block['size'] >= body_size * 1.2 or
                            (numbered and ('bold' in block['font'].lower()))):
        return 'heading_candidate', min(6, numbered[1].count('.') + 1) if numbered else None
    if text.lower() in {'abstract', 'references', 'bibliography', '摘要', '参考文献'}:
        return 'heading_candidate', 1
    if re.search(r'[=∑∫√±≤≥]', text) and re.search(r'\(\d+[a-z]?\)\s*$', text):
        return 'equation_candidate', None
    return 'text', None


def table_records(page, page_id):
    tables = []
    for index, table in enumerate(page.find_tables(), 1):
        if len(table.rows) < 2:
            continue
        grid = table.extract()
        cells = []
        xs = sorted(set(x for cell in table.cells for x in (cell[0], cell[2])))
        ys = sorted(set(y for cell in table.cells for y in (cell[1], cell[3])))
        for r, row in enumerate(table.rows):
            for c, rect in enumerate(row.cells):
                if rect is None:
                    continue
                x0, y0, x1, y1 = rect
                cells.append({'row': r, 'column': c, 'bbox': list(rect),
                              'text': grid[r][c] if r < len(grid) and c < len(grid[r]) else None,
                              'row_span': sum(y0 <= y < y1 for y in ys),
                              'column_span': sum(x0 <= x < x1 for x in xs)})
        tables.append({'id': f'{page_id}-t{index:03}', 'bbox': list(table.bbox),
                       'grid': grid, 'cells': cells, 'method': 'pdfplumber-line-grid',
                       'review_required': True, 'cross_page_link': None})
    return tables


def mark_margins(pages):
    occurrences = defaultdict(set)
    for page in pages:
        for block in page['blocks']:
            if block['bbox'][1] < page['height']*.07 or block['bbox'][3] > page['height']*.93:
                key = re.sub(r'\d+', '#', block['text'].strip().lower())
                occurrences[key].add(page['page'])
    for page in pages:
        for block in page['blocks']:
            at_top = block['bbox'][1] < page['height']*.07
            at_bottom = block['bbox'][3] > page['height']*.93
            key = re.sub(r'\d+', '#', block['text'].strip().lower())
            if (at_top or at_bottom) and (len(occurrences[key]) >= 2 or re.fullmatch(r'\d+', block['text'].strip())):
                block['kind'] = 'header_candidate' if at_top else 'footer_candidate'
                block['excluded_from_body'] = True
        page['body_order'] = [b['id'] for b in page['blocks'] if not b.get('excluded_from_body')]


def parse(source, output, doc_id='d001', ocr='auto', language='eng', max_pages=80,
          render=True, anydoc=False, budget=600, max_ocr_units=100):
    start = time.monotonic()
    source, output = Path(source), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    doc = {'id': doc_id, 'source': str(source.resolve()), 'sha256': None, 'status': 'partial',
           'coordinate_system': 'PDF points; origin top-left; bbox=[x0,top,x1,bottom]; physical pages 1-based',
           'pages': [], 'errors': [], 'uncertainties': [], 'change_records': [],
           'artifacts': {'document': 'document.json', 'markdown': 'document.md', 'raw_chars': 'raw_chars.jsonl'}}
    write_json(output / 'document.json', doc)
    ocr_session = OcrSession(output, language, start + budget, max_units=max_ocr_units)
    try:
        import pdfplumber
        doc['parser'] = {'name': 'pdfplumber', 'version': pdfplumber.__version__}
        with source.open('rb') as stream:
            doc['sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
        with pdfplumber.open(source) as pdf, (output / 'raw_chars.jsonl').open('w', encoding='utf-8') as raw:
            doc['page_count'] = len(pdf.pages)
            for p, page in enumerate(pdf.pages[:max_pages], 1):
                if time.monotonic() - start > budget:
                    doc['errors'].append({'code': 'time_budget', 'next_page': p})
                    break
                page_id = f'{doc_id}-p{p:04}'
                record = {'page': p, 'id': page_id, 'width': page.width, 'height': page.height,
                          'blocks': [], 'words': [], 'tables': [], 'images': [], 'warnings': [],
                          'text_origin': 'native', 'preview': None, 'coverage': {}, 'ocr_blocks': []}
                doc['pages'].append(record)
                try:
                    chars = page.chars
                    char_ids = {}
                    for n, char in enumerate(chars, 1):
                        cid = f'{page_id}-c{n:06}'
                        char_ids[id(char)] = cid
                        raw.write(json.dumps({'id': cid, 'text': char['text'],
                                              'bbox': [char['x0'], char['top'], char['x1'], char['bottom']],
                                              'font': char['fontname'], 'size': char['size'],
                                              'upright': char.get('upright')}, ensure_ascii=False) + '\n')
                    raw.flush()
                    for n, word in enumerate(page.extract_words(return_chars=True, expand_ligatures=False), 1):
                        word_chars = word.get('chars', [])
                        record['words'].append({'id': f'{page_id}-w{n:05}', 'text': word['text'],
                                                'bbox': [word['x0'], word['top'], word['x1'], word['bottom']],
                                                'size': statistics.median(c['size'] for c in word_chars) if word_chars else 10,
                                                'font': word_chars[0]['fontname'] if word_chars else '',
                                                'char_ids': [char_ids[id(c)] for c in word_chars if id(c) in char_ids]})
                    record['images'] = [{'id': f'{page_id}-i{n:03}',
                                         'bbox': [im['x0'], im['top'], im['x1'], im['bottom']],
                                         'kind': 'raster_image'} for n, im in enumerate(page.images, 1)]
                    raw_text = ''.join(c['text'] for c in chars)
                    bad = '\ufffd' in raw_text or '(cid:' in raw_text
                    scan = not raw_text.strip() and bool(page.images)
                    if bad:
                        record['warnings'].append('suspicious_font_encoding; compare render; native text retained')
                    if any(not c.get('upright', True) for c in chars):
                        record['warnings'].append('rotated_text; reading order requires visual review')
                    need_render = render or (bool(page.images) and ocr != 'off') or ocr == 'always'
                    image_path = output / f'{page_id}.png'
                    if need_render:
                        try:
                            rendered = page.to_image(resolution=144)
                            rendered.save(image_path)
                            record['preview'] = image_path.name
                            record['preview_bbox'] = list(rendered.bbox)
                        except Exception as error:
                            record['warnings'].append(f'render_failed: {type(error).__name__}: {error}')
                    page_regions(page, record, image_path, ocr_session, ocr)
                    if scan and ocr == 'off':
                        record['warnings'].append('image_only_page; OCR disabled; content unresolved')
                    elif not raw_text.strip() and not scan:
                        record['warnings'].append('no_text; blank or vector-only page requires visual review')
                    try:
                        record['tables'] = table_records(page, page_id)
                    except Exception as error:
                        record['warnings'].append(f'table_detection_failed: {type(error).__name__}: {error}')
                    blocks, decisions = reading_order(segments(record['words']), page.width)
                    record['layout_decisions'] = decisions
                    median = statistics.median(w['size'] for w in record['words']) if record['words'] else 10
                    for n, block in enumerate(blocks, 1):
                        block['id'] = f'{page_id}-b{n:04}'
                        block['kind'], block['heading_level_candidate'] = classify(block, median)
                        block['page'] = p
                        block['text_origin'] = record['text_origin']
                        block['excluded_from_body'] = False
                    record['blocks'] = blocks
                    # Image OCR stays independent of native text and its column order.
                    for region in record.get('ocr_regions', []):
                        if region['kind'] != 'image':
                            continue
                        for n, block in enumerate(segments(region['words']), 1):
                            block.update(id=f"{region['id']}-b{n:04}", kind='image_text', page=p,
                                         text_origin='ocr', source_region_id=region['id'],
                                         source_image_ids=region['source_image_ids'], review_required=True)
                            record['ocr_blocks'].append(block)
                    assigned = [wid for b in blocks for wid in b['word_ids']]
                    captured_chars = {cid for w in record['words'] for cid in w['char_ids']}
                    record['coverage'] = {'native_char_count': len(chars), 'word_count': len(record['words']),
                                          'assigned_word_count': len(assigned), 'unique_assigned_words': len(set(assigned)),
                                          'unassigned_nonspace_chars': [char_ids[id(c)] for c in chars
                                                                      if c['text'].strip() and char_ids[id(c)] not in captured_chars]
                                          if record['text_origin'] == 'native' else [],
                                          'ocr_region_statuses': dict(Counter(r['status'] for r in record.get('ocr_regions', []))),
                                          'supplemental_ocr_word_count': sum(len(r['words']) for r in record.get('ocr_regions', []) if r['kind']=='image'),
                                          'meaning': 'count audit, not an accuracy score'}
                    if len(assigned) != len(set(assigned)) or len(assigned) != len(record['words']):
                        record['warnings'].append('word_coverage_mismatch')
                    if record['coverage']['unassigned_nonspace_chars']:
                        record['warnings'].append('native_chars_not_in_words; recover from raw_chars.jsonl')
                except Exception as error:
                    record['warnings'].append(f'page_failed: {type(error).__name__}: {error}')
                doc['ocr_coverage'] = ocr_session.summary()
                write_json(output / 'document.json', doc)
                page.close()
            if len(pdf.pages) > max_pages:
                doc['errors'].append({'code': 'page_limit', 'first_unprocessed_page': max_pages+1})
        mark_margins(doc['pages'])
        doc['change_records'] = [{'operation': 'geometric_reading_order', 'raw_preserved': True},
                                 {'operation': 'repeated_margin_candidates_excluded_from_body', 'deleted': False},
                                 {'operation': 'no_dehyphenation_or_unicode_normalization', 'raw_preserved': True}]
        if ocr_session.units:
            doc['change_records'].append({'operation': 'bounded_local_image_ocr',
                'native_evidence_preserved': True, 'mixed_page_ocr_channel': 'ocr_blocks',
                'preprocessing_and_coordinate_maps': 'pages[].ocr_regions[]',
                'deduplication': 'prepared pixel hash; every source occurrence retained'})
        for page in doc['pages']:
            for warning in page['warnings']:
                doc['uncertainties'].append({'page': page['page'], 'reason': warning})
        if anydoc:
            try:
                import anydoc as engine
                from importlib.metadata import version
                text = engine.to_markdown(str(source), ocr='reject')
                (output / 'anydoc.md').write_text(text, encoding='utf-8')
                doc['cross_check'] = {'engine': 'firecrawl-anydoc', 'version': version('firecrawl-anydoc'),
                                      'artifact': 'anydoc.md', 'characters': len(text), 'source_coordinates': False,
                                      'note': 'Separate text; never treated as coordinate-grounded evidence'}
            except Exception as error:
                doc['cross_check'] = {'status': 'failed', 'reason': f'{type(error).__name__}: {error}'}
        doc['status'] = 'partial' if doc['errors'] or doc['uncertainties'] else 'extracted'
    except Exception as error:
        doc['status'] = 'failed'
        doc['errors'].append({'code': type(error).__name__, 'message': str(error)})
    doc['elapsed_seconds'] = round(time.monotonic() - start, 3)
    text = [f'# {source.name}', '', 'Physical page numbers; blocks preserve extracted text. Candidate structure requires review.']
    for page in doc['pages']:
        text += ['', f'## Page {page["page"]}', '']
        for block in page['blocks']:
            label = ' [margin candidate]' if block.get('excluded_from_body') else ''
            text += [f'<!-- {block["id"]} bbox={block["bbox"]}{label} -->', block['text'], '']
        for table in page['tables']:
            text += [f'### Table candidate {table["id"]}', json.dumps(table['grid'], ensure_ascii=False), '']
        for region in page.get('ocr_regions', []):
            if region['kind'] != 'image':
                continue
            text += [f'### Image OCR {region["id"]} — {region["status"]}',
                     f'<!-- bbox={region["bbox"]}; derived OCR, separate from native body -->']
            if region.get('reason'):
                text += [region['reason']]
            for block in page['ocr_blocks']:
                if block['source_region_id'] == region['id']:
                    text += [f'<!-- {block["id"]} bbox={block["bbox"]} -->', block['text'], '']
    (output / 'document.md').write_text('\n'.join(text), encoding='utf-8')
    write_json(output / 'document.json', doc)
    return doc


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--output', required=True)
    parser.add_argument('--doc-id', default='d001')
    parser.add_argument('--ocr', choices=['auto', 'off', 'always'], default='auto')
    parser.add_argument('--language', default='eng')
    parser.add_argument('--max-pages', type=int, default=80)
    parser.add_argument('--no-render', action='store_true')
    parser.add_argument('--anydoc', action='store_true')
    parser.add_argument('--budget', type=float, default=600)
    parser.add_argument('--ocr-max-units', type=int, default=100)
    args = parser.parse_args()
    result = parse(args.source, args.output, args.doc_id, args.ocr, args.language,
                   args.max_pages, not args.no_render, args.anydoc, args.budget, args.ocr_max_units)
    print(json.dumps({'status': result['status'], 'pages': len(result['pages']), 'errors': result['errors']}))
    raise SystemExit(1 if result['status'] == 'failed' else 0)
