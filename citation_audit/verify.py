from __future__ import annotations

import re

from .catalog import normalized
from .fulltext import clean, heading_matches, locate
from .identity import extended_passages, official_domain, source_pages, title_passages
from .net import Unavailable

USES = {"method_adoption", "resource_reuse", "extension", "comparison", "background", "unclear"}
EVALUATIONS = {"positive", "negative", "mixed", "none"}


def fields(value, keys):
    if set(value) != set(keys):
        raise ValueError("invalid object fields")


def string(value, lo=1, hi=1000):
    if not isinstance(value, str) or len(value.strip()) < lo or len(value) > hi:
        raise ValueError("invalid string")
    return value


def ids(value):
    if not isinstance(value, list) or not 1 <= len(value) <= 5 or len(set(map(str, value))) != len(value):
        raise ValueError("invalid evidence ID list")
    for item in value:
        string(item, 3, 110)
    return value


def validate_types(value):
    if value["use"] not in USES or value["evaluation"] not in EVALUATIONS:
        raise ValueError("invalid use or evaluation")


def verdict_parser(value):
    fields(value, ["decision", "ids", "reason", "text", "use", "evaluation"])
    if value["decision"] not in {"approve", "narrow", "needs_more", "reject"}:
        raise ValueError("invalid verifier decision")
    string(value["reason"])
    string(value["text"], int(value["decision"] in {"approve", "narrow"}))
    if value["decision"] in {"approve", "narrow"} or value["ids"]:
        ids(value["ids"])
    elif value["ids"] != []:
        raise ValueError("invalid empty evidence list")
    validate_types(value)
    return value


def check_evidence(state, config, fulltext, pair, role, evidence):
    try:
        return _check(state, config, fulltext, pair, role, evidence)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, IndexError, Unavailable) as exc:
        return f"无法回查快照或定位（{type(exc).__name__}）"


def _check(state, config, fulltext, pair, role, e):
    if pair["id"] != e["pair_id"] or pair["citing"]["id"] != e["work_id"] or e["type"] != role:
        return "证据并非当前配对或分支"
    cited = pair["citing"]
    if role == "body":
        version = e["version"]
        doc = fulltext.open_snapshot(version)
        if version["work_id"] != cited["id"] or version["snapshot"] != e["snapshot"] or version["url"] != e["source_url"]:
            return "版本记录不绑定当前引用作品或快照"
        if not heading_matches(cited, doc, version["url"]):
            return "实际版本题名或署名不符"
        spans = locate(doc, pair["target"])
        match = next((s for s in spans if all(s[key] == e[key] for key in
                      ("page", "offset", "marker", "reference", "quote", "grouped", "reference_start_page"))), None)
        if not match:
            return "原文短引、位置、参考条目和正文标记无法重放"
        page = clean(doc["pages"][e["page"]-1])
        scope = e.get("scope", "anchor")
        context = {"anchor": match["context"], "near": page[max(0, e["offset"]-860):e["offset"]+1100],
                   "page": page[max(0, e["offset"]-1550):e["offset"]+1950]}.get(scope)
        if not context or context != e["context"] or e["quote"] not in page:
            return "扩读范围与页内原文无法重现"
        return None
    slot = e["author_slot"]
    if not 1 <= slot <= len(cited["authors"]) or e["author"] != cited["authors"][slot-1]:
        return "论文署名位次不符"
    if not official_domain(e["source_url"], config):
        return "头衔来源没有通过官方域名约束"
    raw = state.read(e["snapshot"])
    pages = source_pages(raw)
    page = pages[e.get("official_page", 1)-1]
    passages = (extended_passages(raw, e["author"]["name"]) if "official_block" in e else
                title_passages(page, e["author"]["name"], 520 if raw.startswith(b"%PDF") else 260))
    keys = ("quote", "title", "offset", "context", "official_block")
    if not any(all(e.get(key) == v.get(key) for key in keys) for _, v in passages):
        return "官方来源中的对应片段无法复现"
    affs = e["author"].get("affiliations", [])
    context = normalized(e["context"])
    affiliations = [re.split(r"[,;]", x)[0] for x in affs]
    affiliations.extend(re.sub(r"\s*\([^)]*\)\s*$", "", x) for x in affs)
    orcid = (e["author"].get("orcid") or "").rsplit("/", 1)[-1]
    links = []
    if any(len(normalized(x)) >= 8 and normalized(x) in context for x in affiliations):
        links.append("论文署名的机构出现在身份片段")
    if orcid and normalized(orcid) in normalized(page):
        links.append("官方来源与署名记录 ORCID 一致")
    if len(normalized(cited["title"])) >= 20 and normalized(cited["title"]) in normalized(page):
        links.append("官方页面列出同一篇引用论文")
    if not links:
        return "缺少与论文作者相连的机构、ORCID 或论文题名证据"
    e["identity_link"] = links
    return None


def positive(verdict):
    return verdict["evaluation"] == "positive" or (
        verdict["use"] in {"method_adoption", "resource_reuse", "extension"}
        and verdict["evaluation"] != "negative"
    )
