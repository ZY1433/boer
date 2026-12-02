"""Replay an Agent-authored, bounded real-paper reading; not a model benchmark."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

from rdflib import Dataset

project = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--xml', type=Path, required=True)
parser.add_argument('--out', type=Path, required=True)
args = parser.parse_args()
root = args.out.resolve()
root.mkdir(parents=True, exist_ok=True)
script = project / 'submission/scripts/nanopub.py'
spec = importlib.util.spec_from_file_location('real_smoke_nanopub', script)
np = importlib.util.module_from_spec(spec)
spec.loader.exec_module(np)
xml = ET.parse(args.xml).getroot()
text = lambda element: ''.join(element.itertext())
assert 'Creative Commons Attribution License' in text(xml.find('.//permissions'))
title = text(xml.find('.//article-title'))
assert title == 'Search, access, and explore life science nanopublications on the Web'
doi = xml.find('.//article-id[@pub-id-type="doi"]').text
authors = [' '.join([person.findtext('given-names'), person.findtext('surname')])
           for person in xml.findall('.//contrib-group[@content-type="author"]/contrib/name')]
paragraphs = [text(xml.find('.//abstract/p')), text(xml.findall('.//body//p')[29]), text(xml.findall('.//body//p')[31])]
shutil.copyfile(args.xml, root/'paper.xml')
(root/'excerpts.txt').write_text('\n\n'.join(paragraphs), encoding='utf-8')
(root/'task.md').write_text('Inspect ONLY the supplied real-paper abstract and two related-work paragraphs. Produce five candidates: NanoWeb domain, graph-data search, DisGeNET search, the explicitly attributed 7M claim, and whether a 50% search-time gain is supported. Preserve publication-time scope and distinguish secondary reporting. No PDF page numbers or full-paper coverage claim.', encoding='utf-8')
case = {'case_id': 'REAL-PAPER-SMOKE-NANOWEB-2021', 'task_file': 'task.md',
        'output_contract': ['case_id', 'status', 'assertions', 'sources', 'uncertainty', 'change_records']}
manifest = {'sources': [{'id': 'P1', 'path': 'excerpts.txt', 'origin_file': 'paper.xml', 'title': title,
             'authors': authors, 'year': 2021, 'version': 'Europe PMC JATS snapshot retrieved 2026-12-03',
             'identifiers': {'doi': doi, 'pmcid': 'PMC7959622'}, 'license': 'CC BY 4.0',
             'source_url': 'https://www.ebi.ac.uk/europepmc/webservices/rest/PMC7959622/fullTextXML',
             'metadata_missing': [], 'extraction': {'tool': 'Python ElementTree itertext',
             'positions': {'p1.para1': './/abstract/p', 'p1.para2': './/body//p[30]', 'p1.para3': './/body//p[32]'},
             'page_semantics': 'One derived text segment, not a PDF page', 'scope': 'Three selected real paragraphs only'}}]}

# These candidate statements and judgments were authored after reading the actual
# paragraphs. The runner replays those annotations, it does not extract with a model.
definitions = [
    ('At publication in 2021, the authors described NanoWeb as focused on life sciences.', 'NanoWeb', 'has_property', 'life-science focus', 0,
     'For the time being, NanoWeb focuses on the life science domain where the vastest amount of nanopublications are available.', {'time': 'as described in the 2021 article'}),
    ('The authors describe NanoWeb as enabling search over graph data.', 'NanoWeb', 'has_property', 'search over graph data', 0,
     'It is a unified access point to the world of nanopublications enabling search over graph data, direct connections to evidence papers, and scientific curated databases, and visual and intuitive exploration of the relation network created by the encoded scientific facts.', {'attribution': 'author-described functionality, not independently measured performance'}),
    ('The article reports that NanoWeb made the collected DisGeNET nanopublications searchable.', 'NanoWeb', 'has_property', 'searchable collected DisGeNET nanopublications', 1,
     'NanoWeb collected, indexed all the available DisGeNET nanopublications and made them searchable and human-readable.', {'time': 'as reported in 2021', 'scope': 'the available DisGeNET collection described in this article'}),
    ('Giachelle and colleagues report that, within the Hettne et al. (2016) assertion collection they discuss, 7M assertions were explicitly stated in papers.', 'Hettne et al. (2016) assertion collection as reported by Giachelle et al.', 'measured_as', '7M explicitly stated assertions', 2,
     'Hettne et al. (2016) extracted more than 200M assertions about gene-disease associations from the biomedical literature. 7M assertions are explicitly stated in the scientific papers and the rest is implicitly inferred.', {'estimate': '7M', 'attribution': 'secondary reporting of Hettne et al. (2016); the cited study was not independently checked'}),
]
assertions = []
for index, (statement, subject, relation, object_, paragraph, quote, qualifiers) in enumerate(definitions, 1):
    assert quote in paragraphs[paragraph], 'Real quotation changed; inspect source before updating fixture'
    assertions.append({'id': f'R{index}', 'text': statement, 'subject': subject, 'relation': relation,
        'relation_label': relation, 'object': object_, 'polarity': 'positive', 'modality': 'reported',
        'qualifiers': qualifiers, 'evidence': [{'source_id': 'P1', 'unit_id': f'p1.para{paragraph+1}',
        'quote': quote, 'role': 'supports', 'locator': {'section': 'Abstract' if paragraph == 0 else 'Related work',
        'original_xpath': manifest['sources'][0]['extraction']['positions'][f'p1.para{paragraph+1}']}}],
        'status': 'accepted', 'uncertainty': [], 'confidence': {'level': 'high', 'basis': 'The quoted paragraph explicitly reports this scoped statement; this is not independent fact verification.'},
        'review': {'atomic': True, 'scope_preserved': True, 'entailment': 'supported',
        'rationale': 'One reported relation is isolated; publication date, collection scope and secondary attribution are retained.'}})
unsupported = copy.deepcopy(assertions[0])
unsupported.update(id='R5', text='NanoWeb reduces search time by 50% compared with another tool.',
                   relation='decreases', relation_label='decreases', object='search time by 50%', qualifiers={},
                   evidence=[], status='unsupported', uncertainty=['The selected paragraphs report no timed comparison or 50% effect.'])
unsupported['review'].update(entailment='unsupported', rationale=unsupported['uncertainty'][0])
unsupported['confidence'] = {'level': 'low', 'basis': 'No evidence for this candidate within the requested excerpts'}
assertions.append(unsupported)
claims = {'case_id': case['case_id'], 'assertions': assertions,
          'uncertainty': ['Bounded real-paper smoke only: no full-paper/OCR coverage or baseline comparison.'],
          'change_records': ['Separated graph search from the compound abstract sentence.',
                             'Preserved secondary attribution for 7M instead of treating it as a NanoWeb experiment.',
                             'Retained the unsupported 50% candidate without RDF export.']}
for filename, value in [('case.json', case), ('manifest.json', manifest), ('claims.json', claims)]:
    np.save(root/filename, value)
trace = []
def cli(command, *options):
    call = [sys.executable, '-B', '-X', 'utf8', str(script), command, *map(str, options)]
    done = subprocess.run(call, capture_output=True, text=True, encoding='utf8')
    trace.append({'command': call, 'exit_code': done.returncode, 'stdout': done.stdout, 'stderr': done.stderr})
    if done.returncode:
        raise RuntimeError(done.stderr or done.stdout)
cli('init', '--case', root/'case.json', '--output', root/'output')
cli('index', '--manifest', root/'manifest.json', '--output', root/'sources.json')
cli('review-plan', '--case', root/'case.json', '--task', root/'task.md', '--sources', root/'sources.json', '--claims', root/'claims.json', '--output', root/'review-plan.json')
review = np.load(root/'review-plan.json')
review['coverage'] = {'scope': 'The three supplied real paragraphs and five specified candidate questions only',
    'expected_minimum': 5, 'reviewed_claim_ids': [item['id'] for item in assertions],
    'reviewed_units': [{'source_id': 'P1', 'unit_id': f'p1.para{index}'} for index in range(1,4)],
    'omissions': [], 'complete': True, 'rationale': 'Each requested candidate was assessed; unsupported R5 is retained. No broader article coverage is claimed.'}
for item in assertions:
    entry = review['assertions'][item['id']]
    entry['decision'] = 'approved' if item['status'] == 'accepted' else 'rejected'
    if item['status'] != 'accepted':
        continue
    reasons = {'subject': 'The quotation names ' + item['subject'] + '; for R4 it explicitly attributes the collection to Hettne et al.',
        'relation': 'The selected quoted clause directly reports ' + item['relation'] + '; no causal or comparative gain is inferred.',
        'object': 'The retained object is ' + item['object'] + '; other coordinated properties are not added.',
        'conditions': 'Retained scope: ' + json.dumps(item['qualifiers']),
        'polarity_modality': 'The statement is a positive report by this article, not an independent observation or current-state guarantee.'}
    for name, reason in reasons.items():
        entry['facets'][name].update(status='supported', evidence=[0], reason=reason)
    entry['facets']['quantities'] = ({'status': 'supported', 'evidence': [0], 'reason': 'The paragraph explicitly states 7M within the named collection; more than 200M is contextual and is not replaced by 7M.'}
        if item['id'] == 'R4' else {'status': 'not_applicable', 'evidence': [], 'reason': 'This candidate makes no numerical performance or effect-size claim; 2021 is publication scope.'})
np.save(root/'review.json', review)
cli('build', '--case', root/'case.json', '--task', root/'task.md', '--sources', root/'sources.json', '--claims', root/'claims.json', '--review', root/'review.json', '--output', root/'output')
report = np.load(root/'output/validation.json')
assert report['accepted_export_count'] == 4 and report['status'] == 'partial' and not report['errors']
dataset = Dataset()
dataset.parse(root/'output/nanopublications.nq', format='nquads')
assert len([graph for graph in dataset.graphs() if len(graph)]) == 16
assert '50%' not in (root/'output/nanopublications.nq').read_text(encoding='utf8')
np.save(root/'verification.json', {'scope': 'Agent-authored reading of three real paragraphs, replayed by CLI; not a benchmark',
        'paper': {'title': title, 'authors': authors, 'doi': doi, 'license': 'CC BY 4.0'},
        'xml_sha256': np.digest(root/'paper.xml'), 'candidates': 5, 'accepted': 4, 'unsupported': 1,
        'nonempty_rdf_graphs': 16, 'status': report['status'], 'cli_trace': trace})
print(json.dumps({'candidates': 5, 'accepted': 4, 'unsupported': 1, 'rdf_graphs': 16, 'status': report['status'], 'cli_commands': len(trace)}))
