"""Public, read-only CiteTrace interface backed by the OpenAlex index."""
import argparse
import json
import os
import re
from collections import Counter
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import parse_qs, urlsplit

import requests

from . import public_audit
from .portrait import PRESETS, linked_photo, course_photo, course_profiles
from .catalog import OA, institution_query, name_keys, name_variants, normalized as compact

ASSETS = Path(__file__).resolve().parents[1] / "scripts"
UPSTREAM_SLOTS = BoundedSemaphore(4)
WORK_FIELDS = "id,display_name,publication_year,cited_by_count,primary_location"
CHECKED_AUTHOR_PROFILES = {
    ("I183067930", "A5100329117"): {
        "name": "陈谐",
        "institution": "上海交通大学",
        "department": "计算机学院",
        "research": "智能语音与音频",
        "evidence": "个人发表目录与该记录的交大署名论文 F5-TTS、emotion2vec 一致。",
        "faculty_url": "https://www.cs.sjtu.edu.cn/jiaoshiml/chenxie.html",
        "publications_url": "https://chenxie95.github.io/zh/publication",
    },
    ("I183067930", "A5100605093"): {
        "name": "陈露",
        "paper_name": "Lu Chen",
        "institution": "上海交通大学",
        "department": "计算机学院",
        "research": "自然语言处理、对话系统与 Text-to-SQL",
        "evidence": "院系依据上海交通大学计算机学院教师主页。OpenAlex ID 与陈露的调查预设一致。",
        "faculty_url": "https://www.cs.sjtu.edu.cn/jiaoshiml/chenlu.html",
        "publications_url": "https://coai-sjtu.github.io/",
    },
    ("I183067930", "A5043098653"): {
        "name": "俞凯",
        "paper_name": "Kai Yu",
        "institution": "上海交通大学",
        "department": "计算机学院",
        "research": "语音与语言处理、对话系统",
        "evidence": "院系依据上海交通大学计算机学院教师主页。OpenAlex ID 与俞凯的调查预设一致。",
        "faculty_url": "https://www.cs.sjtu.edu.cn/jiaoshiml/yukai.html",
    },
}


class SearchUnavailable(Exception):
    pass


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
    name = institution_query(name)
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


def authors(name, institution, alias):
    variants = list(dict.fromkeys(value for value in [alias, *name_variants(name)] if value))
    keys = set().union(*(name_keys(value) for value in variants))
    candidates = {}
    for variant in variants:
        rows, _ = lookup(
            "authors", search=variant, filter=f"affiliations.institution.id:{institution}", per_page=12,
            select="id,display_name,display_name_alternatives,affiliations,works_count,cited_by_count,orcid,topics,last_known_institutions",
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
                "topics": [t["display_name"] for t in (row.get("topics") or [])[:2]],
                "recent": [a["display_name"] for a in (row.get("last_known_institutions") or [])[:2]],
            }
        if any(row["exact"] for row in candidates.values()):
            break
    # A verified course profile can still be shown when the index omits that ID.
    for (profile_institution, author_id), profile in CHECKED_AUTHOR_PROFILES.items():
        if profile_institution != institution or not (paper_name := profile.get("paper_name")):
            continue
        if not (keys & (name_keys(paper_name) | name_keys(profile["name"]))):
            continue
        row = candidates.setdefault(author_id, {
            "id": author_id, "name": paper_name, "years": [], "works": None, "citations": None,
            "orcid": None, "topics": [], "recent": [],
        })
        row["exact"] = True
    exact = [row for row in candidates.values() if row["exact"]]
    items = exact or list(candidates.values())[:8]
    orcid_ids = {row["id"]: row["orcid"].rstrip("/").rsplit("/", 1)[-1].upper()
                 for row in items if row["orcid"]}
    orcid_counts = Counter(orcid_ids.values())
    for row in items:
        row["shared_orcid"] = orcid_counts[orcid_ids.get(row["id"])] > 1
        if profile := CHECKED_AUTHOR_PROFILES.get((institution, row["id"])):
            row["checked_profile"] = profile
    return {"items": sorted(items, key=lambda row: "checked_profile" not in row)}


def publications(filter_value, page):
    rows, count = lookup("works", filter=filter_value, select=WORK_FIELDS,
                         per_page=10, page=page, sort="cited_by_count:desc")
    return {"total": count, "page": page, "items": [
        {"id": short_id(row["id"], "W"), "title": row["display_name"],
         "year": row["publication_year"], "citations": row["cited_by_count"],
         "venue": (((row.get("primary_location") or {}).get("source")) or {}).get("display_name")}
        for row in rows
    ]}


PHOTO_SLOTS = BoundedSemaphore(6)


def photo_read(url, params=None):
    # Only preset campus pages, their same-host images and fixed Wikidata, Commons, ORCID and Loop hosts.
    headers = {"User-Agent": "CiteTrace/1.0 (https://github.com/Joyce22317/CiteTrace)"}
    with requests.get(url, params=params, timeout=(3, 6), headers=headers, stream=True, allow_redirects=False) as r:
        if r.status_code != 200:
            raise ValueError("portrait unavailable")
        raw = bytearray()
        for chunk in r.iter_content(65536):
            raw.extend(chunk)
            if len(raw) > 2_000_000:
                raise ValueError("portrait too large")
        return bytes(raw)


@lru_cache(maxsize=48)
def candidate_photo(author_id, orcid, hour):
    try:
        if photo := course_photo(author_id, photo_read) or linked_photo(orcid, photo_read):
            return {"data": photo[0], "source": photo[1]}
    except (ValueError, OSError, KeyError, TypeError, AttributeError, requests.RequestException):
        pass
    return {}


