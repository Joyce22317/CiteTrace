"""Check live identity links without replacing the retained evidence snapshots."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

import requests

from .net import request_source, Unavailable
from .report_scholars import author_profile
from .state import now


def check_url(url):
    location = url
    status = None
    try:
        for _ in range(5):
            with request_source('GET', location, None, None,
                                {'User-Agent': 'Mozilla/5.0 (CiteTrace report link check)'}, 8) as response:
                status = response.status_code
                if response.is_redirect:
                    location = urljoin(location, response.headers['Location'])
                    continue
                return {'status': status, 'url': location, 'ok': status == 200, 'checked_at': now()}
        return {'status': status, 'url': location, 'ok': False, 'checked_at': now(), 'reason': '重定向次数超限'}
    except (requests.RequestException, OSError, ValueError, Unavailable) as exc:
        return {'status': status, 'url': location, 'ok': False, 'checked_at': now(), 'reason': type(exc).__name__}


def check_scholar_links(scholars, images):
    urls = set()
    for key, entry in scholars.items():
        urls.update(e['source_url'] for e in entry['evidence'].values())
        if profile := author_profile(entry['author']):
            urls.add(profile)
        if key in images:
            urls.add(images[key][1])
    if not urls:
        return {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        ordered = sorted(urls)
        return dict(zip(ordered, pool.map(check_url, ordered)))
