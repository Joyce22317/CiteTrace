from __future__ import annotations

import os
import re
from urllib.parse import quote

import pymupdf

from .catalog import OA, S2, html_text, normalized
from .fulltext import clean
from .net import Unavailable, host
from .state import stable_id

DOMAINS = (
    "acm.org", "ieee.org", "aclweb.org", "isca-speech.org", "nobelprize.org",
    "nasonline.org", "nae.edu", "cas.cn", "cae.cn", "royalsociety.org", "aaai.org", "isca-archive.org",
)
TITLES = re.compile(r"(?i)(?:[12]\d{3}\s+)?(?:ACM|IEEE|ACL|ISCA|AAAI)\s+(?:life\s+)?Fellows?"
                    r"|Fellow of (?:the )?(?:ACM|IEEE|ACL|ISCA|AAAI|Royal Society)"
                    r"|Nobel (?:Prize|laureate)|Turing Award"
                    r"|(?:member|foreign associate) of (?:the )?(?:National Academy of (?:Sciences|Engineering))"
                    r"|(?:中国科学院|中国工程院|外籍)院士|(?:ACM|IEEE|ACL|ISCA|AAAI)\s*会士")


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


class IdentityTools:
    def __init__(self, net, state, config):
        self.net, self.state, self.config = net, state, config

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
            text = f'"{name}" (ACM IEEE ACL ISCA AAAI Fellow OR Academy OR Turing OR Nobel) {aff} faculty biography'
            try:
                lookup = self.net.json("https://api.tavily.com/search", task, payload={
                    "query": text, "search_depth": "basic", "max_results": 6,
                    "include_raw_content": False, "include_answer": False, "auto_parameters": False,
                })
                options.extend(row["url"] for row in lookup.get("results", []) if row.get("url"))
            except Unavailable as exc:
                self.state.event(task, "official_search_failed", slot=slot, reason=str(exc))
        return [url for url in dict.fromkeys(options) if official_domain(url, self.config)][:8]

    def read_official(self, pair, slot, url, task):
        if not official_domain(url, self.config):
            raise Unavailable("身份来源不属于配置允许的官方机构域名")
        raw, source = self.net.get(url, task, limit=12_000_000,
                                   extension="pdf" if url.split("#")[0].endswith(".pdf") else "html")
        if not official_domain(source["url"], self.config):
            raise Unavailable("身份来源跳转至未登记的官方域名")
        person = pair["citing"]["authors"][slot-1]
        pages = source_pages(raw)
        is_pdf = raw.startswith(b"%PDF")
        matches = [(distance, snippet | {"official_page": i, "official_pdf": is_pdf})
                   for i, page in enumerate(pages, 1)
                   for distance, snippet in title_passages(page, person["name"], 520 if is_pdf else 260)]
        passages = sorted(matches, key=lambda item: item[0])[:8]
        evidence = []
        for _, snippet in passages:
            sample = snippet | {"source_url": source["url"], "snapshot": source["snapshot"],
                                "type": "identity", "pair_id": pair["id"], "author_slot": slot,
                                "author": person, "work_id": pair["citing"]["id"]}
            sample["id"] = stable_id("I", [pair["id"], slot, source["snapshot"], snippet["official_page"],
                                           snippet["offset"], snippet["title"]])
            evidence.append(sample)
        return evidence