def search(path, params):
    def term(key, required=True):
        value = " ".join(params.get(key, [""])[0].split())
        if len(value) > 160 or (required and not compact(value)):
            raise ValueError("请输入有效的姓名或机构名称。")
        return value

    if path == "/api/institutions":
        return institutions(term("name"))
    if path == "/api/portrait":
        if not PHOTO_SLOTS.acquire(blocking=False):
            return {}
        try:
            return candidate_photo(short_id(term("id"), "A"), term("orcid", False), int(monotonic() // 3600))
        finally:
            PHOTO_SLOTS.release()
    if path == "/api/presets":
        return {"items": [search("/api/preset", {"id":[key]}) | {"key":key} for key in PRESETS]}
    if path == "/api/preset":
        filename = PRESETS.get(term("id"))
        if not filename:
            raise FileNotFoundError
        preset = json.loads((ASSETS.parent / "configs" / filename).read_text(encoding="utf-8-sig"))
        scholar = preset["scholar"]
        return {key: scholar[key] for key in ("name", "affiliation", "aliases", "homepage", "openalex_id")} | {
            "work_keywords": preset["work_keywords"], "focus": preset["focus"],
            "plan": public_audit.campus_plan(scholar["name"])[1]}
    if path == "/api/authors":
        return authors(term("name"), short_id(term("institution"), "I"), term("alias", required=False))
    if path == "/api/examples":
        author_id = short_id(term("id"), "A")
        person = course_profiles().get(author_id)
        institution = None if person else short_id(term("institution"), "I")
        filters = "authorships.author.id:" + author_id
        filters += ",doi:" + "|".join(person["identity_dois"]) if person else ",authorships.institutions.id:" + institution
        try:
            rows, _ = lookup("works", filter=filters, select="id,title,publication_year,authorships",
                             per_page=6, sort="cited_by_count:desc")
        except SearchUnavailable:
            return {"fallback": filters, "institution": institution}
        return {"items": [{"id": short_id(r["id"], "W"), "title": r["title"], "year": r["publication_year"]}
                          for r in rows if any((a["author"].get("id") or "").endswith("/" + author_id)
                            and (not institution or any((org.get("id") or "").endswith("/" + institution)
                                 for org in a.get("institutions", []))) for a in r.get("authorships", []))][:2]}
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

    def send(self, value, status=200, kind="application/json", attachment=None, report=False):
        payload = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        policy = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                  "connect-src 'self' https://api.openalex.org; "
                  "object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if report:
            from .impact_report import REPORT_SCRIPT_HASH
            policy += f"; script-src {REPORT_SCRIPT_HASH}"
        self.send_header("Content-Security-Policy", policy)
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        try:
            url = urlsplit(self.path)
            if url.path == "/healthz":
                return self.send({"status": "ok"})
            if url.path == "/":
                return self.send((ASSETS / "public_ui.html").read_bytes(), kind="text/html")
            if url.path == "/samples/lu-chen-95.csv":
                return self.send((ASSETS.parent / "docs/samples/lu-chen-95.csv").read_bytes(),
                                 kind="text/csv", attachment="lu-chen-95.csv")
            for key in PRESETS:
                folder = key.replace("-", "_")
                if url.path == f"/samples/{folder}/report.html":
                    path = ASSETS.parent / "docs/samples" / folder / "report.html"
                    return self.send(path.read_bytes(), kind="text/html")
            if url.path == "/app.js":
                return self.send((ASSETS / "public_ui.js").read_bytes(), kind="text/javascript")
            if url.path.startswith("/api/audits/"):
                return self.send(public_audit.status(url.path.rsplit("/", 1)[-1]))
            if url.path.startswith("/audits/"):
                parts = url.path.split("/", 3)
                if len(parts) != 4:
                    raise FileNotFoundError
                data, extension = public_audit.artifact(parts[2], parts[3])
                if parts[3] in {"report.html", "original/report.html"}:
                    return self.send(data, kind="text/html", report=True)
                return self.send(data, kind="application/octet-stream", attachment=parts[3].rsplit("/", 1)[-1])
            params = parse_qs(url.query, max_num_fields=8)
            self.send(search(url.path, params))
        except ValueError as exc:
            self.send({"error": str(exc)}, 400)
        except SearchUnavailable as exc:
            fallback_names = []
            if url.path == "/api/authors":
                name = params.get("name", [""])[0].strip()
                alias = params.get("alias", [""])[0].strip()
                fallback_names = list(dict.fromkeys(value for value in [alias, *name_variants(name)] if value))
            institution = institution_query(params.get("name", [""])[0]) if url.path == "/api/institutions" else None
            self.send({"error": str(exc), "upstream": "openalex", "names": fallback_names, "institution": institution}, 503)
        except FileNotFoundError:
            self.send({"error": "找不到这个页面。"}, 404)

    def do_POST(self):
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        secure = origin == f"https://{host}" and bool(host)
        local = origin == f"http://{host}" and host in {
            f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"
        }
        if self.path != "/api/audits":
            return self.send({"error": "找不到这个操作。"}, 404)
        if not (secure or local) or self.headers.get_content_type() != "application/json":
            return self.send({"error": "请从 CiteTrace 网页提交调查。"}, 403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ValueError("调查请求大小有误。")
            token = public_audit.start(json.loads(self.rfile.read(length)))
            self.send({"id": token}, 202)
        except (ValueError, UnicodeError) as exc:
            self.send({"error": str(exc)}, 400)
        except public_audit.AuditBusy as exc:
            self.send({"error": str(exc)}, 429)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="CiteTrace 公开学术检索")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8766")))
    parser.add_argument("--host", default="0.0.0.0" if os.getenv("RENDER") else "127.0.0.1")
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"CiteTrace listening on {args.host}:{server.server_port}", flush=True)
        server.serve_forever()
