"""Development-only generator of explicitly synthetic teaching fixtures."""
from pathlib import Path
import json
import importlib.util
import re
import tempfile

ROOT = Path(__file__).resolve().parents[1] / 'submission'
def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

string = {'type': 'string', 'minLength': 1}
strings = {'type': 'array', 'items': string}
def obj(props, required=None):
    return {'type': 'object', 'properties': props, 'required': required or list(props), 'additionalProperties': False}
def enum(*values):
    return {'type': 'string', 'enum': list(values)}

evidence = obj({'source_id': string, 'unit_id': string, 'quote': string,
                'role': enum('supports', 'context', 'contradicts'), 'locator': {'type': 'object'},
                'char_start': {'type': 'integer', 'minimum': 0}, 'char_end': {'type': 'integer', 'minimum': 1}},
               ['source_id', 'unit_id', 'quote', 'role', 'locator'])
assertion = obj({'id': string, 'text': string, 'subject': string,
                 'relation': enum('increases', 'decreases', 'associated_with', 'causes', 'no_significant_difference',
                                  'measured_as', 'has_property', 'compared_with', 'predicts', 'other'),
                 'relation_label': string, 'object': string, 'polarity': enum('positive', 'negative'),
                 'modality': enum('observed', 'reported', 'suggested', 'hypothesis'), 'qualifiers': {'type': 'object'},
                 'evidence': {'type': 'array', 'items': evidence},
                 'status': enum('accepted', 'uncertain', 'unsupported', 'contradicted'),
                 'uncertainty': strings, 'confidence': obj({'level': enum('high', 'medium', 'low'), 'basis': string}),
                 'review': obj({'atomic': {'type': 'boolean'}, 'scope_preserved': {'type': 'boolean'},
                                'entailment': enum('supported', 'indirect', 'unsupported', 'conflict'), 'rationale': string})})
schema = obj({'case_id': {}, 'assertions': {'type': 'array', 'items': assertion}, 'uncertainty': strings, 'change_records': strings})
schema.update({'$schema': 'https://json-schema.org/draft/2020-12/schema', 'title': 'Evidence Nanopub claims 1.0'})
save(ROOT / 'references/schema.json', schema)

paragraphs = [
 'SYNTHETIC TEACHING MATERIAL. This is not a real paper or an official case. Title: Synthetic catalyst and sensor study. Author: Example Researcher. Year: 2026. Version: teaching-v1.',
 'At 25 degrees C, catalyst A increased yield from 40% to 60% compared with the untreated control and reduced reaction time from 10 to 8 minutes.',
 'At 50 degrees C, catalyst A produced a yield of 55%.',
 'For catalyst B versus the untreated control, the yield difference was not statistically significant (p = 0.30; n = 12).',
 'After 24 hours in buffer X, catalyst A retained 90% of its initial activity.',
 'In the tested batch, coating C did not reduce leakage relative to the uncoated control.',
 'For sensor S in water at 20 degrees C, the detection limit was 2 mg/L.',
 'For sensor S in water at 20 degrees C, the response time was 4 seconds.',
 'In 30 observational samples, temperature was positively associated with signal intensity; the study did not establish causation.',
 'The linear model predicted signal intensity with cross-validated R2 = 0.72 in the 30-sample dataset.',
 'The median particle diameter in batch D was 10 nm (interquartile range 8 to 12 nm).',
 'Cell line E was exposed to compound F at 5 micromolar for 48 hours.',
 'Under that exposure, cell line E viability was 80% of vehicle-control viability.',
 'For the viability comparison, the mean difference was -20 percentage points (95% CI -28 to -12).',
 'Figure 1 caption: Sensor S was stable for 7 days at 20 degrees C in water.',
 'Table 1: Catalyst A, three independent batches, mean yield 60%, standard deviation 3 percentage points, temperature 25 degrees C.',
 'The authors hypothesized that pore structure explained the yield improvement; no mechanistic experiment was performed.',
 'A preliminary measurement reported a 65% yield for catalyst A at 25 degrees C. The corrected measurement for the same sample was 60%.',
 'No survival outcome was measured. The experiment did not include human participants.',
]
(ROOT / 'examples/source.txt').write_text('\n\n'.join(paragraphs[:10]) + '\f' + '\n\n'.join(paragraphs[10:]) + '\n', encoding='utf-8')
save(ROOT / 'examples/case.json', {'case_id': 'SYNTHETIC-20', 'example_only': True,
    'task_file': 'task.md', 'materials': ['source.txt'],
    'output_contract': {'case_id': 'Original ID', 'status': 'Execution state', 'main_result': 'Atomic claims',
                        'sources': 'Source metadata and evidence', 'uncertainty': 'Boundaries', 'change_records': 'Actual changes',
                        'custom_review_note': 'An extra field that must not disappear'}})
