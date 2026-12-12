from __future__ import annotations

import os
import re
from urllib.parse import quote, urlsplit, urlunsplit

import pymupdf
from bs4 import BeautifulSoup

from .catalog import OA, S2, html_text, normalized
from .fulltext import clean
from .net import Unavailable, host
from .state import stable_id

DOMAINS = (
    "acm.org", "ieee.org", "aclweb.org", "isca-speech.org", "nobelprize.org",
    "nasonline.org", "nae.edu", "cas.cn", "cae.cn", "royalsociety.org", "aaai.org", "isca-archive.org",
    "ieee-ras.org", "neurips.cc", "thecvf.com", "futureprize.org",
)
TITLES = re.compile(r"(?i)(?:[12]\d{3}\s+)?(?:ACM|IEEE|ACL|ISCA|AAAI)\s+(?:life\s+)?Fellows?"
                    r"|Fellow of (?:the )?(?:ACM|IEEE|ACL|ISCA|AAAI|Royal Society)"
                    r"|Nobel (?:laureate|Prize (?:winner|laureate))|(?:won|received|awarded) (?:the )?Nobel Prize"
                    r"|Turing Award"
                    r"|Test of Time (?:Paper )?Awards?"
                    r"|PAMI (?:Young Researcher Award|Distinguished Researcher Award|(?:Mark )?Everingham Prize)"
                    r"|Longuet[-‑– ]Higgins Prize|Helmholtz Prize|Marr Prize"
                    r"|(?:member|foreign associate) of (?:the )?(?:National Academy of (?:Sciences|Engineering))"
                    r"|(?:中国科学院|中国工程院|外籍)院士|(?:ACM|IEEE|ACL|ISCA|AAAI)\s*会士")
TITLE_DOMAINS = {
    "IEEE": ("ieee.org", "ieee-ras.org"), "ACM": ("acm.org",), "ACL": ("aclweb.org",),
    "ISCA": ("isca-speech.org", "isca-archive.org"), "AAAI": ("aaai.org",),
    "TURING": ("acm.org",), "NOBEL": ("nobelprize.org",),
    "ACADEMY": ("nasonline.org", "nae.edu"), "院士": ("cas.cn", "cae.cn"),
    "TEST OF TIME": ("neurips.cc", "thecvf.com"), "PAMI": ("thecvf.com", "ieee.org"),
}


def official_domain(url, config):
    domain = host(url)
    if re.search(r"(?:^|\.)edu(?:\.[a-z]{2})?$|(?:^|\.)ac\.[a-z]{2}$", domain):
        return True
    return any(domain == d or domain.endswith("." + d) for d in [*DOMAINS, *config["official_domains"]])


def title_passages(page, name, distance_limit=260):
    alternate = " ".join(part.strip() for part in reversed(name.split(","))) if "," in name else name
    forms = [r"[\s.,-]+".join(re.escape(x.strip(",")) for x in form.split()) for form in {name, alternate}]
    pattern = r"(?<!\w)(?:" + "|".join(sorted(forms)) + r")(?!\w)"
    for person in list(re.finditer(pattern, page, re.I))[:30]:
        low = max(0, person.start()-220)
        high = min(len(page), person.end()+max(450, distance_limit + 60))
        context = page[low:high]
        for title in TITLES.finditer(context):
            absolute = low + title.start()
            distance = abs(absolute - person.start())
            if distance <= distance_limit:
                quote = page[min(person.start(), absolute):max(person.end(), low+title.end())]
                if distance_limit > 260 and len(quote.split()) > 22:
                    quote = title[0]
                yield distance, {"offset": person.start(), "title": title[0],
                                 "quote": quote,
                                 "context": page[max(0, low-120):high+140]}


def source_pages(raw):
    if raw.startswith(b"%PDF"):
        with pymupdf.open(stream=raw, filetype="pdf") as document:
            if document.page_count > 350:
                raise Unavailable("官方名录 PDF 超过解析页数上限")
            return [clean(page.get_text()) for page in document]
    return [html_text(raw)]


def biography_passages(raw, name):
    """Read a speaker biography as a single block, apart from other speakers and page navigation."""
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    for index, paragraph in enumerate(soup.find_all("p")):
        text = " ".join(paragraph.stripped_strings)
        heading, sep, bio = text.partition(":")
        if not sep or heading.strip().casefold() not in {"bio", "biography", "speaker bio"}:
            continue
        bio = bio.strip()
        for distance, snippet in title_passages(bio, name, 1300):
            if snippet["offset"] == 0:
                yield distance, {**snippet, "official_block": index, "context": bio}


