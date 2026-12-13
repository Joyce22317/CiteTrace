from __future__ import annotations

import re
import threading
from urllib.parse import urljoin

import pymupdf
from bs4 import BeautifulSoup

from .catalog import OA, doi_clean, normalized
from .net import Unavailable
from .state import stable_id


REFS = re.compile(r"(?im)^\s*(?:(?:\d+(?:\.\d+)*|[IVXLCDM]+)[.)]?\s+)?(?:references(?:\s+and\s+notes)?|bibliography|works cited|literature cited|参考文献)\s*[:：.]?\s*$")
WS = re.compile(r"\s+")
LIGATURES = str.maketrans({"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl", "\u00ad": ""})
ASSESSMENT = re.compile(r"(?i)\b(?:strong|competitive|effective|ineffective|outperform\w*|superior|"
                        r"high[- ]quality|limitation\w*|weak\w*|lack\w*|failed|robust|efficient)\b"
                        r"|有效|高质量|优于|局限|不足|稳健")


def clean(text):
    return WS.sub(" ", re.sub(r"(?<=\w)-[ \t]*\r?\n[ \t]*(?=[a-z])", "", text.translate(LIGATURES))).strip()


def parse(raw, url):
    if raw.startswith(b"%PDF"):
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if not doc.page_count or doc.page_count > 500:
                raise Unavailable("PDF 页数不在解析范围内")
            pages = []
            characters = 0
            for page in doc:
                raw_blocks = page.get_text("blocks")
                # Default extraction follows the underlying reading order, including column order.
                blocks = [b[4] for b in raw_blocks if b[6] == 0 and len(b[4].strip()) > 1]
                text = "\n".join(blocks)
                characters += len(text)
                if characters > 4_000_000:
                    raise Unavailable("PDF 正文超过解析字符上限")
                pages.append(text)
        return {"kind": "pdf", "pages": pages, "title": "", "doi": ""}
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    title = soup.find("meta", attrs={"name": "citation_title"})
    doi = soup.find("meta", attrs={"name": "citation_doi"})
    article = soup.select_one("article, main .ltx_document, .ltx_document, #body, .article-body, .article__body")
    if not article:
        raise Unavailable("HTML 无可辨识的论文正文")
    for x in article.select("script,style,nav,header .ltx_role_affiliationtext"):
        x.decompose()
    sections = []
    for node in article.select("h1,h2,h3,h4,h5,h6,p,li,.ltx_bibitem,[role=doc-biblioentry]"):
        # Nested paragraphs must not duplicate citation markers or reference entries.
        if node.find_parent(["li", "p"]) or node.find_parent(class_="ltx_bibitem") or node.find_parent(attrs={"role":"doc-biblioentry"}):
            continue
        sections.append(node.get_text(" ", strip=True))
    return {"kind": "html", "pages": ["\n".join(sections)], "title": title.get("content", "") if title else "",
            "doi": doi.get("content", "") if doi else ""}


def compact_arxiv(url):
    m = re.search(r"arxiv\.org/(?:abs|pdf|html)/([^?#]+)", url)
    return re.sub(r"(?:v\d+)?(?:\.pdf)?$", "", m[1]) if m else ""


def heading_matches(work, document, url):
    title = normalized(work["title"])
    first = clean(document["pages"][0]) if document["pages"] else ""
    known_arxiv = re.sub(r"(?:v\d+)?(?:\.pdf)?$", "", work.get("arxiv") or "")
    same_arxiv = bool(known_arxiv and compact_arxiv(url) == known_arxiv)
    if known_arxiv and compact_arxiv(url) and compact_arxiv(url) != known_arxiv:
        return False
    # A repository cover sheet can precede the paper. Require an exact title
    # and an author on the same page, never just a match in later references.
    if len(title) < 12:
        return False
    if title not in normalized(first[:2600]) and title != normalized(document["title"]):
        if document.get("kind") != "pdf" or len(document["pages"]) < 2:
            return False
        first = clean(document["pages"][1])
        if title not in normalized(first[:1500]) or not any(
                normalized(a.get("name")) and normalized(a["name"]) in normalized(first[:2000])
                for a in work.get("authors", [])[:4]):
            return False
    if document.get("doi") and work.get("doi") and doi_clean(document["doi"]) != work["doi"]:
        return title == normalized(document["title"]) and any(
            normalized(a["name"].split()[-1]) in normalized(first[:900])
            for a in work["authors"] if a.get("name"))
    if same_arxiv:
        return True
    authors = [a["name"].split()[-1] for a in work.get("authors", [])[:4] if a.get("name")]
    return not authors or any(normalized(a) in normalized(first[:2000]) for a in authors)


