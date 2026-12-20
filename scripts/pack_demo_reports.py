"""Bundle regenerated teacher reports and their public Demo previews."""

import argparse
from datetime import date
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

from bs4 import BeautifulSoup

from citation_audit.demo_preview import SAMPLE_REPORTS, SAMPLES, assemble, event_index, scholar_item
from citation_audit.report_scholars import scholar_index
from citation_audit.state import atomic_write


PUBLIC_FILES = ('report.html', 'summary.json', 'quotes.json', 'link-check.json')


def sample(report, key, edition):
    def read_json(name):
        return json.loads(report.read(name + '.json'))

    results = read_json('catalog')
    config = read_json('effective-config')
    table = read_json('evidence')
    summary = read_json('summary')
    index, _ = scholar_index(results, table, config)
    document = BeautifulSoup(report.read('report.html').decode('utf-8'), 'html.parser')
    portraits = {image['alt']: image['src'] for image in
                 document.select('.subject .face img, .researcher .face img')}

    def portrait(name):
        data = portraits.get(name, '')
        if not re.fullmatch(r'data:image/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+=*', data):
            raise ValueError(f'{key}: missing embedded portrait for {name}')
        return data

    scholars = []
    for entry in index.values():
        evidence = list(entry['evidence'].values())
        item = scholar_item(entry['author'], evidence[0], entry['pairs'], historical=True)
        item['honor'] = ' · '.join(dict.fromkeys(e['title'] for e in evidence))
        item['portrait'] = portrait(item['name'])
        scholars.append(item)

    pairs = table['pairs']
    if (summary['teacher'] != SAMPLES[key] or len(pairs) != summary['pairs'] or
            len(scholars) != summary['scholar_count']):
        raise ValueError(f'{key}: report summary and evidence disagree')
    preview = assemble(summary, read_json('quotes'), pairs, [g['representative'] for g in results['groups']],
                       scholars, event_index(read_json('events')), f'/demo/samples/{key}/report.html',
                       'sample', f'{edition} · 全量实验归档', config['scholar'].get('affiliation', ''),
                       '/demo/samples/reports.zip')
    anchors = {tag['id'] for tag in document.select('[id^="full-"]')}
    if any('full-' + case['id'] not in anchors for case in preview['cases']):
        raise ValueError(f'{key}: preview contains a case without a full-report record')
    return preview | {'portrait': portrait(summary['teacher'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reports', type=Path, help='directory with the three <teacher>/report.zip files')
    parser.add_argument('edition', type=date.fromisoformat, help='report edition date in YYYY-MM-DD format')
    args = parser.parse_args()

    bundle = BytesIO()
    with ZipFile(bundle, 'w', ZIP_DEFLATED) as output:
        for key in SAMPLES:
            folder = args.reports / key
            with ZipFile(folder / 'report.zip') as report:
                for name in PUBLIC_FILES:
                    content = report.read(name)
                    if content != (folder / name).read_bytes():
                        raise ValueError(f'{key}: report archive and standalone {name} disagree')
                    output.writestr(f'{key}/{name}', content)
                preview = sample(report, key, args.edition)
                output.writestr(f'{key}/preview.json', json.dumps(preview, ensure_ascii=False, separators=(',', ':')))
            print(f"{key}: {preview['summary']['pairs']} pairs, {len(preview['scholars'])} verified scholars")
    atomic_write(SAMPLE_REPORTS, bundle.getvalue())


if __name__ == '__main__':
    main()
