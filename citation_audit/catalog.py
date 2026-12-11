from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote

from bs4 import BeautifulSoup

from .net import Unavailable
from .state import stable_id

OA = "https://api.openalex.org"
S2 = "https://api.semanticscholar.org/graph/v1"
S2_FIELDS = "title,year,citationCount,authors,externalIds,openAccessPdf,url,publicationDate,venue"


def normalized(text):
    value = unicodedata.normalize("NFKD", text or "").casefold()
    return "".join(c for c in value if c.isalnum())


def html_text(raw):
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    for element in soup(["script", "style", "noscript", "template"]):
        element.decompose()
    return " ".join(soup.stripped_strings)


def in_range(work, years):
    return isinstance(work.get("year"), int) and years[0] <= work["year"] <= years[1]


def later(work, prior):
    if not work.get("year") or work["year"] < prior["year"]:
        return False
    if work.get("date") and prior.get("date") and work["year"] == prior["year"]:
        if all(len(x) >= 10 and not x.endswith("-01-01") for x in [work["date"], prior["date"]]):
            return work["date"] >= prior["date"]
    return True


def doi_clean(value):
    return (value or "").lower().removeprefix("https://doi.org/").removeprefix("doi:")


def normalize_work(row, source):
    if source == "openalex":
        ids = row.get("ids") or {}
        locations = row.get("locations") or []
        locations = [x for x in locations if x.get("is_oa") or "aclanthology.org" in (x.get("landing_page_url") or "")]
        versions = [url for item in locations for url in (item.get("pdf_url"), item.get("landing_page_url")) if url]
        doi = doi_clean(row.get("doi"))
        if doi.startswith("10.18653/v1/"):
            versions.insert(0, f"https://aclanthology.org/{doi.split('/v1/')[1]}.pdf")
        arxiv = next((m[1] for url in versions if (m := re.search(r"arxiv\.org/(?:pdf|abs|html)/([^?#]+)", url))), None)
        if doi.startswith("10.48550/arxiv."):
            arxiv = arxiv or doi.split("arxiv.", 1)[1]
        authors = [{
            "name": x.get("raw_author_name") or x["author"].get("display_name"),
            "id": x["author"].get("id"), "orcid": x["author"].get("orcid"),
            "affiliations": sorted(set([i["display_name"] for i in x.get("institutions", [])]
                                       + (x.get("raw_affiliation_strings") or []))),
        } for x in row.get("authorships", [])]
        if arxiv:
            versions.insert(0, "https://arxiv.org/pdf/" + re.sub(r"\.pdf$", "", arxiv))
        versions = [url.replace("http://", "https://", 1) if url.startswith("http://") else url for url in versions]
        return {"id": row["id"], "title": row.get("title") or row.get("display_name"),
                "year": row.get("publication_year"), "date": row.get("publication_date"), "doi": doi,
                "arxiv": arxiv, "authors": authors, "cited": row.get("cited_by_count") or 0,
                "versions": list(dict.fromkeys(versions)), "external_ids": ids, "source": source,
                "source_url": row["id"], "outgoing": row.get("referenced_works") or [],
                "topics": [t["display_name"] for t in (row.get("topics") or [])]}
    ids = row.get("externalIds") or {}
    doi = doi_clean(ids.get("DOI"))
    arxiv = ids.get("ArXiv")
    versions = []
    if doi.startswith("10.18653/v1/"):
        versions.append(f"https://aclanthology.org/{doi.split('/v1/')[1]}.pdf")
    if (row.get("openAccessPdf") or {}).get("url"):
        versions.append(row["openAccessPdf"]["url"])
    if arxiv:
        versions.append("https://arxiv.org/pdf/" + arxiv)
    return {"id": row["paperId"], "title": row.get("title"), "year": row.get("year"),
            "date": row.get("publicationDate"), "doi": doi, "arxiv": arxiv,
            "authors": [{"name": a["name"], "id": a.get("authorId"), "affiliations": []}
                        for a in row.get("authors") or [] if a.get("name")],
            "cited": row.get("citationCount") or 0, "versions": list(dict.fromkeys(versions)),
            "external_ids": ids, "source": source, "source_url": row.get("url")}


def duplicate_keys(work):
    keys = {("id", work["id"])}
    if work.get("doi"):
        keys.add(("doi", work["doi"]))
    if work.get("arxiv"):
        keys.add(("arxiv", re.sub(r"(?:v\d+)?(?:\.pdf)?$", "", work["arxiv"])))
    authors = work.get("authors") or []
    if authors and len(normalized(work.get("title"))) > 16:
        keys.add(("bibliography", normalized(work["title"]) + ":" + normalized(authors[0]["name"])))
    return keys


def roster_match(item, aliases):
    names = [item.get("name"), item.get("display_name"), *item.get("display_name_alternatives", [])]
    return bool({normalized(x) for x in names if x} & aliases)


