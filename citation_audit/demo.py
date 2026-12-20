"""Same-origin demo for the CiteTrace public service."""

from base64 import b64encode
import gzip
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import unicodedata
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from . import demo_preview, public_audit
from .public_search import Handler, ThreadingHTTPServer, search

ASSETS = Path(__file__).resolve().parents[1] / 'demo'
FILES = {'/': ('index.html', 'text/html'), '/demo': ('index.html', 'text/html'),
         '/demo/': ('index.html', 'text/html'), '/demo/style.css': ('style.css', 'text/css'),
         '/demo/app.js': ('app.js', 'text/javascript')}
STANDARD_LIMITS = {'network_budget': 120, 'tool_budget': 100, 'model_budget': 50, 'token_budget': 300000,
                   'max_steps': 16, 'publication_scan': 70, 'candidate_scan': 35,
                   'representatives': 1, 'candidates_per_work': 2}


def needs_access_code(data):
    return bool(data.get('campus_sample')) or any(
        type(data.get(field)) is int and data[field] > limit for field, limit in STANDARD_LIMITS.items())


def validate_scholar_input(data):
    raw = data.get('name')
    if not isinstance(raw, str) or len(raw) > 160:
        raise ValueError('学者姓名须使用英文论文署名，例如 Lu Chen。')
    name = unicodedata.normalize('NFC', ' '.join(raw.split()))
    latin_letters = {ch for ch in name if ch.isalpha() and unicodedata.name(ch, '').startswith('LATIN ')}
    if not latin_letters or any(ch not in latin_letters and ch not in " .,'’‐‑-"
                                and not unicodedata.category(ch).startswith('M') for ch in name):
        raise ValueError('学者姓名须使用英文论文署名，例如 Lu Chen。')
    if not any(isinstance(value, str) and value.strip() for value in
               (data.get('affiliation'), data.get('homepage'), data.get('orcid'))):
        raise ValueError('请至少填写所属机构、个人或学术主页、ORCID 中的一项。')
    if data.get('campus_sample') == 'on':
        author_id = str(data.get('author_id', '')).removeprefix('https://openalex.org/').upper()
        preset = next((item for item in search('/api/presets', {})['items']
                       if item['openalex_id'] == author_id and name.casefold() in
                       {alias.casefold() for alias in item['aliases']}), None)
        if not preset:
            raise ValueError('固定样本的英文署名和 OpenAlex 作者编号须与预设一致。')
        data.update(name=preset['name'], author_name=name)
    else:
        data.update(name=name, author_name='')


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
                              'openalex': bool(os.getenv('OPENALEX_API_KEY')),
                              'access_code': bool(os.getenv('CITETRACE_DEMO_ACCESS_CODE')),
                              'standard_limits': STANDARD_LIMITS})
        parts = url.path.split('/')
        try:
            if url.path == '/demo/samples/reports.zip':
                data = demo_preview.SAMPLE_REPORTS.read_bytes()
                return self.send(data, kind='application/zip', attachment='CiteTrace-samples.zip')
            if len(parts) == 5 and parts[1:3] == ['demo', 'samples'] and parts[3] in demo_preview.SAMPLES:
                key, item = parts[3:]
                if item == 'preview.json':
                    return self.send_preview(demo_preview.sample_preview(key))
                if item in {'report.html', 'quotes.json', 'summary.json', 'link-check.json'}:
                    with ZipFile(demo_preview.SAMPLE_REPORTS) as report:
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
        cancellation = re.fullmatch(r'/demo/api/audits/([a-f0-9]{32})/cancel', self.path)
        if not cancellation and self.path not in {'/demo/api/audits', '/api/audits'}:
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
            if cancellation:
                result = public_audit.cancel(cancellation[1])
                return self.send(result, 202 if result['status'] == 'cancelling' else 200)
            validate_scholar_input(data)
            if type(data.get('token_budget')) is not int or data['token_budget'] < 1:
                raise ValueError('请输入正整数 Token 预算。')
            data.pop('model_key', None)
            data.pop('openalex_key', None)
            code = data.pop('demo_code', '')
            data['service'] = 'sjtu'
            if data.get('source') == 'openalex' and not os.getenv('OPENALEX_API_KEY'):
                return self.send({'error': '服务端尚未配置 OpenAlex。请联系部署管理员。'}, 503)
            if data.get('catalog_only') is not True:
                model_key = os.getenv('CITETRACE_DEMO_MODEL_KEY', '')
                if not model_key:
                    return self.send({'error': '服务端尚未配置交大模型。请联系部署管理员。'}, 503)
                if needs_access_code(data):
                    access = os.getenv('CITETRACE_DEMO_ACCESS_CODE', '')
                    if not access:
                        return self.send({'error': '扩样完整调查尚未开放。可选仅检索，或请管理员配置 Demo 访问码。'}, 403)
                    if not isinstance(code, str) or not hmac.compare_digest(access.encode(), code.encode()):
                        return self.send({'error': '扩样完整调查需要有效的 Demo 访问码。'}, 403)
                data['model_key'] = model_key
            return self.send({'id': public_audit.start(data)}, 202)
        except (ValueError, UnicodeError) as exc:
            return self.send({'error': str(exc)}, 400)
        except FileNotFoundError:
            return self.send({'error': '任务不存在或已过期。'}, 404)
        except public_audit.AuditBusy as exc:
            return self.send({'error': str(exc)}, 429)


if __name__ == '__main__':
    host = '0.0.0.0' if os.getenv('RENDER') else '127.0.0.1'
    with ThreadingHTTPServer((host, int(os.getenv('PORT', '8766'))), DemoHandler) as server:
        print(f'CiteTrace Demo listening on {host}:{server.server_port}', flush=True)
        server.serve_forever()
