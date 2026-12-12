"""Public, read-only CiteTrace interface backed by the OpenAlex index."""
import argparse
import json
import os
import re
import unicodedata
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import parse_qs, urlsplit

import requests
from pypinyin import lazy_pinyin

from citation_audit.catalog import OA

ASSETS = Path(__file__).resolve().parents[1] / "scripts"
UPSTREAM_SLOTS = BoundedSemaphore(4)
WORK_FIELDS = "id,display_name,publication_year,cited_by_count,primary_location"


class SearchUnavailable(Exception):
    pass


def compact(value):
    text = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in text if char.isalnum())


def short_id(value, prefix):
    match = re.fullmatch(rf"(?:https://openalex\.org/)?({prefix}[1-9][0-9]{{0,18}})", value, re.I)
    if not match:
        raise ValueError("OpenAlex 编号格式有误。")
    return match[1].upper()


@lru_cache(maxsize=512)
def fetch_cached(entity, params, cache_window):
    query = dict(params)
    if key := os.getenv("OPENALEX_API_KEY"):
        query["api_key"] = key
    try:
        with requests.get(f"{OA}/{entity}", params=query, timeout=(4, 8), allow_redirects=False) as response:
            if response.status_code in (403, 429):
                raise SearchUnavailable("OpenAlex 暂时限制了访问，请稍后重试。")
            if response.status_code != 200:
                raise SearchUnavailable("OpenAlex 暂时无法返回结果，请稍后重试。")
            payload = response.json()
            return payload["results"], payload["meta"]["count"]
    except (requests.RequestException, ValueError, KeyError):
        raise SearchUnavailable("目前无法连接 OpenAlex，请稍后重试。") from None


def lookup(entity, **params):
    if not UPSTREAM_SLOTS.acquire(blocking=False):
        raise SearchUnavailable("当前检索请求较多，请稍后重试。")
    try:
        return fetch_cached(entity, tuple(params.items()), int(monotonic() // 300))
    finally:
        UPSTREAM_SLOTS.release()


def institutions(name):
    rows, _ = lookup("institutions", search=name, per_page=8,
                     select="id,display_name,display_name_acronyms,display_name_alternatives,geo")
    results = []
    for row in rows:
        aliases = [row["display_name"], *row["display_name_acronyms"], *row["display_name_alternatives"]]
        geo = row.get("geo") or {}
        results.append({
            "id": short_id(row["id"], "I"),
            "name": row["display_name"],
            "location": " · ".join(x for x in (geo.get("city"), geo.get("country")) if x),
            "exact": any(compact(name) == compact(alias) for alias in aliases),
        })
    return {"items": sorted(results, key=lambda row: not row["exact"])}


def name_variants(name, alias):
    variants = [name]
    if alias:
        variants.append(alias)
    if re.fullmatch(r"[\u3400-\u9fff]{2,8}", name):
        syllables = lazy_pinyin(name)
        split = 2 if len(syllables) >= 4 else 1
        family = "".join(syllables[:split])
        given = "".join(syllables[split:])
        variants.extend([f"{given} {family}", f"{family} {given}"])
    return list(dict.fromkeys(variants))


def name_keys(value):
    words = re.findall(r"[^\W\d_]+", value.casefold())
    return {compact(value), compact("".join(sorted(words)))}


def authors(name, institution, alias):
    variants = name_variants(name, alias)
    keys = set().union(*(name_keys(value) for value in variants))
    candidates = {}
    for variant in variants:
        rows, _ = lookup(
            "authors", search=variant, filter=f"affiliations.institution.id:{institution}", per_page=12,
            select="id,display_name,display_name_alternatives,affiliations,works_count,cited_by_count,orcid",
        )
        for row in rows:
            author_id = short_id(row["id"], "A")
            if author_id in candidates:
                continue
            names = [row["display_name"], *(row.get("display_name_alternatives") or [])]
            relevant = [a for a in row.get("affiliations") or []
                        if a["institution"]["id"].endswith(f"/{institution}")]
            candidates[author_id] = {
                "id": author_id,
                "name": row["display_name"],
                "exact": any(keys & name_keys(value) for value in names),
                "years": sorted({year for a in relevant for year in a.get("years") or []}),
                "works": row["works_count"],
                "citations": row["cited_by_count"],
                "orcid": row.get("orcid"),
            }
        if any(row["exact"] for row in candidates.values()):
            break
    exact = [row for row in candidates.values() if row["exact"]]
    return {"items": exact or list(candidates.values())[:8]}


def publications(filter_value, page):
    rows, count = lookup("works", filter=filter_value, select=WORK_FIELDS,
                         per_page=10, page=page, sort="cited_by_count:desc")
    return {"total": count, "page": page, "items": [
        {"id": short_id(row["id"], "W"), "title": row["display_name"],
         "year": row["publication_year"], "citations": row["cited_by_count"],
         "venue": (((row.get("primary_location") or {}).get("source")) or {}).get("display_name")}
        for row in rows
    ]}


def search(path, params):
    def term(key, required=True):
        value = " ".join(params.get(key, [""])[0].split())
        if len(value) > 160 or (required and not compact(value)):
            raise ValueError("请输入有效的姓名或机构名称。")
        return value

    if path == "/api/institutions":
        return institutions(term("name"))
    if path == "/api/authors":
        return authors(term("name"), short_id(term("institution"), "I"), term("alias", required=False))
    if path in {"/api/works", "/api/citations"}:
        page = params.get("page", ["1"])[0]
        if not re.fullmatch(r"[1-9][0-9]{0,2}", page):
            raise ValueError("页码超出范围。")
        if path == "/api/works":
            filter_value = "authorships.author.id:" + short_id(term("id"), "A")
        else:
            filter_value = "cites:" + short_id(term("id"), "W")
        return publications(filter_value, int(page))
    raise FileNotFoundError


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, format, *args):
        # Queries can contain names, so omit request URLs from service logs.
        return

    def send(self, value, status=200, kind="application/json"):
        payload = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        try:
            url = urlsplit(self.path)
            if url.path == "/healthz":
                return self.send({"status": "ok"})
            if url.path == "/":
                return self.send((ASSETS / "public_ui.html").read_bytes(), kind="text/html")
            if url.path == "/app.js":
                return self.send((ASSETS / "public_ui.js").read_bytes(), kind="text/javascript")
            params = parse_qs(url.query, max_num_fields=8)
            self.send(search(url.path, params))
        except ValueError as exc:
            self.send({"error": str(exc)}, 400)
        except SearchUnavailable as exc:
            self.send({"error": str(exc)}, 503)
        except FileNotFoundError:
            self.send({"error": "找不到这个页面。"}, 404)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="CiteTrace 公开学术检索")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8766")))
    parser.add_argument("--host", default="0.0.0.0" if os.getenv("RENDER") else "127.0.0.1")
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"CiteTrace listening on {args.host}:{server.server_port}", flush=True)
        server.serve_forever()
