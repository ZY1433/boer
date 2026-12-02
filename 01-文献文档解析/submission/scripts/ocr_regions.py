"""Local image OCR adapted from the user's scoring-workbench OCR pipeline.

Ported concepts: preprocessing, occurrence-preserving deduplication, bounded
units and explicit coverage. No scoring filters, platform services or Windows
sandbox dependencies. PDF rendering has already applied image orientation.
"""
from collections import Counter
import csv
import hashlib
import io
import math
from pathlib import Path
import shutil
import subprocess
import time

PREPROCESS_VERSION = 'pdf-crop-grey-white-autocontrast-v1'
PIXEL_LIMIT = 40_000_000


def prepare_image(source, destination):
    from PIL import Image, ImageOps
    if source.width <= 0 or source.height <= 0 or source.width * source.height > PIXEL_LIMIT:
        raise ValueError('OCR raster exceeds pixel limit')
    original_size = list(source.size)
    # Orientation is determined by the rendered PDF, not embedded image EXIF.
    with source.copy() as oriented:
        oriented.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
        with oriented.convert('RGBA') as rgba, Image.new('RGB', oriented.size, 'white') as white:
            with rgba.getchannel('A') as alpha:
                white.paste(rgba, mask=alpha)
            with ImageOps.grayscale(white) as grey:
                scale = min(3, 2400 / max(grey.size))
                size = tuple(max(1, round(value * scale)) for value in grey.size)
                with grey.resize(size, Image.Resampling.LANCZOS) as enlarged:
                    with ImageOps.autocontrast(enlarged) as prepared:
                        prepared.save(destination, compress_level=1)
                        digest = hashlib.sha256(str(prepared.size).encode() + prepared.tobytes()).hexdigest()
    return {'version': PREPROCESS_VERSION, 'original_pixel_size': original_size,
            'pixel_size': list(size), 'sha256': digest,
            'operations': ['white_alpha_composite', 'grayscale', 'bounded_resize', 'autocontrast'],
            'orientation': 'as_rendered_in_pdf'}


def parse_words(tsv):
    """Keep all recognized symbols and confidence values, including uncertain ones."""
    words = []
    reader = csv.DictReader(io.StringIO(tsv), delimiter='\t')
    if not {'level','left','top','width','height','conf','text'} <= set(reader.fieldnames or []):
        raise ValueError('Malformed OCR TSV header; raw TSV retained')
    for row in reader:
        if row.get('level') != '5' or not (row.get('text') or '').strip():
            continue
        try:
            x, y, w, h = (int(row[k]) for k in ('left', 'top', 'width', 'height'))
            confidence = float(row['conf'])
            if not math.isfinite(confidence) or min(x, y, w, h) < 0:
                raise ValueError('invalid coordinates or confidence')
        except (KeyError, ValueError, TypeError) as error:
            raise ValueError('Malformed OCR word row; raw TSV retained') from error
        words.append({'text': row['text'], 'pixel_bbox': [x, y, x+w, y+h],
                      'confidence': confidence, 'uncertain': confidence < 65})
    return words


