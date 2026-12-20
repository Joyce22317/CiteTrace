"""Bounded citation-first ranking using reviewed paper-level auxiliary evidence."""
from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .net import Unavailable


DIMENSIONS = ("github", "huggingface", "award")
DEFAULT_IMPACT = {
    "weights_bp": {"github": 800, "huggingface": 600, "award": 600},
    "github_stars": 100,
    "huggingface_downloads": 1000,
    "huggingface_window_days": 30,
    "discover_paper_links": True,
}
SCALE = 20_000  # basis points, plus a factor of two for half tiers


def impact_settings(value):
    if not isinstance(value, dict):
        raise ValueError("representative_impact must be an object")
    settings = DEFAULT_IMPACT | value
    weights = settings["weights_bp"]
    if (not isinstance(weights, dict) or set(weights) != set(DIMENSIONS)
            or any(type(w) is not int or w < 0 for w in weights.values())
            or sum(weights.values()) > 2000):
        raise ValueError("representative weights must be nonnegative basis points, totaling at most 20%")
    for key in ("github_stars", "huggingface_downloads"):
        if type(settings[key]) is not int or settings[key] < 1:
            raise ValueError(f"{key} must be a positive integer")
    if settings["huggingface_window_days"] != 30:
        raise ValueError("Hugging Face API downloads use a 30-day window")
    if type(settings["discover_paper_links"]) is not bool:
        raise ValueError("discover_paper_links must be a boolean")
    return settings


def public_link(value):
    if not isinstance(value, str):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme == "https" and bool(url.hostname) and not url.username
                and not url.password and url.port in (None, 443))
    except ValueError:
        return False


def reviewed(claim, source):
    return (isinstance(claim, dict) and claim.get("verified") is True
            and claim.get("paper_specific") is True and public_link(claim.get(source)))


def repository_api(dimension, value):
    url = urlsplit(value)
    parts = url.path.strip("/").split("/")
    if not all(re.fullmatch(r"[\w.-]+", part) and part not in (".", "..") for part in parts):
        return None
    if dimension == "github" and url.hostname == "github.com" and len(parts) == 2:
        return "https://api.github.com/repos/" + "/".join(parts)
    if dimension == "huggingface" and url.hostname == "huggingface.co":
        if len(parts) == 2:
            return "https://huggingface.co/api/models/" + "/".join(parts)
        if len(parts) == 3 and parts[0] == "datasets":
            return "https://huggingface.co/api/datasets/" + "/".join(parts[1:])
    return None


def direct_paper_links(work, net):
    """Recognize explicit resource releases in an abstract or author comment."""
    pages = []
    if work.get("arxiv"):
        arxiv = re.sub(r"(?:v\d+)?(?:\.pdf)?$", "", work["arxiv"])
        if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z.-]+/\d{7})", arxiv):
            pages.append("https://arxiv.org/abs/" + arxiv)
    doi = work.get("doi", "")
    if doi and doi.startswith("10.18653/v1/"):
        pages.append("https://aclanthology.org/" + doi.split("/v1/", 1)[1] + "/")
    found = {"github": [], "huggingface": []}
    projects = {}
    for page in pages:
        try:
            raw, meta = net.get(page, "representative_impact")
        except Unavailable:
            continue
        soup = BeautifulSoup(raw, "html.parser")
        for section in soup.select("blockquote.abstract, td.comments, .acl-abstract"):
            for item in section.find_all("a", href=True):
                url = item["href"]
                if not public_link(url):
                    continue
                context = item.parent.get_text(" ", strip=True)
                if not re.search(r"\b(?:our (?:code|dataset|models?|resources?)|we (?:release|provide|make)|"
                                 r"(?:code|data(?:set)?|models?|weights|checkpoints?) (?:is |are )?(?:available|released)|"
                                 r"(?:demo samples?|project page) (?:can be found|is available|is at))\b",
                                 context, re.I):
                    continue
                if urlsplit(url).hostname.endswith(".github.io"):
                    projects[url] = meta["url"]
                for dimension in found:
                    if repository_api(dimension, url):
                        found[dimension].append({"url": url, "association_url": meta["url"], "verified": True,
                                                 "paper_specific": True, "association_excerpt": context[:600]})
    title = re.sub(r"\W", "", work.get("title", "").casefold())
    for project, paper_url in projects.items():
        try:
            raw, meta = net.get(project, "representative_impact")
        except Unavailable:
            continue
        soup = BeautifulSoup(raw, "html.parser")
        heading = " ".join(tag.get_text(" ", strip=True) for tag in soup.select("title, h1, h2"))
        if not title or title not in re.sub(r"\W", "", heading.casefold()):
            continue
        for item in soup.find_all("a", href=True):
            url = item["href"]
            label = " ".join((item.get_text(" ", strip=True), item.get("aria-label", ""), item.get("title", ""))).strip()
            if not public_link(url) or not re.fullmatch(r"(?:github(?: code)?|source code|code|hugging ?face(?: model| dataset)?|"
                                                       r"models?|checkpoints?|weights|datasets?)", label, re.I):
                continue
            for dimension in found:
                if repository_api(dimension, url):
                    found[dimension].append({"url": url, "association_url": meta["url"], "paper_url": paper_url,
                                             "verified": True, "paper_specific": True, "association_excerpt": label})
    return found


