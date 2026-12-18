from citation_audit.impact_report import external_link
from citation_audit.report_scholars import author_profile, scholar_index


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