class Catalog:
    def __init__(self, net, state, config):
        self.net, self.state, self.config = net, state, config
        self.source = config["source"]

    def oa(self, path, **params):
        return self.net.json(OA + path, "catalog", params=params)

    def s2(self, path, **params):
        return self.net.json(S2 + path, "catalog", params=params)

    def resolve(self):
        user = self.config["scholar"]
        names = [user["name"], *user.get("aliases", [])]
        aliases = {normalized(x) for x in names}
        institutions = [user.get("affiliation", ""), *user.get("affiliation_aliases", [])]
        institutions = [normalized(x) for x in institutions if x]
        profile = None
        if user.get("homepage"):
            body, meta = self.net.get(user["homepage"], "catalog")
            profile_text = html_text(body)
            if not any(a in normalized(profile_text) for a in aliases):
                raise Unavailable("主页未显示输入姓名")
            profile = meta
        anchor_checks = []
        for doi in user.get("identity_dois", [])[:5]:
            try:
                if self.source == "openalex":
                    paper = self.oa("/works/https://doi.org/" + quote(doi_clean(doi), safe="/"))
                else:
                    paper = self.s2("/paper/DOI:" + quote(doi_clean(doi), safe="/"), fields=S2_FIELDS)
                work = normalize_work(paper, self.source)
                anchor_checks.append({"doi": doi, "title": work["title"], "authors": work["authors"]})
            except Unavailable as exc:
                self.state.event("catalog", "identity_anchor_failed", doi=doi, reason=str(exc))
        if self.source == "openalex":
            explicit = user.get("openalex_id")
            orcid = user.get("orcid")
            if explicit:
                id_ = explicit.rstrip("/").split("/")[-1]
                if not re.fullmatch(r"A\d+", id_):
                    raise Unavailable("OpenAlex Author ID 无效")
                pool = [self.oa("/authors/" + id_)]
            elif orcid:
                safe = orcid.rstrip("/").split("/")[-1]
                if not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", safe):
                    raise Unavailable("ORCID 格式无效")
                pool = self.oa("/authors", filter="orcid:" + safe, per_page=30).get("results", [])
            else:
                pool = [a for name in names for a in self.oa("/authors", search=name, per_page=40).get("results", [])]
            key = "id"
        else:
            explicit = user.get("s2_id")
            fields = "name,affiliations,externalIds,paperCount,url"
            orcid = user.get("orcid")
            if explicit or orcid:
                id_ = explicit or "ORCID:" + orcid.rstrip("/").split("/")[-1]
                if not re.fullmatch(r"\d+|ORCID:\d{4}-\d{4}-\d{4}-\d{3}[\dX]", id_):
                    raise Unavailable("Semantic Scholar ID / ORCID 无效")
                pool = [self.s2("/author/" + id_, fields=fields)]
            else:
                pool = [a for name in names for a in self.s2("/author/search", query=name, fields=fields, limit=40).get("data", [])]
            key = "authorId"
        candidate_records = []
        for id_, row in {r[key]: r for r in pool if r.get(key)}.items():
            affiliations = (row.get("affiliations") or []) + (row.get("last_known_institutions") or [])
            afftext = normalized(" ".join(str(x) for x in affiliations))
            topics = [t["display_name"] for t in (row.get("topics") or [])]
            matches = [a for a in anchor_checks if any(x["id"] == id_ and normalized(x["name"]) in aliases for x in a["authors"])]
            name_match = roster_match(row, aliases) or bool(matches)
            aff = any(i in afftext for i in institutions)
            listed_topics = user.get("research_terms", [])
            research = any(normalized(k) in normalized(" ".join(topics)) for k in listed_topics)
            if not name_match:
                accepted = False
            elif explicit or orcid:
                accepted = bool(matches) or aff or (not institutions and bool(explicit or orcid))
            else:
                accepted = bool(matches) or (aff and (research or not listed_topics))
            candidate_records.append({"id": id_, "record": row, "name_match": name_match, "affiliation_match": aff,
                                      "research_match": research, "anchors": matches, "eligible": accepted})
        candidates = [x for x in candidate_records if x["eligible"]]
        self.state.put("catalog", "resolution", {"candidates": candidate_records, "homepage": profile,
                                                  "anchors": anchor_checks})
        if len(candidates) != 1:
            raise Unavailable(f"身份未消歧（{len(candidates)} 个满足条件的记录），请补充可核实的作者 ID、机构或作品 DOI")
        return {"person": user, "author_id": candidates[0]["id"], "homepage": profile,
                "record": candidates[0]["record"], "anchors": candidates[0]["anchors"],
                "rule": "姓名与作者 ID 一致，并用机构、研究领域或署名锚点交叉核实"}

    def publications(self, id_):
        count = self.config["publication_scan"]
        pages = []
        if self.source == "openalex":
            years = self.config["work_years"]
            for offset in range(0, count, 100):
                response = self.oa("/works", filter=f"authorships.author.id:{id_.split('/')[-1]},publication_year:{years[0]}-{years[1]}",
                                   per_page=min(100, count), page=offset // 100 + 1, sort="cited_by_count:desc")
                pages.extend(response.get("results", []))
                if len(pages) < offset + min(100, count):
                    break
        else:
            for offset in range(0, count, 100):
                response = self.s2(f"/author/{id_}/papers", offset=offset, limit=min(100, count - offset), fields=S2_FIELDS)
                pages.extend(response.get("data", []))
                if response.get("next") is None:
                    break
        return [normalize_work(w, self.source) for w in pages[:count] if w.get("id") or w.get("paperId")]

    def incoming(self, seed):
        limit = self.config["candidate_scan"]
        result = []
        if self.source == "openalex":
            for offset in range(0, limit, 100):
                response = self.oa("/works", filter="cites:" + seed["id"].split("/")[-1],
                                   per_page=min(100, limit), page=offset // 100 + 1, sort="cited_by_count:desc")
                batch = response.get("results", [])
                result.extend(normalize_work(w, self.source) for w in batch)
                if len(batch) < min(100, limit):
                    break
        else:
            for offset in range(0, limit, 100):
                response = self.s2(f"/paper/{seed['id']}/citations", offset=offset,
                                   limit=min(100, limit - offset), fields=S2_FIELDS)
                result.extend(normalize_work(x["citingPaper"], self.source) for x in response.get("data", [])
                              if (x.get("citingPaper") or {}).get("paperId"))
                if response.get("next") is None:
                    break
        return result[:limit]

    def select(self, works, count, rules, reason):
        ordered = sorted(works, key=rules)
        rows, picked, groups = [], [], []
        for work in ordered:
            exclude = reason(work)
            keys = duplicate_keys(work)
            duplicate = next((group for group in groups if group[0] & keys), None)
            if exclude:
                status = exclude
            elif duplicate:
                status = "版本归并"
                duplicate[0].update(keys)
                if duplicate[1]:
                    kept = duplicate[1]
                    kept["versions"] = list(dict.fromkeys(kept["versions"] + work["versions"]))
                    kept.setdefault("merged_records", []).append(work["id"])
            elif len(picked) >= count:
                status = "超出核查上限"
                groups.append((keys, None))
            else:
                status = "纳入"
                picked.append(work)
                groups.append((keys, work))
            rows.append({"work": work, "status": status, "merged_into": duplicate[1]["id"] if duplicate and duplicate[1] else None})
        return picked, rows

    def build(self):
        if existing := self.state.get("catalog", "result"):
            return existing
        identity = self.resolve()
        papers = self.publications(identity["author_id"])
        rule = self.config["representative_rule"]
        words = self.config.get("work_keywords", [])
        def outside(work):
            if not work.get("title") or not in_range(work, self.config["work_years"]):
                return "缺标题或超出代表作发表年份"
            if not any(a["id"] == identity["author_id"] for a in work["authors"]):
                return "未匹配目标署名"
            if any(normalized(x) in normalized(work["title"]) for x in self.config.get("work_exclude_title_terms", [])):
                return "排除配置指定的代表作标题类型"
            if words and not any(normalized(x) in normalized(work["title"] + " " + " ".join(work.get("topics", []))) for x in words):
                return "超出配置的研究范围"
            return None
        reps, publication_rows = self.select(
            papers, self.config["representatives"],
            lambda w: (-(w["cited"] if rule == "most_cited" else (w["year"] or 0)), w["id"]), outside)
        if not reps:
            raise Unavailable("已确认身份的发表记录中无符合配置的代表作")
        groups, pairs = [], []
        for rep in reps:
            rep["selection_reason"] = f"在扫描记录内按 {rule} 排序达到入选上限，入选时数据库被引 {rep['cited']} 次"
            try:
                incoming = self.incoming(rep)
                error = None
            except Unavailable as exc:
                incoming, error = [], str(exc)
            mode = self.config["candidate_rule"]
            def ranking(w):
                rank = (0 if w["versions"] else 1) if mode == "open_then_cited" else 0
                title = normalized(w["title"])
                terms = self.config.get("candidate_keywords", [])
                topic_rank = 1 if terms and not any(normalized(x) in title for x in terms) else 0
                kind_rank = int(any(normalized(x) in title for x in self.config.get("candidate_deprioritize_terms", [])))
                return rank, topic_rank, kind_rank, -(w["year"] or 0) if mode == "recent" else -w["cited"], w["id"]
            def exclusion(w):
                if not w.get("title") or not in_range(w, self.config["citation_years"]) or not later(w, rep):
                    return "缺标题或年份不在后续调查窗口"
                if duplicate_keys(w) & duplicate_keys(rep):
                    return "同一作品"
                if self.source == "openalex" and rep["id"] not in w["outgoing"]:
                    return "未能回查直接引文边"
                return None
            filtered, rows = self.select(incoming, self.config["candidates_per_work"], ranking, exclusion)
            groups.append({"representative": rep, "candidates": rows, "retrieved": len(incoming), "error": error,
                           "relation": "Semantic Scholar citations → citingPaper" if self.source == "semantic_scholar" else "OpenAlex cites + referenced_works 交叉检查"})
            pairs.extend({"id": stable_id("P", [rep["id"], w["id"]]), "target": rep, "citing": w}
                         for w in filtered)
        result = {"identity": identity, "publication_rows": publication_rows, "groups": groups, "pairs": pairs}
        self.state.put("catalog", "result", result)
        return result