save(ROOT / 'examples/manifest.json', {'sources': [{'id': 'S1', 'path': 'source.txt',
    'title': 'Synthetic catalyst and sensor study', 'authors': ['Example Researcher'], 'year': 2026,
    'version': 'teaching-v1', 'identifiers': {'local': 'SYNTHETIC-20'}, 'metadata_missing': [],
    'extraction': 'Original synthetic UTF-8 text; physical page separation represented by form feed; no PDF or OCR'}]})

def ev(n, quote=None, role='supports', **locator):
    page, para = (1, n + 1) if n < 10 else (2, n - 9)
    return {'source_id': 'S1', 'unit_id': f'p{page}.para{para}', 'quote': quote or paragraphs[n],
            'role': role, 'locator': {'page': page, 'paragraph': para, **locator}}

claims = []
def add(text, subject, relation, object_, evidence_, qualifiers=None, status='accepted', uncertainty=None,
        polarity='positive', modality='observed', entailment='supported'):
    claims.append({'id': f'A{len(claims)+1:02}', 'text': text, 'subject': subject, 'relation': relation,
       'relation_label': relation.replace('_', ' '), 'object': object_, 'qualifiers': qualifiers or {},
       'polarity': polarity, 'modality': modality, 'evidence': evidence_, 'status': status,
       'uncertainty': uncertainty or [], 'confidence': {'level': 'high' if status == 'accepted' else 'low',
       'basis': 'Exact synthetic passage states this scoped claim; this is extraction confidence, not scientific probability.' if status == 'accepted' else uncertainty[0]},
       'review': {'atomic': True, 'scope_preserved': True, 'entailment': entailment,
       'rationale': 'One outcome with the stated population, comparison and conditions retained.' if status == 'accepted' else uncertainty[0]}})

add('At 25 degrees C, catalyst A increased yield from 40% to 60% versus untreated control.', 'catalyst A', 'increases', 'yield', [ev(1)], {'condition': '25 degrees C', 'comparator': 'untreated control', 'estimate': '40% to 60%'})
add('At 25 degrees C, catalyst A reduced reaction time from 10 to 8 minutes versus untreated control.', 'catalyst A', 'decreases', 'reaction time', [ev(1)], {'condition': '25 degrees C', 'comparator': 'untreated control', 'estimate': '10 to 8 minutes'})
add('Catalyst A produced 55% yield at 50 degrees C.', 'catalyst A', 'measured_as', '55% yield', [ev(2)], {'condition': '50 degrees C'})
add('The yield difference for catalyst B versus untreated control was not statistically significant (p=0.30; n=12).', 'catalyst B yield', 'no_significant_difference', 'untreated control yield', [ev(3)], {'p_value': '0.30', 'n': 12})
add('Catalyst A retained 90% activity after 24 hours in buffer X.', 'catalyst A', 'measured_as', '90% initial activity', [ev(4)], {'time': '24 hours', 'condition': 'buffer X'})
add('Coating C did not reduce leakage versus uncoated control in the tested batch.', 'coating C', 'decreases', 'leakage', [ev(5)], {'population': 'tested batch', 'comparator': 'uncoated control'}, polarity='negative')
add('Sensor S detection limit in water at 20 degrees C was 2 mg/L.', 'sensor S', 'measured_as', 'detection limit 2 mg/L', [ev(6)], {'condition': 'water at 20 degrees C', 'unit': 'mg/L'})
add('Sensor S response time in water at 20 degrees C was 4 seconds.', 'sensor S', 'measured_as', 'response time 4 seconds', [ev(7)], {'condition': 'water at 20 degrees C'})
add('Temperature was positively associated with signal in 30 observational samples.', 'temperature', 'associated_with', 'signal intensity', [ev(8)], {'n': 30, 'design': 'observational'})
add('The linear model predicted signal with cross-validated R2=0.72 in the 30-sample dataset.', 'linear model', 'predicts', 'signal intensity', [ev(9)], {'n': 30, 'metric': 'cross-validated R2=0.72'})
add('Batch D median particle diameter was 10 nm (IQR 8 to 12 nm).', 'batch D particles', 'measured_as', 'median diameter 10 nm', [ev(10)], {'IQR': '8 to 12 nm'})
add('Cell line E received compound F at 5 micromolar for 48 hours.', 'cell line E', 'has_property', 'compound F exposure', [ev(11)], {'dose': '5 micromolar', 'time': '48 hours'})
add('After compound F at 5 micromolar for 48 hours, cell line E viability was 80% of vehicle control.', 'cell line E', 'measured_as', '80% vehicle-control viability', [ev(11, role='context'), ev(12)], {'dose': '5 micromolar', 'time': '48 hours', 'comparator': 'vehicle control'})
add('Under compound F exposure, viability mean difference versus vehicle control was -20 percentage points (95% CI -28 to -12).', 'cell line E viability', 'compared_with', 'vehicle-control viability', [ev(11, role='context'), ev(12, role='context'), ev(13)], {'dose': '5 micromolar', 'time': '48 hours', 'estimate': '-20 percentage points', 'CI': '95%: -28 to -12'})
add('Sensor S was stable for 7 days in water at 20 degrees C.', 'sensor S', 'has_property', 'stability for 7 days', [ev(14, figure='Figure 1 caption')], {'condition': 'water at 20 degrees C'})
add('Catalyst A mean yield across three independent batches at 25 degrees C was 60% (SD 3 percentage points).', 'catalyst A', 'measured_as', 'mean yield 60%', [ev(15, table='Table 1')], {'n': 3, 'condition': '25 degrees C', 'SD': '3 percentage points'})
add('Pore structure caused the yield improvement.', 'pore structure', 'causes', 'yield improvement', [ev(16)], status='uncertain', uncertainty=['Only a hypothesis; no mechanistic experiment.'], modality='hypothesis', entailment='indirect')
add('Catalyst A corrected yield at 25 degrees C was 60% for the specified sample.', 'catalyst A', 'measured_as', 'corrected yield 60%', [ev(17)], {'condition': '25 degrees C', 'version': 'corrected same-sample measurement'})
add('Catalyst A yield at 25 degrees C was 65% in the final measurement.', 'catalyst A', 'measured_as', 'final yield 65%', [ev(17, role='contradicts')], {'condition': '25 degrees C'}, status='contradicted', uncertainty=['65% was preliminary and corrected to 60%.'], entailment='conflict')
add('Compound F improves human survival.', 'compound F', 'increases', 'human survival', [], status='unsupported', uncertainty=['No survival outcome or human participants; not inferable from viability.'], entailment='unsupported')
save(ROOT / 'examples/claims.json', {'case_id': 'SYNTHETIC-20', 'assertions': claims,
    'uncertainty': ['SYNTHETIC teaching fixture, not scientific evidence or an official case.'],
    'change_records': ['Manually separated yield and reaction time; retained shared temperature and comparator.',
                       'Bound exposure context across paragraphs; retained hypothesis, corrected result and unsupported claim.']})
