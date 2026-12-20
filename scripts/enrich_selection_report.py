"""Render a scored representative selection into an existing impact report archive."""
import argparse
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from citation_audit.report import pack_report, render_report
from citation_audit.report_scholars import scholar_index
from citation_audit.state import atomic_write


class Output:
    def __init__(self, root):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def emit(self, name, data):
        atomic_write(self.root / name, json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8'))


def read(path):
    return json.loads(path.read_bytes())


def original_images(document, results, table, config):
    soup = BeautifulSoup(document, 'html.parser')
    portraits = {}
    for face in soup.select('.subject .face[href], .people .face[href]'):
        image = face.select_one('img[src][alt]')
        if image and image['src'].startswith('data:image/'):
            portraits[image['alt']] = (image['src'], face['href'], face.get('title', '').removesuffix(' · 查看来源'))
    images = {}
    target = results['identity']['person']['name']
    if target in portraits:
        images['target'] = portraits[target]
    scholars, _ = scholar_index(results, table, config)
    for key, entry in scholars.items():
        name = ' '.join(reversed(entry['author']['name'].split(', ')))
        if name in portraits:
            images[key] = portraits[name]
    return images


def enrich(archive, selection_path, destination):
    state = Output(destination)
    with ZipFile(archive) as source:
        for filename in source.namelist():
            # Existing report bundles contain top-level JSON and HTML files.
            if Path(filename).name == filename and Path(filename).suffix in {'.json', '.html'}:
                atomic_write(destination / filename, source.read(filename))
    results = read(destination / 'catalog.json')
    config = read(destination / 'effective-config.json')
    table = read(destination / 'evidence.json')
    events = read(destination / 'events.json')
    checks = read(destination / 'link-check.json')
    summary, quotes = read(destination / 'summary.json'), read(destination / 'quotes.json')
    images = original_images((destination / 'report.html').read_bytes(), results, table, config)
    name = results['identity']['person']['name']
    scoring = read(selection_path)['scholars'][name]
    candidates = {w['id']: w for w in scoring['candidates']}
    original_ids = {group['representative']['id'] for group in results['groups']}
    if original_ids != set(scoring['selected_ids']):
        raise ValueError('综合评分与已归档代表作名单不一致')
    for group in results['groups']:
        representative = group['representative']
        scored = candidates[representative['id']]
        record = scored['representative_impact']
        if representative['cited'] != record['citation_count']:
            raise ValueError('综合评分与已归档被引量口径不一致')
        representative['representative_impact'] = record
        representative['selection_reason'] = scored['selection_reason']
    results['groups'].sort(key=lambda group: group['representative']['representative_impact']['final_rank'])
    for row in results.get('publication_rows', []):
        if scored := candidates.get(row['work']['id']):
            row['work']['representative_impact'] = scored['representative_impact']
    results['representative_selection'] = {
        'scanned': scoring['scanned'], 'candidates': scoring['candidates'],
        'scope_note': '历史发表候选池按署名范围、至少三篇可调查直接引文及版本归并筛选。综合评分使用补充核查的辅助证据。',
    }
    config['representative_impact'] = read(selection_path)['settings']
    state.emit('catalog.json', results)
    state.emit('effective-config.json', config)
    render_report(state, results, config, table, events, images=images, links=checks)
    if read(destination / 'summary.json') != summary or read(destination / 'quotes.json') != quotes:
        raise ValueError('补充选文评分后原引用调查统计或评价证据发生变化')
    pack_report(state)
    print(f'{name}: {len(original_ids)} 篇代表作，{summary["pairs"]} 对引用，报告 {destination / "report.html"}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--selection', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    enrich(args.source, args.selection, args.output)