class OcrSession:
    def __init__(self, output, language, deadline, max_units=100, unit_timeout=15):
        if max_units < 0 or unit_timeout <= 0:
            raise ValueError('OCR limits must be nonnegative units and positive timeout')
        self.output, self.language = Path(output), language
        self.deadline, self.max_units, self.unit_timeout = deadline, max_units, unit_timeout
        self.cache, self.units = {}, []
        self.attempted, self.reused = 0, 0
        self.executable = shutil.which('tesseract')
        self.language_error = None
        self.languages_checked = False

    def languages(self):
        if self.languages_checked:
            return self.language_error
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            return 'deadline'
        self.languages_checked = True
        if not self.executable:
            self.language_error = 'Tesseract is unavailable'
            return self.language_error
        try:
            result = subprocess.run([self.executable, '--list-langs'], capture_output=True,
                                    timeout=min(8, remaining))
            available = set(result.stdout.decode('utf-8', 'replace').splitlines())
            if result.returncode:
                self.language_error = 'language_probe_failed'
            elif not set(self.language.split('+')) <= available:
                self.language_error = 'language_unavailable: ' + self.language
        except (OSError, subprocess.TimeoutExpired):
            self.language_error = 'language_probe_failed'
        return self.language_error

    def recognize(self, raster, region, mode, psm):
        region.update(status='selected', words=[], language=self.language, psm=psm)
        self.units.append(region)
        if mode == 'off':
            region.update(status='omitted', reason='ocr_disabled')
            return
        if self.deadline <= time.monotonic():
            region.update(status='omitted', reason='deadline')
            return
        problem = self.languages()
        if problem:
            region.update(status='unavailable', reason=problem)
            return
        if raster is None:
            region.update(status='failed', reason='page_render_unavailable')
            return
        try:
            pixel_box = region['raster_crop_bbox']
            with raster.crop(pixel_box) as cropped:
                input_name = region['id'] + '-ocr-input.png'
                prepared = prepare_image(cropped, self.output / input_name)
            region['preprocessing'] = prepared
            region['input_image'] = input_name
            width, height = prepared['pixel_size']
            x0, y0, x1, y1 = region['bbox']
            sx, sy = (x1-x0)/width, (y1-y0)/height
            region['transform'] = {'scale_to_points': [sx, sy], 'offset_points': [x0, y0],
                                   'pixel_size': [width, height], 'origin': 'top-left'}
            key = (prepared['sha256'], self.language, psm, PREPROCESS_VERSION)
            if key in self.cache:
                cached = self.cache[key]
                region['reused_from'] = cached['unit_id']
                self.reused += 1
            else:
                if self.attempted >= self.max_units:
                    region.update(status='omitted', reason='unit_limit')
                    return
                remaining = self.deadline - time.monotonic()
                if remaining <= 0:
                    region.update(status='omitted', reason='deadline')
                    return
                self.attempted += 1
                result = subprocess.run([self.executable, str(self.output / input_name), 'stdout',
                                         '-l', self.language, '--psm', str(psm), 'tsv'],
                                        capture_output=True, timeout=min(self.unit_timeout, remaining))
                tsv_name = region['id'] + '-ocr.tsv'
                tsv = result.stdout.decode('utf-8', 'replace')
                (self.output / tsv_name).write_text(tsv, encoding='utf-8')
                region['tsv'] = tsv_name
                if result.returncode:
                    region.update(status='failed', reason='ocr_process_failed',
                                  detail=result.stderr.decode('utf-8', 'replace')[:800])
                    return
                raw_words = parse_words(tsv)
                if any(w['pixel_bbox'][2] > width or w['pixel_bbox'][3] > height for w in raw_words):
                    raise ValueError('OCR word lies outside prepared raster')
                cached = {'unit_id': region['id'], 'words': raw_words, 'tsv': tsv_name}
                self.cache[key] = cached
            region['tsv'] = cached['tsv']
            for index, word in enumerate(cached['words'], 1):
                a, b, c, d = word['pixel_bbox']
                region['words'].append({**word, 'id': f"{region['id']}-w{index:05}",
                    'bbox': [x0+a*sx, y0+b*sy, x0+c*sx, y0+d*sy],
                    'size': (d-b)*sy, 'font': 'OCR', 'char_ids': [],
                    'source_region_id': region['id'], 'text_origin': 'ocr'})
            region['status'] = 'readable' if region['words'] else 'unreadable'
            if not region['words']:
                region['reason'] = 'no_recognized_text'
            region['review_required'] = True
        except subprocess.TimeoutExpired:
            region.update(status='failed', reason='ocr_timeout')
        except Exception as error:
            region.update(status='failed', reason='decode_or_ocr_failed',
                          detail=f'{type(error).__name__}: {error}')

    def summary(self):
        counts = dict(Counter(unit['status'] for unit in self.units))
        return {'candidate_locations': len(self.units), 'unique_ocr_calls': self.attempted,
                'reused_locations': self.reused, 'max_unique_units': self.max_units,
                'unit_timeout_seconds': self.unit_timeout, 'status_counts': counts,
                'meaning': 'Execution coverage only; readable does not establish OCR correctness',
                'units': [{k: unit[k] for k in ('id','page','kind','source_image_ids','bbox','status',
                                              'reason','reused_from') if k in unit} for unit in self.units]}


