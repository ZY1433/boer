"""Synthetic review fixtures for mechanical tests, not a scientific reviewer."""


def synthetic_review(np, case, sources, claims, task, minimum=20):
    review = np.review_template(case, sources, claims, task)
    review['coverage'] = {
        'scope': 'Explicitly synthetic test scope', 'expected_minimum': minimum,
        'reviewed_claim_ids': [item['id'] for item in claims['assertions']],
        'reviewed_units': [{'source_id': source['id'], 'unit_id': unit['id']}
                           for source in sources['sources'] for unit in source['units']],
        'omissions': [], 'complete': True, 'rationale': 'Test fixture, not a real-paper coverage judgment',
    }
    for item in claims['assertions']:
        if item['status'] != 'accepted':
            continue
        entry = review['assertions'][item['id']]
        entry['decision'] = 'approved'
        for facet in entry['facets'].values():
            facet.update(status='supported', evidence=list(range(len(item['evidence']))),
                         reason='Synthetic annotation for testing the deterministic review gate')
    return review
