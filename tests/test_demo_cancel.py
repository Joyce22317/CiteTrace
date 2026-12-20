import json
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from citation_audit import public_audit
from citation_audit.demo import DemoHandler, ThreadingHTTPServer


def test_cancel_reaps_worker_and_releases_slot(monkeypatch, tmp_path):
    monkeypatch.setattr(public_audit, 'JOBS', tmp_path)
    monkeypatch.setattr(public_audit, 'submission', lambda _: ({}, None, False))
    popen = subprocess.Popen

    def slow_worker(command, **options):
        return popen([sys.executable, '-c', 'import time; time.sleep(30)'], **options)

    monkeypatch.setattr(public_audit.subprocess, 'Popen', slow_worker)
    with ThreadingHTTPServer(('127.0.0.1', 0), DemoHandler) as server:
        listener = Thread(target=server.serve_forever, daemon=True)
        listener.start()
        origin = f'http://127.0.0.1:{server.server_port}'
        active = []

        def stop(token, request_origin=origin):
            request = Request(f'{origin}/demo/api/audits/{token}/cancel', b'{}',
                              {'Origin': request_origin, 'Content-Type': 'application/json'})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        try:
            token = public_audit.start({})
            active.append(token)
            process = public_audit.WORKERS[token].process
            with pytest.raises(public_audit.AuditBusy):
                public_audit.start({})
            with pytest.raises(HTTPError) as error:
                stop(token, 'https://other.example')
            assert error.value.code == 403 and process.poll() is None
            assert stop(token)['status'] == 'cancelling'
            deadline = monotonic() + 5
            while public_audit.status(token)['status'] != 'cancelled' and monotonic() < deadline:
                sleep(.02)
            assert public_audit.status(token) == {'status': 'cancelled'}
            assert stop(token)['status'] == 'cancelled'
            assert process.poll() is not None
            active.append(public_audit.start({}))
        finally:
            for token in active:
                public_audit.cancel(token)
                deadline = monotonic() + 5
                while token in public_audit.WORKERS and monotonic() < deadline:
                    sleep(.02)
            server.shutdown()