def profile_passages(raw, name):
    """Read a named introduction followed by a paragraph continuing that biography."""
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    for index, paragraph in enumerate(soup.find_all("p")):
        intro = " ".join(paragraph.stripped_strings)
        if not re.match(r"(?i)(?:this (?:talk|event|seminar) featured[, :]+|(?:speaker|presenter)[: ]+)", intro):
            continue
        next_paragraph = paragraph.find_next_sibling()
        if next_paragraph is None or next_paragraph.name != "p":
            continue
        detail = " ".join(next_paragraph.stripped_strings)
        if not re.search(r"(?i)\b(?:she|he)\b", detail[:160]):
            continue
        bio = f"{intro} {detail}"
        for distance, snippet in title_passages(bio, name, 1050):
            if snippet["offset"] <= 100 and snippet["title"] in detail[:150]:
                yield distance, {**snippet, "official_block": index, "context": bio}


def extended_passages(raw, name):
    yield from biography_passages(raw, name)
    yield from profile_passages(raw, name)


class IdentityTools:
    def __init__(self, net, state, config):
        self.net, self.state, self.config = net, state, config

    def search_available(self):
        return bool(self.config.get("official_directories") or
                    (self.config["official_search"] and os.getenv("TAVILY_API_KEY")))

    def priority(self, authors, task):
        ids_by_slot = {slot: author["id"].rsplit("/", 1)[-1] for slot, author in enumerate(authors, 1)
                       if re.fullmatch(r"https://openalex\.org/A\d+", author.get("id") or "")}
        scores = {}
        unique_ids = list(dict.fromkeys(ids_by_slot.values()))
        for start in range(0, min(len(unique_ids), 200), 50):
            ids = unique_ids[start:start + 50]
            try:
                data = self.net.json(OA + "/authors", task, params={
                    "filter": "openalex_id:" + "|".join(ids), "per_page": len(ids),
                    "select": "id,summary_stats,cited_by_count",
                })
            except Unavailable as exc:
                self.state.event(task, "identity_priority_unavailable", reason=str(exc))
                break
            for row in data.get("results", []):
                stats = row.get("summary_stats") or {}
                scores[row["id"].rsplit("/", 1)[-1]] = (stats.get("h_index") or 0, row.get("cited_by_count") or 0)
        return {slot: scores[id_] for slot, id_ in ids_by_slot.items() if id_ in scores}

    def resolve(self, pair, slot, task):
        author = pair["citing"]["authors"][slot-1]
        details = {"slot": slot, **author, "sources": []}
        if author.get("id"):
            id_ = author["id"]
            if id_.startswith("https://openalex.org/"):
                url = OA + "/authors/" + id_.rsplit("/", 1)[-1]
                params = {}
            else:
                url = S2 + "/author/" + quote(id_, safe="")
                params = {"fields": "name,affiliations,externalIds,paperCount,url"}
            try:
                row = self.net.json(url, task, params=params)
                if normalized(row.get("display_name", row.get("name"))) == normalized(author["name"]):
                    details["profile"] = {k: row[k] for k in ("name", "display_name", "affiliations", "last_known_institutions", "externalIds", "orcid", "url") if k in row}
                    details["sources"].append(url)
                else:
                    details["identity_conflict"] = "数据库作者名与署名显示不一致"
            except Unavailable as exc:
                details["profile_error"] = str(exc)
        orcid = author.get("orcid") or (details.get("profile", {}).get("externalIds") or {}).get("ORCID")
        if orcid:
            id_ = orcid.rsplit("/", 1)[-1]
            url = f"https://pub.orcid.org/v3.0/{quote(id_, safe='')}/person"
            try:
                raw = self.net.json(url, task)
                details["orcid_record"] = {k: raw[k] for k in ("name", "other-names", "researcher-urls") if k in raw}
                details["sources"].append(url)
            except Unavailable as exc:
                details["orcid_error"] = str(exc)
        return details

    def discover(self, pair, slot, task):
        author = pair["citing"]["authors"][slot-1]
        options = list(self.config.get("official_directories", []))
        if self.config["official_search"] and os.getenv("TAVILY_API_KEY"):
            aff = author["affiliations"][0][:100] if author["affiliations"] else ""
            name = " ".join(part.strip() for part in reversed(author["name"].split(",")))
            text = f'"{name}" (Fellow OR Academy OR Turing OR Nobel OR "Young Researcher Award" OR "Test of Time Award") {aff} biography'
            try:
                work_title = pair["citing"]["title"][:180]
                paper_awards = self.search(f'"{work_title}" (award OR prize OR honors)', task, limit=5)
                options.extend([row["url"] for row in paper_awards if row.get("url") and
                                official_domain(row["url"], self.config)][:2])
            except Unavailable as exc:
                self.state.event(task, "paper_award_search_failed", slot=slot, reason=str(exc))
            try:
                rows = self.search(text, task)
                options.extend(row["url"] for row in rows if row.get("url"))
                hints = [hit for row in rows for hit in title_passages(
                    f'{row.get("title") or ""} {row.get("content") or ""}', name)]
                if hints:
                    # Search snippets guide discovery only. They are never stored as identity evidence.
                    _, hint = min(hints, key=lambda item: item[0])
                    title = re.sub(r"^[12]\d{3}\s+", "", hint["title"])
                    domains = next((value for keyword, value in TITLE_DOMAINS.items()
                                    if keyword in title.upper()), ())
                    official_rows = self.search(f'"{name}" "{title}" site:edu', task, limit=10)
                    if domains and not any(official_domain(row.get("url") or "", self.config) for row in official_rows):
                        sites = " OR ".join(f"site:{domain}" for domain in domains)
                        official_rows = self.search(f'"{name}" "{title}" {sites}', task, limit=10)
                    options[0:0] = [row["url"] for row in official_rows if row.get("url")]
            except Unavailable as exc:
                self.state.event(task, "official_search_failed", slot=slot, reason=str(exc))
        return [url for url in dict.fromkeys(options)
                if url.startswith("https://") and official_domain(url, self.config)][:8]

    def search(self, query, task, limit=8):
        lookup = self.net.json("https://api.tavily.com/search", task, payload={
            "query": query, "search_depth": "basic", "max_results": limit,
            "include_raw_content": False, "include_answer": False, "auto_parameters": False,
        })
        return lookup.get("results") or []

    def read_official(self, pair, slot, url, task):
        if not official_domain(url, self.config):
            raise Unavailable("身份来源不属于配置允许的官方机构域名")
        parsed = urlsplit(url)
        extension = "pdf" if parsed.path.lower().endswith(".pdf") else "html"
        try:
            raw, source = self.net.get(url, task, limit=12_000_000, extension=extension)
        except Unavailable as exc:
            # Some official directory URLs redirect to HTTP only when the trailing slash is absent.
            if extension != "html" or parsed.query or parsed.path.endswith("/") or "要求 HTTPS" not in str(exc):
                raise
            canonical = urlunsplit(parsed._replace(path=parsed.path + "/", fragment=""))
            raw, source = self.net.get(canonical, task, limit=12_000_000, extension=extension)
        if not official_domain(source["url"], self.config):
            raise Unavailable("身份来源跳转至未登记的官方域名")
        person = pair["citing"]["authors"][slot-1]
        pages = source_pages(raw)
        is_pdf = raw.startswith(b"%PDF")
        matches = [(distance, snippet | {"official_page": i, "official_pdf": is_pdf})
                   for i, page in enumerate(pages, 1)
                   for distance, snippet in title_passages(page, person["name"], 520 if is_pdf else 260)]
        if not is_pdf:
            matches.extend((distance, snippet | {"official_page": 1, "official_pdf": False})
                           for distance, snippet in extended_passages(raw, person["name"]))
        passages = sorted(matches, key=lambda item: item[0])[:8]
        evidence = []
        for _, snippet in passages:
            sample = snippet | {"source_url": source["url"], "snapshot": source["snapshot"],
                                "type": "identity", "pair_id": pair["id"], "author_slot": slot,
                                "author": person, "work_id": pair["citing"]["id"]}
            location = [snippet["official_page"], snippet["offset"], snippet["title"]]
            if "official_block" in snippet:
                location.insert(0, snippet["official_block"])
            sample["id"] = stable_id("I", [pair["id"], slot, source["snapshot"], *location])
            evidence.append(sample)
        return evidence