def bibliography(document, target):
    pages = document["pages"]
    title = normalized(target["title"])
    if not title:
        return None
    # A thesis or long paper may list "References" in its table of contents.
    # Match the latest actual heading preceding this record.
    for pi in reversed(range(len(pages))):
        for header in reversed(list(REFS.finditer(pages[pi]))):
            rest = "\n".join([pages[pi][header.end():], *pages[pi+1:]])
            if title in normalized(clean(rest)):
                break
        else:
            continue
        break
    else:
        return None
    # Map normalized characters to offsets so title matching survives PDF line wraps.
    ref = clean(rest)
    offsets = [offset for offset, ch in enumerate(ref) for _ in normalized(ch)]
    start = normalized(ref).find(title)
    if start < 0 or start + len(title) > len(offsets):
        return None
    start_offset, end_offset = offsets[start], offsets[start+len(title)-1] + 1
    before = ref[max(0, start_offset-320):start_offset]
    after = ref[end_offset:end_offset+170]
    name = target["authors"][0]["name"] if target["authors"] else ""
    author = name.split(",", 1)[0].strip() if "," in name else (name.split() or [""])[-1]
    if not author:
        return None
    authors_found = list(re.finditer(re.escape(author), before, re.I))
    if not authors_found:
        return None
    candidates = [(x, len(before)-x.start()) for x in authors_found if x.start() == 0 or not before[x.start()-1].isalnum()]
    if not candidates:
        return None
    matched_author = candidates[-1][0]
    marker_match = list(re.finditer(r"\[\s*(\d{1,4})\s*\]", before[:matched_author.start()]))
    number = marker_match[-1][1] if marker_match and len(before) - marker_match[-1].end() < 260 else ""
    entry_before = before[matched_author.start():]
    year_pattern = r"\b((?:19|20)\d{2}[a-z]?)\b"
    leading = re.search(year_pattern + r"[\s.,;:()]*$", entry_before, re.I)
    trailing = re.search(year_pattern, after[:90], re.I)
    trailing_label = re.search(r",\s*((?:19|20)\d{2}[a-z])\.(?=\s|$)", after, re.I)
    if leading:
        years = [leading[1].lower()]
    elif trailing_label and abs(int(trailing_label[1][:4]) - target["year"]) <= 2:
        years = [trailing_label[1].lower()]
    elif trailing and abs(int(trailing[1][:4]) - target["year"]) <= 2:
        years = [trailing[1].lower()]
    else:
        years = [str(target["year"])]
    return {"page_index": pi, "body": [*pages[:pi], pages[pi][:header.start()]],
            "author": author, "years": years, "numeric": number,
            "snippet": clean((before[max(0, matched_author.start()-35):] + ref[start_offset:end_offset]
                              + after[:85]))}


def locate(document, target):
    ref = bibliography(document, target)
    if not ref:
        return []
    surname = re.escape(ref["author"])
    years = "|".join(re.escape(v) for v in ref["years"])
    # Adjacent author–date and narrative style. Never match arbitrary years or a surname in isolation.
    author_date = re.compile(
        rf"(?<![\w-]){surname}(?:\s+et\s+al\.?|(?:,?\s+(?:and|&)\s+[\w’'-]+)?)"
        rf"\s*,?\s*[\[(]?\s*(?:{years})\b[\])]?", re.I)
    numeric = re.compile(r"\[\s*\d{1,4}(?:\s*[,;–—−-]\s*\d{1,4})*\s*\]") if ref["numeric"] else None
    prefix, separator, _ = target["title"].partition(":")
    alias = prefix.strip() if separator and re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{3,19}", prefix.strip()) else ""
    alias_pattern = re.compile(rf"(?<![\w-]){re.escape(alias)}(?![\w-])", re.I) if alias else None
    alias_linked = False
    alias_spans = []
    spans = []
    for pi, raw in enumerate(ref["body"]):
        page = clean(raw)
        matches = [(m, False) for m in author_date.finditer(page)]
        if numeric:
            for m in numeric.finditer(page):
                indices = {int(n) for n in re.findall(r"\d+", m[0])}
                for lo, hi in re.findall(r"(\d+)\s*[-–—−]\s*(\d+)", m[0]):
                    if 0 <= int(hi) - int(lo) <= 100:
                        indices.update(range(int(lo), int(hi)+1))
                if int(ref["numeric"]) in indices:
                    matches.append((m, len(indices) > 1))
        formal = [(m, group, False) for m, group in matches]
        indirect = []
        if alias_pattern:
            for mention in alias_pattern.finditer(page):
                if any(abs(m.start()-mention.start()) <= 65 for m, _ in matches):
                    alias_linked = True
                    continue
                nearby = page[max(0, mention.start()-100):mention.end()+140]
                if ASSESSMENT.search(nearby):
                    indirect.append((mention, False, True))
        for marker, grouped, named in sorted(formal + indirect, key=lambda v: v[0].start()):
            left, right = page.rfind("(", max(0, marker.start()-320), marker.start()+1), page.find(")", marker.end(), marker.end()+320)
            if left >= 0 and right > marker.end() and ")" not in page[left:marker.start()]:
                grouped |= ";" in page[left:right] or bool(re.search(r"\d{4},\s+\d{4}", page[left:right]))
            left_window = page[max(0, marker.start()-210):marker.start()]
            right_window = page[marker.end():marker.end()+220]
            before = list(re.finditer(r"\S+", left_window))
            after = list(re.finditer(r"\S+", right_window))
            lo = before[-min(len(before), 11)].start() if before else len(left_window)
            hi = after[min(len(after), 8)-1].end() if after else 0
            excerpt = (left_window[lo:] + marker[0] + right_window[:hi]).strip()
            bounds = (max(0, marker.start()-310), min(len(page), marker.end()+370))
            span = {"page": pi+1, "offset": marker.start(), "marker": marker[0], "grouped": grouped,
                    "quote": excerpt, "context": page[bounds[0]:bounds[1]], "reference": ref["snippet"],
                    "reference_start_page": ref["page_index"]+1}
            if named:
                alias_spans.append(span | {"named_reference": True})
            else:
                spans.append(span)
    return (alias_spans[:8] + spans) if alias_linked else spans