def page_regions(page, record, preview_path, session, mode):
    """Process whole scans or image occurrences; never replace mixed native text."""
    from PIL import Image
    scan = not record['words'] and bool(record['images'])
    whole = mode == 'always' or scan
    descriptors = ([{'id': record['id']+'-ocr-page', 'kind': 'page',
                     'source_image_ids': [i['id'] for i in record['images']],
                     'bbox': list(page.bbox)}] if whole else
                   [{'id': image['id']+'-ocr', 'kind': 'image',
                     'source_image_ids': [image['id']], 'bbox': image['bbox']}
                    for image in record['images']])
    record['ocr_regions'] = []
    raster = None
    try:
        if mode != 'off' and record['preview']:
            try:
                raster = Image.open(preview_path)
            except (OSError, ValueError) as error:
                record['warnings'].append(f'ocr_preview_unreadable: {type(error).__name__}')
        for descriptor in descriptors:
            region = {**descriptor, 'page': record['page'], 'source_bbox': descriptor['bbox'],
                      'native_word_ids': [w['id'] for w in record['words']
                          if min(w['bbox'][2], descriptor['bbox'][2]) > max(w['bbox'][0], descriptor['bbox'][0])
                          and min(w['bbox'][3], descriptor['bbox'][3]) > max(w['bbox'][1], descriptor['bbox'][1])]}
            record['ocr_regions'].append(region)
            x0, y0, x1, y1 = descriptor['bbox']
            bx0, by0, bx1, by1 = record.get('preview_bbox', list(page.bbox))
            x0, y0, x1, y1 = max(bx0,x0), max(by0,y0), min(bx1,x1), min(by1,y1)
            if not all(math.isfinite(v) for v in (x0,y0,x1,y1)) or x1 <= x0 or y1 <= y0:
                region.update(status='unsupported', reason='invalid_or_outside_page_bbox', words=[])
                session.units.append(region)
                continue
            if [x0,y0,x1,y1] != list(descriptor['bbox']):
                region['clipped_to_preview'] = True
                record['warnings'].append(f"{region['id']}: clipped_to_preview; non-visible area not transcribed")
            if raster:
                sx, sy = raster.width/(bx1-bx0), raster.height/(by1-by0)
                crop = [max(0, math.floor((x0-bx0)*sx)), max(0, math.floor((y0-by0)*sy)),
                        min(raster.width, math.ceil((x1-bx0)*sx)), min(raster.height, math.ceil((y1-by0)*sy))]
                region['raster_crop_bbox'] = crop
                region['bbox'] = [bx0+crop[0]/sx, by0+crop[1]/sy, bx0+crop[2]/sx, by0+crop[3]/sy]
            session.recognize(raster, region, mode, 3 if whole else 11)
            record['warnings'].append(f"{region['id']}: OCR requires visual review" if region['status']=='readable'
                                      else f"{region['id']}: {region.get('reason',region['status'])}")
        if whole and record['ocr_regions']:
            region = record['ocr_regions'][0]
            if region['status'] == 'readable':
                record['native_words'] = record['words']
                record['words'] = region['words']
                record['text_origin'] = 'ocr'
                record['ocr'] = {**region['transform'], 'tsv': region['tsv'],
                                 'language': session.language, 'psm': 3,
                                 'preprocessing': region['preprocessing']}
    finally:
        if raster:
            raster.close()
