import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from citation_audit import public_audit
from citation_audit.demo import DemoHandler, STANDARD_LIMITS, ThreadingHTTPServer


def test_site_only_requires_access_code_for_expanded_full_audits(monkeypatch):
    monkeypatch.setenv('CITETRACE_DEMO_MODEL_KEY', 'test-model')
    monkeypatch.setenv('OPENALEX_API_KEY', 'test-index')
    monkeypatch.delenv('CITETRACE_DEMO_ACCESS_CODE', raising=False)
    submitted = []

    def start(data):
        settings, _, catalog_only = public_audit.submission(data)
        submitted.append((settings, catalog_only))
        return 'a' * 32

    monkeypatch.setattr(public_audit, 'start', start)
    payload = dict(STANDARD_LIMITS, name='Xie Chen', affiliation='Shanghai Jiao Tong University',
                   author_id='A5100329117', source='openalex', work_from=2015, work_to=2026,
                   cite_from=2015, cite_to=2026, representative_rule='most_cited',
                   candidate_rule='open_then_cited', verifier_reserve=12)
    expanded = dict(payload, representatives=12, publication_scan=200,
                    candidates_per_work=5, candidate_scan=50)
    with ThreadingHTTPServer(('127.0.0.1', 0), DemoHandler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        origin = f'http://127.0.0.1:{server.server_port}'

        def submit(data):
            request = Request(origin + '/demo/api/audits', json.dumps(data).encode(),
                              {'Content-Type': 'application/json', 'Origin': origin})
            try:
                with urlopen(request, timeout=5) as response:
                    return response.status
            except HTTPError as response:
                return response.code

        try:
            assert submit(expanded) == 403
            assert submit(dict(expanded, catalog_only=True)) == 202
            monkeypatch.setenv('CITETRACE_DEMO_ACCESS_CODE', 'test-access')
            assert submit(payload) == 202
            assert submit(dict(expanded, demo_code='wrong')) == 403
            assert submit(dict(expanded, demo_code='test-access')) == 202
        finally:
            server.shutdown()
    assert len(submitted) == 3
    settings, catalog_only = submitted[-1]
    assert not catalog_only
    assert (settings['representatives'], settings['candidates_per_work']) == (12, 5)