def resource_dimension(dimension, claims, net, settings, used_downstream, shared):
    minimum = settings["github_stars" if dimension == "github" else "huggingface_downloads"]
    field = "stargazers_count" if dimension == "github" else "downloads"
    entries = []
    level = 0
    for claim in claims:
        if not reviewed(claim, "association_url") or not public_link(claim.get("url")):
            entries.append({"status": "未核实", "claim": claim})
            continue
        api = repository_api(dimension, claim["url"])
        entry = {"url": claim["url"], "association_url": claim["association_url"], "api_url": api,
                 "status": "未核实", "minimum": minimum, "metric": field}
        for key in ("paper_url", "association_excerpt"):
            if claim.get(key):
                entry[key] = claim[key]
        entries.append(entry)
        if not api:
            entry["reason"] = "不支持的资源链接"
            continue
        if api.casefold() in shared:
            entry["reason"] = "多篇论文共享资源，未取得论文级独立指标"
            continue
        try:
            data = net.json(api, "representative_impact")
        except Unavailable as exc:
            entry["reason"] = str(exc)
            continue
        value = data.get(field)
        if dimension == "github" and data.get("fork") is True:
            entry["reason"] = "来源为 fork，官方归属未核实"
            continue
        if type(value) is not int or value < 0:
            entry["reason"] = "API 未返回有效指标"
            continue
        entry["value"] = value
        if value < minimum:
            entry["status"] = "未达门槛"
            continue
        entry["status"] = "半档"
        level = max(level, 1)
        if level == 2:
            continue
        for item in claim.get("downstream", []):
            key = item.get("key")
            if (item.get("verified") is True and item.get("independent") is True
                    and isinstance(key, str) and key.strip() and public_link(item.get("url"))):
                key = key.strip().casefold()
                if key in used_downstream:
                    entry.setdefault("deduplicated_downstream", []).append(item)
                    continue
                used_downstream.add(key)
                entry.update(status="满档", downstream=item)
                level = 2
                break
    status = ("满档" if level == 2 else "半档" if level == 1 else
              "未达门槛" if entries and all(e["status"] == "未达门槛" for e in entries) else "未核实")
    return {"tier": level / 2, "status": status, "evidence": entries}


