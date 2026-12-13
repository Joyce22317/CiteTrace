from __future__ import annotations

import ipaddress
import json
import os
import socket
import threading
import time
from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
import urllib3

from .state import stable_id


class Unavailable(Exception):
    pass


def host(url):
    return (urlsplit(url).hostname or "").lower()


def public_url(url):
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.port not in {None, 443}:
        raise Unavailable("公开来源要求 HTTPS，禁止在 URL 中使用凭据或非标准端口")
    try:
        addresses = socket.getaddrinfo(u.hostname, 443)
    except OSError:
        raise Unavailable("来源 DNS 无法解析") from None
    if any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise Unavailable("来源须为公开网络地址")
    return list(dict.fromkeys(a[4][0] for a in addresses))


@contextmanager
def request_source(method, location, params, payload, headers, timeout):
    addresses = public_url(location)
    if os.environ.get("CITETRACE_PUBLIC_WORKER") != "1":
        with requests.request(method, location, params=params, json=payload, headers=headers,
                              timeout=timeout, stream=True, allow_redirects=False) as response:
            yield response
        return
    # Use the validated address for the actual connection and the URL host for TLS verification.
    parsed = urlsplit(location)
    address = next((ip for ip in addresses if ":" not in ip), addresses[0])
    pool = urllib3.HTTPSConnectionPool(address, server_hostname=parsed.hostname,
                                        assert_hostname=parsed.hostname, ca_certs=requests.certs.where(),
                                        cert_reqs="CERT_REQUIRED", timeout=timeout, retries=False)
    request = requests.Request(method, location, params=params, json=payload,
                               headers=headers | {"Host": parsed.netloc}).prepare()
    try:
        raw = pool.urlopen(method, request.path_url, body=request.body, headers=request.headers,
                           preload_content=False, redirect=False)
        with requests.adapters.HTTPAdapter().build_response(request, raw) as response:
            yield response
    except urllib3.exceptions.HTTPError as exc:
        raise Unavailable(type(exc).__name__) from None
    finally:
        pool.close()


class Network:
    def __init__(self, state, config):
        self.state = state
        self.config = config
        self.locks = {}
        self.last = {}
        self.mutex = threading.Lock()
        self.inflight = {}

    def get(self, url, task, *, params=None, payload=None, extension="html", limit=18_000_000):
        signature = stable_id("req", [url, params, payload, extension])
        with self.mutex:
            lock = self.inflight.setdefault(signature, threading.Lock())
        with lock:
            cached = self.state.cached("http", signature)
            if cached:
                try:
                    raw = self.state.read(cached["snapshot"])
                    self.state.event(task, "cache_hit", request=signature, snapshot=cached["snapshot"])
                    return raw, cached
                except (ValueError, OSError):
                    self.state.event(task, "cache_invalid", request=signature)
            return self._fetch(url, task, params, payload, extension, limit, signature)

    def _fetch(self, url, task, params, payload, extension, limit, signature):
        origin = host(url)
        headers = {"User-Agent": "CitationAudit/1.0 (academic evidence audit)"}
        if extension == "json":
            headers["Accept"] = "application/json"
        if extension != "portrait" and origin == "api.semanticscholar.org" and os.getenv("SEMANTIC_SCHOLAR_API_KEY"):
            headers["x-api-key"] = os.environ["SEMANTIC_SCHOLAR_API_KEY"]
        token = {"api.openalex.org": "OPENALEX_API_KEY", "api.tavily.com": "TAVILY_API_KEY"}.get(origin)
        if extension != "portrait" and token and os.getenv(token):
            headers["Authorization"] = "Bearer " + os.environ[token]
        cooldown = 1.05 if origin == "api.semanticscholar.org" else 0.30
        with self.mutex:
            limiter = self.locks.setdefault(origin, threading.Lock())
        for retry in range(3):
            action = self.state.begin(task, "http", signature, {"url": url, "params": params, "body": payload},
                                      (("http",), self.config["network_budget"]))
            if not action:
                raise Unavailable("HTTP 请求预算耗尽")
            status = None
            delay = 0
            try:
                location = url
                for _ in range(5):
                    if host(location) != origin:
                        headers.pop("x-api-key", None)
                        headers.pop("Authorization", None)
                    with limiter:
                        time.sleep(max(0, self.last.get(origin, 0) + cooldown - time.monotonic()))
                        self.last[origin] = time.monotonic()
                    with request_source("POST" if payload is not None else "GET", location,
                                        params if location == url else None, payload,
                                        headers, self.config["timeout"]) as response:
                        status = response.status_code
                        if response.is_redirect and payload is None:
                            location = urljoin(response.url, response.headers["Location"])
                            continue
                        retry_after = response.headers.get("Retry-After", "")
                        delay = min(10, int(retry_after)) if retry_after.isdigit() else 0
                        if not response.ok or response.is_redirect:
                            raise Unavailable(f"HTTP {status}")
                        chunks = bytearray()
                        deadline = time.monotonic() + self.config["timeout"]
                        for chunk in response.iter_content(65536):
                            chunks.extend(chunk)
                            if len(chunks) > limit or time.monotonic() > deadline:
                                raise Unavailable("超过来源大小或下载时限")
                        final_url = urlunsplit(urlsplit(response.url)._replace(fragment=""))
                        if extension == "json":
                            json.loads(chunks)
                        result = {"url": final_url, "snapshot": self.state.save(bytes(chunks), extension),
                                  "status": status, "media_type": response.headers.get("Content-Type", "")}
                        self.state.end(action, "ok", result)
                        return bytes(chunks), result
                raise Unavailable("重定向次数超限")
            except (Unavailable, requests.RequestException, ValueError) as exc:
                reason = str(exc) if isinstance(exc, Unavailable) else type(exc).__name__
                self.state.end(action, "error", {"reason": reason, "status": status})
                if retry == 2 or (status is not None and status not in {429, 500, 502, 503, 504}):
                    raise Unavailable(reason) from None
                time.sleep(max(2 ** retry, delay))
        raise Unavailable("fetch failed")

    def json(self, url, task, **kw):
        raw, _ = self.get(url, task, extension="json", **kw)
        return json.loads(raw)
