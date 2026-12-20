"""Project verified CiteTrace artifacts into the reader-facing demo."""

from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
from zipfile import ZipFile

from .report_scholars import author_profile, scholar_index

SAMPLE_REPORTS = Path(__file__).resolve().parents[1] / 'docs/experiments/demo-samples.zip'
SAMPLES = {'rui_wang': '王瑞', 'lu_chen': '陈露', 'kai_yu': '俞凯'}
POSITIVE = {'direct', 'joint', 'comparison'}
SUBSTANTIAL = {'method_adoption', 'resource_reuse', 'extension'}
TOOLS = {
    'fetch_fulltext': '读取全文', 'locate_citation': '定位引文', 'read_span': '扩读上下文',
    'find_open_version': '查找公开版本', 'lookup_official': '读取官方身份来源', 'resolve_author': '核对作者身份',
}
EVENTS = {
    'program_verdict': '程序回查', 'verdict': '模型验收', 'independent_evaluation': '独立评价',
    'identity_scan_completed': '身份核查结束',
}
VERDICTS = {'approve': '通过', 'narrow': '收窄后通过', 'reject': '拒绝', 'needs_more': '需要补证',
            'confirmed': '确认', 'uncertain': '待核', 'none': '无明确评价'}


def read(path):
    return json.loads(path.read_bytes())


def event_index(events):
    by_task = defaultdict(list)
    for item in events:
        kind = item.get('kind')
        data = item.get('data') or {}
        label = TOOLS.get(data.get('tool')) if kind == 'tool_result' else EVENTS.get(kind)
        if not label:
            continue
        result = data.get('result') or {}
        result = result if isinstance(result, dict) else {}
        detail = (data.get('reason') or result.get('error') or
                  VERDICTS.get(data.get('decision') or data.get('status')) or '')
        by_task[item['task']].append(dict(seq=item.get('seq'), label=label, detail=str(detail)[:460]))
    return by_task


def evidence_item(item):
    return {k: item.get(k) for k in ('id', 'quote', 'context', 'page', 'source_url', 'marker', 'snapshot')}


def work_item(item):
    return {k: item.get(k) for k in ('id', 'title', 'year', 'source_url')}


def scholar_item(author, evidence, pairs, *, historical=False):
    name = author['name']
    if historical and ', ' in name:
        name = ' '.join(reversed(name.split(', ')))
    return {'name': name, 'honor': evidence['title'], 'official': evidence['source_url'],
            'profile': author_profile(author), 'pairs': sorted(pairs), 'evidence': evidence_item(evidence)}


def normalize_quote(q):
    return {'pair': q.get('pair_id') or q['pair'], 'kind': q.get('semantic_kind') or q.get('kind'),
            'quote': q['quote'], 'context': q['context'], 'page': q.get('page'),
            'url': q.get('source_url') or q.get('url'), 'id': q.get('id'), 'text': q.get('text'),
            'snapshot': q.get('snapshot')}


def assemble(summary, quotes, pairs, works, scholars, events, report, mode, label, affiliation='', archive=None):
    by_pair = defaultdict(list)
    for q in quotes:
        if q['polarity'] == 'positive' and (q.get('semantic_kind') or q.get('kind')) in POSITIVE:
            quote = normalize_quote(q)
            by_pair[quote['pair']].append(quote)
    people = defaultdict(list)
    for scholar in scholars:
        for key in scholar['pairs']:
            people[key].append(scholar['name'])
    cards = []
    for pair in pairs:
        key = pair['id']
        body = pair['approved'].get('body') or {}
        verdict = body.get('verdict') or {}
        use = verdict.get('use', 'missing')
        # The graph shows positive, known-scholar and substantive links from the complete report.
        if key not in by_pair and key not in people and use not in SUBSTANTIAL and use != 'comparison':
            continue
        traces = {}
        for role, check in pair['checks'].items():
            task = check.get('task_id')
            traces[role] = events.get(key, events).get(task, [])[-12:]
        cards.append({'id': key, 'target': pair['target']['id'], 'citing': work_item(pair['citing']),
                      'use': use, 'claim': verdict.get('text'), 'people': people.get(key, []),
                      'quotes': by_pair.get(key, []), 'events': traces,
                      'evidence': [evidence_item(e) for e in body.get('evidence', [])[:2]]})
    cards.sort(key=lambda p: (not bool(p['quotes']), not bool(p['people']), p['use'] not in SUBSTANTIAL,
                              -(p['citing']['year'] or 0), p['citing']['title']))
    work_counts = defaultdict(int)
    for pair in pairs:
        work_counts[pair['target']['id']] += 1
    return {'version': 1, 'mode': mode, 'label': label, 'affiliation': affiliation, 'report': report,
            'archive': archive, 'summary': summary | {'strict_positive': len(by_pair), 'representatives': len(works),
                        'distinct_citing_papers': len({p['citing']['id'] for p in pairs}),
                        'substantial': sum(summary['by_use'].get(key, 0) for key in SUBSTANTIAL)},
            'works': [work_item(w) | {'pairs': work_counts[w['id']]} for w in works],
            'scholars': sorted(scholars, key=lambda s: (-len(s['pairs']), s['name'])), 'cases': cards}


def live_preview(root, run_id):
    results = read(root / 'catalog.json')
    table = read(root / 'evidence.json')
    config = read(root / 'effective-config.json')
    index, _ = scholar_index(results, table, config)
    scholars = [scholar_item(s['author'], next(iter(s['evidence'].values())), s['pairs']) for s in index.values()]
    return assemble(read(root / 'summary.json'), read(root / 'quotes.json'), table['pairs'],
                    [g['representative'] for g in results['groups']], scholars, event_index(read(root / 'events.json')),
                    f'/audits/{run_id}/report.html', 'live', '实时调查', config['scholar'].get('affiliation', ''),
                    f'/audits/{run_id}/report.zip')


@lru_cache(maxsize=3)
def sample_preview(key):
    with ZipFile(SAMPLE_REPORTS) as archive:
        return json.loads(archive.read(f'{key}/preview.json'))
