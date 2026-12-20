from bs4 import BeautifulSoup

from citation_audit.impact_report import external_link, report_sections
from citation_audit.report_selection import overview, ranking, work_details
from citation_audit.report_scholars import author_profile, scholar_index
from citation_audit.representative import impact_settings, rank_representatives


def test_author_exclusion_and_exact_identity_supplement():
    teacher = {'name': 'Kai Yu', 'id': 'https://openalex.org/A1'}
    researcher = {'name': 'A Researcher', 'id': 'https://openalex.org/A2'}
    same_name = {'name': 'A Researcher', 'id': 'https://openalex.org/A3'}
    def pair(key, authors, verified=None):
        approved = {'identity': {'evidence': [{'id': key, 'author': verified, 'source_url': 'https://example.org/'}]}} if verified else {}
        return {'id': key, 'citing': {'authors': authors}, 'approved': approved}
    table = {'pairs': [pair('P1', [teacher], teacher), pair('P2', [researcher], researcher),
                       pair('P3', [researcher]), pair('P4', [same_name])]}
    result = {'identity': {'author_id': teacher['id']}}
    scholars, membership = scholar_index(result, table, {})
    assert list(scholars) == [researcher['id']]
    assert scholars[researcher['id']]['pairs'] == {'P2', 'P3'}
    assert not membership['P1'] and not membership['P4']
    assert author_profile(researcher) == 'https://openalex.org/authors/A2'


def test_unreachable_identity_source_uses_snapshot():
    url = 'https://example.org/profile'
    snapshot = 'snapshots/example.html'
    fallback = external_link(url, '身份依据', {url: {'ok': False}}, snapshot)
    assert f'href="{snapshot}"' in fallback and url not in fallback
    live = external_link(url, '身份依据', {url: {'ok': True, 'url': url}}, snapshot)
    assert f'href="{url}"' in live and 'target="_blank"' in live


def test_selection_visuals_report_verified_resources_and_rank_changes():
    settings = impact_settings({})
    works = [{'id': 'A', 'title': 'Original leader', 'cited': 100},
             {'id': 'B', 'title': 'Awarded paper', 'cited': 99}]
    def evidence(work):
        result = {key: {'tier': 0, 'status': '未核实', 'evidence': []} for key in ('github', 'huggingface', 'award')}
        if work['id'] == 'B':
            result['award'] = {'tier': 1, 'status': '满档', 'evidence': [{'verified': True, 'name': 'Best Paper',
                                                                         'url': 'https://example.org/awards'}]}
        return result
    selected = rank_representatives(works, 2, settings, evidence)
    results = {'groups': [{'representative': w} for w in selected],
               'publication_rows': [{'work': w} for w in works]}
    assert 'selection' in dict(report_sections(results))
    assert 'selection' not in dict(report_sections({'groups': []}))
    overview_html = BeautifulSoup(overview(results), 'html.parser')
    assert [node.get_text() for node in overview_html.select('.observation-number strong')] == ['0', '0', '1']
    assert '1 / 2' in overview_html.select_one('.selection-coverage').get_text()
    assert '未核实' in overview_html.get_text()
    table = BeautifulSoup(ranking(results), 'html.parser')
    rows = table.select('.selection-row')
    assert rows[0]['data-final'] == '1' and not rows[0].has_attr('data-initial')
    assert not table.select('[data-selection-sort]')
    assert rows[0].select_one('.selection-score').get_text() == '106.00'
    assert rows[0].select_one('.score-award') and rows[0].select_one('.selection-delta').get_text() == '↑ 1'
    details = BeautifulSoup(work_details(selected[0]), 'html.parser')
    assert details.select_one('.selection-award-card a[href="https://example.org/awards"]').get_text() == 'Best Paper'
    assert len(details.select('.selection-chip')) == 2
    assert details.select_one('.selection-evidence')