class ReviewedEvidence:
    """Read reviewed associations and fetch resource counts from their official APIs.

    Awards and independent downstream use require reviewed, traceable source claims.
    Missing or failed checks contribute zero while retaining their status.
    """
    def __init__(self, net, settings, claims):
        self.net, self.settings = net, settings
        self.claims = {id_: {key: list(items) for key, items in evidence.items()} for id_, evidence in claims.items()}
        self.shared = set()

    def prepare(self, works):
        if self.settings["discover_paper_links"]:
            for work in works:
                evidence = self.claims.setdefault(work["id"], {})
                # Reviewed associations take precedence over automatically detected links.
                found = direct_paper_links(work, self.net)
                for dimension, claims in found.items():
                    existing = evidence.setdefault(dimension, [])
                    known = {repository_api(dimension, c["url"]) for c in existing if public_link(c.get("url"))}
                    existing.extend(c for c in claims if repository_api(dimension, c["url"]) not in known)
        owners = {}
        for id_, evidence in self.claims.items():
            for dimension in DIMENSIONS[:2]:
                for claim in evidence.get(dimension, []):
                    if reviewed(claim, "association_url") and public_link(claim.get("url")):
                        api = repository_api(dimension, claim["url"])
                        if api:
                            owners.setdefault(api.casefold(), set()).add(id_)
        self.shared = {api for api, ids in owners.items() if len(ids) > 1}

    def __call__(self, work):
        claims = self.claims.get(work["id"], {})
        used_downstream = set()
        result = {dimension: resource_dimension(dimension, claims.get(dimension, []), self.net,
                                                 self.settings, used_downstream, self.shared)
                  for dimension in DIMENSIONS[:2]}
        awards = [claim for claim in claims.get("award", []) if reviewed(claim, "url")
                  and claim.get("level") in ("half", "full") and claim.get("name")]
        tier = max(({"half": 0.5, "full": 1}[a["level"]] for a in awards), default=0)
        result["award"] = {"tier": tier, "status": "满档" if tier == 1 else "半档" if tier else "未核实",
                           "evidence": awards}
        return result


def rank_representatives(works, count, settings, evidence_lookup, *, query_time=None, citation_query_time=None):
    """Rank already eligible and deduplicated candidates, retaining the full audit trail."""
    weights = settings["weights_bp"]
    ordered = sorted(works, key=lambda w: (-w["cited"], w["id"]))
    threshold = SCALE * (ordered[count - 1]["cited"] + 1) if len(ordered) >= count else 0
    query_time = query_time or datetime.now(timezone.utc).isoformat()
    max_bonus = 2 * sum(weights.values())
    if hasattr(evidence_lookup, "prepare"):
        evidence_lookup.prepare([w for w in ordered if (w["cited"] + 1) * (SCALE + max_bonus) >= threshold])
    for place, work in enumerate(ordered, 1):
        base = work["cited"] + 1
        maximum = base * (SCALE + max_bonus)
        if maximum < threshold:
            dimensions = {key: {"tier": 0, "status": "低于理论入选线", "evidence": []} for key in DIMENSIONS}
        else:
            dimensions = evidence_lookup(work)
        bonus = sum(weights[key] * int(dimensions[key]["tier"] * 2) for key in DIMENSIONS)
        work["representative_impact"] = {
            "initial_rank": place, "citation_count": work["cited"], "citation_source": work.get("source"),
            "dimensions": dimensions, "score_scaled": base * (SCALE + bonus), "scale": SCALE,
            "score": base * (SCALE + bonus) / SCALE, "maximum_score": maximum / SCALE,
            "bonus_percent": bonus / 200, "settings": settings, "query_time": query_time,
            "citation_query_time": citation_query_time or query_time,
        }
    ordered.sort(key=lambda w: (-w["representative_impact"]["score_scaled"], -w["cited"], w["id"]))
    for rank, work in enumerate(ordered, 1):
        record = work["representative_impact"]
        record.update(final_rank=rank, selected=rank <= count)
        work["selection_reason"] = (f"被引 {work['cited']} 次，初榜第 {record['initial_rank']} 名，"
                                    f"辅助加分 {record['bonus_percent']:g}%，筛选分 {record['score']:g}，"
                                    f"最终第 {rank} 名；" + ("纳入" if rank <= count else "未纳入"))
    return ordered[:count]