save(ROOT / 'examples/contract-values.json', {'custom_review_note': 'SYNTHETIC example: 17 accepted, 1 uncertain, 1 contradicted, 1 unsupported; no formal evaluation.'})

# Authored teaching annotations for the fixed passages above. This generator is
# outside submission/ and must never be used to approve new scientific claims.
spec = importlib.util.spec_from_file_location('example_nanopub', ROOT / 'scripts/nanopub.py')
np = importlib.util.module_from_spec(spec)
spec.loader.exec_module(np)
with tempfile.TemporaryDirectory() as tmp:
    np.index(ROOT / 'examples/manifest.json', Path(tmp) / 'sources.json')
    sources = np.load(Path(tmp) / 'sources.json')
review = np.review_template(np.load(ROOT / 'examples/case.json'), sources,
                           np.load(ROOT / 'examples/claims.json'), ROOT / 'examples/task.md')
review['coverage'] = {
    'scope': 'The full two-page SYNTHETIC teaching text, including corrected, unsupported and hypothetical candidates',
    'expected_minimum': 20, 'reviewed_claim_ids': [item['id'] for item in claims],
    'reviewed_units': [{'source_id': source['id'], 'unit_id': unit['id']}
                       for source in sources['sources'] for unit in source['units']],
    'omissions': [], 'complete': True,
    'rationale': 'All 20 authored candidates were inspected; three unresolved candidates are explicitly retained, not counted as accepted.',
}
for item in claims:
    entry = review['assertions'][item['id']]
    if item['status'] != 'accepted':
        entry['decision'] = 'rejected'
        continue
    entry['decision'] = 'approved'
    reasons = {
        'subject': 'The synthetic evidence names the scoped subject: ' + item['subject'],
        'relation': 'The quoted passage supports the reported direction: ' + item['relation_label'] + '; no causal upgrade is made.',
        'object': 'The endpoint/result is retained as: ' + item['object'],
        'quantities': 'Numbers and units in the authored assertion are retained from the linked synthetic result/context passages.',
        'conditions': 'The linked context supplies these retained qualifiers: ' + json.dumps(item['qualifiers'], ensure_ascii=False),
        'polarity_modality': 'The claim retains polarity=' + item['polarity'] + ', modality=' + item['modality'] + '; it does not promote a hypothesis.',
    }
    for name, facet in entry['facets'].items():
        facet.update(status='supported', evidence=list(range(len(item['evidence']))), reason=reasons[name])
        if name == 'quantities' and not re.search(r'\d', item['text'] + json.dumps(item['qualifiers'])):
            facet.update(status='not_applicable', evidence=[], reason='This synthetic assertion makes no numerical estimate.')
save(ROOT / 'examples/review.json', review)