def public_versions(work):
    """Resolve known repository identifiers even when OpenAlex is unavailable."""
    urls = []
    doi = doi_clean(work.get("doi"))
    acl = re.fullmatch(r"10\.18653/v1/([a-z0-9._-]+)", doi, re.I)
    if acl:
        code = acl[1]
        if re.fullmatch(r"[a-z]\d{2}-\d+", code):
            code = code.upper()
        urls.append(f"https://aclanthology.org/{code}.pdf")
    arxiv = work.get("arxiv") or (doi.removeprefix("10.48550/arxiv.") if doi.startswith("10.48550/arxiv.") else "")
    if arxiv:
        arxiv = re.sub(r"^arxiv\.", "", arxiv, flags=re.I).removesuffix(".pdf")
        if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-zA-Z.-]+/\d{7})(?:v\d+)?", arxiv):
            urls.extend(f"https://arxiv.org/{kind}/{arxiv}" for kind in ("pdf", "html"))
    return urls


class Fulltext:
    def __init__(self, state, net):
        self.state, self.net = state, net
        self.documents = {}
        self.lock = threading.RLock()

    def open_snapshot(self, version):
        raw = self.state.read(version["snapshot"])
        key = version["snapshot"]
        with self.lock:
            if key not in self.documents:
                self.documents[key] = parse(raw, version["url"])
            return self.documents[key]

    def fetch(self, work, url, task):
        raw, meta = self.net.get(url, task, extension="pdf" if ".pdf" in url or "/pdf/" in url else "body")
        soup = None
        if not raw.startswith(b"%PDF"):
            soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
        pdf = soup.find("meta", attrs={"name": "citation_pdf_url"}) if soup else None
        if pdf and pdf.get("content"):
            pdf_url = urljoin(meta["url"], pdf["content"])
            try:
                _, pdf_meta = self.net.get(pdf_url, task, extension="pdf")
                return self.checked_version(work, pdf_meta)
            except Unavailable as exc:
                self.state.event(task, "pdf_alternative_failed", source=pdf_url, reason=str(exc))
        # Keep the landing snapshot when its PDF is corrupt or belongs to another paper.
        return self.checked_version(work, meta)

    def checked_version(self, work, meta):
        try:
            document = self.open_snapshot(meta)
        except (RuntimeError, ValueError) as exc:
            raise Unavailable(f"全文解析错误 {type(exc).__name__}") from None
        if not heading_matches(work, document, meta["url"]):
            raise Unavailable("所读版本的标题或署名无法与文献记录对应")
        return meta | {"id": stable_id("V", [work["id"], meta["snapshot"]]), "work_id": work["id"],
                       "format": document["kind"], "pages": len(document["pages"])}

    def alternatives(self, work, task):
        urls = public_versions(work)
        try:
            urls.extend(self.index_versions(work, task))
        except Unavailable as exc:
            self.state.event(task, "alternative_lookup_failed", reason=str(exc))
            if not urls:
                raise
        return list(dict.fromkeys(urls))

    def index_versions(self, work, task):
        rows = []
        if work.get("doi"):
            try:
                rows.append(self.net.json(OA + "/works/https://doi.org/" + work["doi"], task))
            except Unavailable as exc:
                self.state.event(task, "alternative_lookup_failed", reason=str(exc))
        if not rows:
            result = self.net.json(OA + "/works", task, params={"search": work["title"], "per_page": 5})
            author_names = {normalized(a["name"]) for a in work["authors"]}
            rows = [r for r in result.get("results", []) if normalized(r.get("title")) == normalized(work["title"])
                    and author_names & {normalized(a.get("raw_author_name") or a["author"]["display_name"])
                                        for a in r.get("authorships", [])}]
        urls = []
        for row in rows:
            for item in row.get("locations", []):
                if item.get("is_oa"):
                    urls += [u for u in (item.get("pdf_url"), item.get("landing_page_url")) if u]
        return urls
