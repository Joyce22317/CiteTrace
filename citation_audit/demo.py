"""Same-origin demo for the CiteTrace public service."""

from base64 import b64encode
import gzip
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from . import demo_preview, public_audit
from .public_search import Handler, ThreadingHTTPServer

ASSETS = Path(__file__).resolve().parents[1] / 'demo'
FILES = {'/': ('index.html', 'text/html'), '/demo': ('index.html', 'text/html'),
         '/demo/': ('index.html', 'text/html'), '/demo/style.css': ('style.css', 'text/css'),
         '/demo/app.js': ('app.js', 'text/javascript')}


class DemoHandler(Handler):
    def send_header(self, keyword, value):
        if keyword == 'Content-Security-Policy' and getattr(self, 'archive_scripts', ''):
            value += f'; script-src {self.archive_scripts}'
        super().send_header(keyword, value)

    def end_headers(self):
        if getattr(self, 'preview_response', False):
            self.send_header('Vary', 'Accept-Encoding')
            if self.preview_compressed:
                self.send_header('Content-Encoding', 'gzip')
        super().end_headers()

    def send_preview(self, preview):
        encodings = self.headers.get('Accept-Encoding', '').lower().replace(' ', '').split(',')
        accepted = any(re.fullmatch(r'gzip(?:;q=(?:1(?:\.0*)?|0\.\d*[1-9]\d*))?', value) for value in encodings)
        data = json.dumps(preview, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        self.preview_response = True
        self.preview_compressed = accepted
        try:
            return self.send(gzip.compress(data, compresslevel=5, mtime=0) if accepted else data)
        finally:
            self.preview_response = False

    def archived_report(self, data, attachment):
        scripts = re.findall(rb'<script>(.*?)</script>', data, re.DOTALL)
        self.archive_scripts = ' '.join(f"'sha256-{b64encode(sha256(script).digest()).decode('ascii')}'" for script in scripts)
        try:
            return self.send(data, kind='text/html', attachment=attachment)
        finally:
            self.archive_scripts = ''

    def do_GET(self):
        url = urlsplit(self.path)
        if file := FILES.get(url.path):
            name, kind = file
            return self.send((ASSETS / name).read_bytes(), kind=kind)
        if url.path == '/demo/api/options':
            return self.send({'hosted': bool(os.getenv('CITETRACE_DEMO_MODEL_KEY')),
                              'access_code': bool(os.getenv('CITETRACE_DEMO_ACCESS_CODE'))})
        parts = url.path.split('/')
        try:
            if url.path == '/demo/samples/reports.zip':
                data = (demo_preview.ARCHIVE / 'CiteTrace-reports-all-branches-1013.zip').read_bytes()
                return self.send(data, kind='application/zip', attachment='CiteTrace-samples.zip')
            if len(parts) == 5 and parts[1:3] == ['demo', 'samples'] and parts[3] in demo_preview.SAMPLES:
                key, item = parts[3:]
                if item == 'preview.json':
                    return self.send_preview(demo_preview.sample_preview(key))
                if item in {'report.html', 'quotes.json', 'summary.json'}:
                    with ZipFile(demo_preview.ARCHIVE / 'CiteTrace-reports-all-branches-1013.zip') as report:
                        data = report.read(f'{key}/{item}')
                    if item != 'report.html':
                        return self.send(data)
                    download = parse_qs(url.query).get('download') == ['1']
                    return self.archived_report(data, f'CiteTrace-{key}.html' if download else None)
            if len(parts) == 4 and parts[1] == 'audits':
                run_id, item = parts[2:]
                if item == 'preview.json':
                    if public_audit.status(run_id).get('status') != 'complete':
                        raise FileNotFoundError
                    root = public_audit.audit_path(run_id) / 'result'
                    return self.send_preview(demo_preview.live_preview(root, run_id))
                if item == 'report.html' and parse_qs(url.query).get('download') == ['1']:
                    data, _ = public_audit.artifact(run_id, item)
                    return self.send(data, kind='text/html', report=True, attachment='CiteTrace-report.html')
        except FileNotFoundError:
            return self.send({'error': '报告尚未生成或已过期。'}, 404)
        except (ValueError, KeyError):
            return self.send({'error': '本次报告摘要暂不可用。可打开完整报告核对。'}, 500)
        return super().do_GET()

    def do_POST(self):
        if self.path != '/demo/api/audits':
            return super().do_POST()
        origin = self.headers.get('Origin')
        host = self.headers.get('Host', '')
        local = any(host == f'{name}:{self.server.server_port}' for name in ('127.0.0.1', 'localhost'))
        allowed = bool(host) and (origin == f'https://{host}' or local and origin == f'http://{host}')
        if not allowed or self.headers.get_content_type() != 'application/json':
            return self.send({'error': '请从 CiteTrace Demo 提交调查。'}, 403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 8192:
                raise ValueError('调查请求大小有误。')
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError('请提交调查配置。')
            code = data.pop('demo_code', '')
            model_key = os.getenv('CITETRACE_DEMO_MODEL_KEY', '')
            if data.get('catalog_only') is not True and not data.get('model_key') and model_key:
                access = os.getenv('CITETRACE_DEMO_ACCESS_CODE', '')
                if access and (not isinstance(code, str) or not hmac.compare_digest(access.encode(), code.encode())):
                    return self.send({'error': '请输入 Demo 访问码，或填写自己的模型 API Key。'}, 403)
                if data.get('service') != 'sjtu':
                    raise ValueError('服务器模型凭据适用于上海交通大学模型服务。')
                if data.get('campus_sample') or data.get('representatives') != 1 or data.get('candidates_per_work') not in (1, 2):
                    raise ValueError('服务器模型凭据适用于 1 篇代表作、最多 2 篇施引论文。固定样本请使用自己的模型密钥。')
                limits = {'network_budget': 120, 'tool_budget': 100, 'model_budget': 50, 'max_steps': 16,
                          'publication_scan': 70, 'candidate_scan': 35}
                if any(type(data.get(k)) is int and data[k] > value for k, value in limits.items()):
                    raise ValueError('增加扫描或调用预算时，请填写自己的模型密钥。')
                data.update(model_key=model_key, model='', reasoner_model='')
            return self.send({'id': public_audit.start(data)}, 202)
        except (ValueError, UnicodeError) as exc:
            return self.send({'error': str(exc)}, 400)
        except public_audit.AuditBusy as exc:
            return self.send({'error': str(exc)}, 429)


if __name__ == '__main__':
    host = '0.0.0.0' if os.getenv('RENDER') else '127.0.0.1'
    with ThreadingHTTPServer((host, int(os.getenv('PORT', '8766'))), DemoHandler) as server:
        print(f'CiteTrace Demo listening on {host}:{server.server_port}', flush=True)
        server.serve_forever()
