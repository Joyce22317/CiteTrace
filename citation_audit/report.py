from __future__ import annotations

from collections import Counter
from html import escape
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
from uuid import uuid4
from .portrait import portraits

from bs4 import BeautifulSoup

from .evaluation import validate_assessment
from .quotation import presentation
from .state import atomic_write
from .verify import check_evidence, positive
from .visuals import CHART_CSS
from .report_links import check_scholar_links
from .report_scholars import excluded_author, scholar_index

USES_CN = {"method_adoption": "方法采用", "resource_reuse": "资源复用", "extension": "研究扩展",
           "comparison": "比较", "background": "背景提及", "unclear": "用途未确认"}
EVAL_CN = {"positive": "明确正面评价", "negative": "负面评价或局限", "mixed": "混合评价", "none": "未见明确评价"}


def h(value):
    return escape("" if value is None else str(value), quote=True)


def link(href, label=None):
    return f'<a href="{h(href)}">{h(label or href)}</a>' if href and href.startswith("https://") else h(label or href)


def evidence_excerpt(evidence):
    quote = evidence["quote"]
    context = evidence.get("context", "")
    before, found, after = context.partition(quote)
    excerpt = f"<blockquote><mark>{h(quote)}</mark></blockquote>"
    if found and (before or after):
        excerpt += (f'<details><summary>查看上下文</summary><p class="excerpt">'
                    f'{h(before[-260:])}<mark>{h(quote)}</mark>{h(after[:260])}</p></details>')
    return excerpt


def source_link(evidence):
    url = evidence["source_url"]
    page = evidence.get("page", evidence.get("official_page"))
    is_pdf = evidence["snapshot"].endswith(".pdf") or evidence.get("official_pdf")
    if is_pdf and page:
        return link(url.partition("#")[0] + f"#page={page}", f"打开原文第 {page} 页")
    return link(url, "打开原始来源")


def report_sources_match(node, evidence):
    links = {a["href"] for a in node.select("a")}
    origin = evidence["source_url"]
    page = evidence.get("page", evidence.get("official_page"))
    located = origin.partition("#")[0] + f"#page={page}"
    return evidence["snapshot"] in links and (origin in links or located in links)


def positive_finding(pair):
    assessment = pair.get("assessment") or {}
    if pair.get("evaluation_attribution") is not None:
        return any(item["polarity"] == "positive" for item in assessment.get("findings", []))
    if any(item["polarity"] == "positive" for item in assessment.get("findings", [])):
        return True
    body = pair["approved"].get("body")
    if not body:
        return False
    verdict = body["verdict"]
    if assessment.get("status") in {"confirmed", "none", "uncertain"} and verdict["evaluation"] == "positive":
        verdict = verdict | {"evaluation": "none"}
    return positive(verdict)


def collect(state, results, config, fulltext):
    evidence = state.all("evidence")
    verdicts = state.all("verdict")
    claims = state.all("claim")
    by_pair = {}
    for task in state.all("task").values():
        by_pair.setdefault(task["pair_id"], {})[task["role"]] = task
    output = []
    for pair in results["pairs"]:
        item = pair | {"checks": {}, "approved": {}}
        for role in ("body", "identity"):
            task = by_pair.get(pair["id"], {}).get(role, {})
            if role == "body" and (assessment := task.get("assessment")):
                for e in assessment["findings"]:
                    if check_evidence(state, config, fulltext, pair, role, evidence.get(e["id"])):
                        raise ValueError(f"评价证据无法回查 {e['id']}")
                if assessment["status"] != "unavailable":
                    validate_assessment(assessment, evidence)
                item["assessment"] = assessment
                if task.get("evaluation_attribution"):
                    item["evaluation_attribution"] = task["evaluation_attribution"]
            item["checks"][role] = {"status": task.get("status", "pending"), "task_id": task.get("id"),
                                   "reason": task.get("failure"), "issues": task.get("issues", []),
                                   "steps": task.get("steps", 0), "versions": list(task.get("versions", {})),
                                   "located": len(task.get("evidence_ids", [])),
                                   "checked_slots": task.get("attempted_slots", [])}
            verdict = verdicts.get(task.get("approved")) if task.get("status") == "done" else None
            if not verdict or verdict["decision"] not in {"approve", "narrow"} or verdict["layer"] != "llm":
                continue
            entries = [evidence.get(id_) for id_ in verdict["ids"]]
            if not entries or any(e is None or check_evidence(state, config, fulltext, pair, role, e) for e in entries):
                item["checks"][role].update(status="invalid", reason="已发布证据未通过离线回查")
                continue
            item["approved"][role] = {"verdict": verdict, "claim": claims[verdict["claim_id"]],
                                       "program_check": "pass", "evidence": entries}
        output.append(item)
    return {"pairs": output, "evidence": evidence, "claims": claims, "verdicts": verdicts}


def summarize(results, table, config=None):
    rows = []
    scholars, membership = scholar_index(results, table, config or {})
    for group in results["groups"]:
        rep = group["representative"]
        pairs = [p for p in table["pairs"] if p["target"]["id"] == rep["id"]]
        counts = Counter(row["status"] for row in group["candidates"])
        checks = Counter()
        for pair in pairs:
            if pair["checks"]["body"]["versions"]:
                checks["fulltext"] += 1
                if pair["checks"]["body"]["located"]:
                    checks["located"] += 1
                else:
                    checks["no_location"] += 1
            else:
                checks["no_fulltext"] += 1
            body = pair["approved"].get("body", {}).get("verdict")
            is_positive = positive_finding(pair)
            if is_positive:
                checks["positive"] += 1
            if body:
                checks["verified_body"] += 1
                if not is_positive and body["use"] != "unclear":
                    checks["verified_nonpositive"] += 1
                if body["use"] == "background":
                    checks["background"] += 1
                if body["evaluation"] in {"negative", "mixed"}:
                    checks["negative_or_mixed"] += 1
            elif pair["checks"]["body"]["located"]:
                checks["unresolved_body"] += 1
            if membership[pair["id"]]:
                checks["identity_confirmed"] += 1
                if is_positive:
                    checks["positive_with_confirmed_author"] += 1
            else:
                checks["identity_unconfirmed"] += 1
            if any(c.get("reason") and ("HTTP" in c["reason"] or "错误" in c["reason"] or "未配置" in c["reason"])
                   for c in pair["checks"].values()):
                checks["technical_failures"] += 1
        rows.append({"work": rep["id"], "title": rep["title"], "retrieved": group["retrieved"],
                     "deduplicated_eligible": counts["纳入"] + counts["超出核查上限"],
                     "admitted": len(pairs), "screening": dict(counts), "retrieval_error": group["error"],
                     **{k: checks[k] for k in ("fulltext", "located", "positive", "background", "negative_or_mixed",
                         "no_fulltext", "no_location", "unresolved_body", "identity_confirmed", "identity_unconfirmed",
                         "positive_with_confirmed_author", "technical_failures", "verified_body",
                         "verified_nonpositive")}})
    evaluations = Counter()
    for pair in table["pairs"]:
        if assessment := pair.get("assessment"):
            evaluations[assessment["status"]] += 1
            evaluations.update({item["polarity"] for item in assessment["findings"]})
    return {"publication_records": len(results["publication_rows"]), "representatives": len(rows),
            "distinct_confirmed_authors": len(scholars), "by_work": rows,
            "independent_evaluations": dict(evaluations),
            "denominator": "每篇代表作分别按后续作品去重；覆盖分母为各自纳入的作品数。知名引用者在运行内按作者 ID 或姓名去重。"}


CSS = """
:root{color-scheme:light;font:16px/1.65 'Microsoft YaHei','Noto Sans SC',sans-serif;color:#152738;background:#edf3f5}
body{max-width:77rem;margin:0 auto;padding:2rem clamp(1rem,4vw,4rem)} main{display:grid;gap:1.4rem}
header{border-left:.38rem solid #1b766d;padding:1rem 1.8rem;margin:0 0 1.5rem;background:#16314a;color:white}
header a{color:#bde8de} h1,h2,h3{line-height:1.35;margin:.6em 0}
header{border-radius:1rem;background:linear-gradient(120deg,#123d42,#205662);padding:1.65rem 1.8rem}
h1{font-size:clamp(1.8rem,5vw,3rem);margin:.4em 0}
section{background:#fff;padding:1.25rem 1.6rem;border:1px solid #d5e1e8;border-radius:.6rem}
a{color:#096b72;overflow-wrap:anywhere} article{border-top:1px solid #d5e1e8;padding:1rem 0}
table{width:100%;border-collapse:collapse;font-size:.9rem}th,td{text-align:left;padding:.45rem;border-bottom:1px solid #e0e8eb}
blockquote{border-left:.25rem solid #68a29c;padding:.3rem 1rem;margin:.7rem 0;background:#f2f8f7}
details{margin:.8rem 0}summary{cursor:pointer}small{color:#435866}code{overflow-wrap:anywhere}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(9rem,1fr));gap:.65rem;margin:1rem 0}
.metric{padding:.85rem;border:1px solid #d5e1e8;border-radius:.55rem;background:#f1f7f7}.metric strong{display:block;font-size:1.7rem;line-height:1.3}
.filter-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,26rem),1fr));gap:.75rem;margin:.65rem 0 1.3rem}
.filter-group{padding:.8rem 1rem;border:1px solid #d6e6e5;border-radius:.6rem;background:#f5faf9}
.filter-group h4{margin:0 0 .4rem;font-size:1.2rem;color:#18474b}
.filter-group ul{list-style:none;display:flex;flex-wrap:wrap;gap:.4rem;margin:0;padding:0}
.filter-group li{padding:.18rem .6rem;border-radius:.35rem;background:#e1efec;color:#18474b;font-size:1.12rem;overflow-wrap:anywhere}
.sources{padding:.7rem 0;display:flex;gap:1rem;flex-wrap:wrap}
.nav{display:flex;gap:.65rem 1.25rem;flex-wrap:wrap;margin:0 0 .3rem}
.case{margin:.85rem 0;padding:.9rem 1rem;border:1px solid #d8e6e5;border-radius:.55rem}
.case h3{margin:.2rem 0}.case.positive{border-left:4px solid #22826c}
details[id]:target{outline:2px solid #22826c;outline-offset:4px}
details[id] summary{color:#205962}.revision{padding:.65rem .9rem;background:#eef6f3;border-radius:.45rem}
mark{background:#ffeca2;color:#102622}blockquote,.excerpt{white-space:pre-wrap;overflow-wrap:anywhere}
.graph{list-style:none;padding:0;margin:.7rem 0}.graph li{display:flex;flex-wrap:wrap;align-items:center;gap:.55rem;padding:.6rem 0}
.graph .node{padding:.35rem .55rem;background:#eef6f3;border:1px solid #acd3c8;border-radius:.35rem}
.graph .edge{color:#425b65;font-size:.88rem}
@media(max-width:720px){section{padding:1rem}.scroll{overflow:auto}}@media print{body{padding:0}article{break-inside:avoid}}
""" + CHART_CSS + Path(__file__).with_name("folio.css").read_text(encoding="utf8")


def write_report(state, results, config, fulltext, name="report.html", evidence_file="evidence.json"):
    table = collect(state, results, config, fulltext)
    stats = summarize(results, table, config)
    scholars, _ = scholar_index(results, table, config)
    portrait_pairs = [p for p in table["pairs"] if not p["approved"].get("identity") or not excluded_author(
        p["approved"]["identity"]["evidence"][0]["author"], results["identity"], config)]
    images = portraits(state, fulltext.net, results["identity"], portrait_pairs)
    links = check_scholar_links(scholars, images)
    events = state.records("event")
    actions = state.records("action")
    state.emit(evidence_file, table)
    model_usage = {}
    for action in actions:
        if action["kind"] not in {"agent_model", "verifier_model"}:
            continue
        info, output = action["data"], action.get("result") or {}
        role = info["role"]
        bucket = model_usage.setdefault(role, {"requests": 0, "failures": 0, "http_429": 0,
                                              "reported_tokens": 0, "responses_without_usage": 0})
        bucket["requests"] += 1
        bucket["failures"] += action["status"] != "ok"
        bucket["http_429"] += output.get("http_status") == 429
        tokens = (output.get("usage") or {}).get("total_tokens")
        model_name = output.get("model") or info.get("model", {}).get("model", "unknown")
        model_bucket = bucket.setdefault("models", {}).setdefault(model_name, {"requests": 0, "reported_tokens": 0})
        model_bucket["requests"] += 1
        if type(tokens) is int:
            bucket["reported_tokens"] += tokens
            model_bucket["reported_tokens"] += tokens
        else:
            bucket["responses_without_usage"] += 1
    state.emit("model-usage.json", model_usage)
    state.emit("coverage.json" if name == "report.html" else name.replace(".html", "-coverage.json"), stats)
    for path, data in (("events.json", events), ("actions.json", actions),
                       ("failures.json", [a for a in actions if a["status"] not in {"ok"}]),
                       ("revisions.json", state.all("revision")), ("verdicts.json", table["verdicts"])):
        state.emit(path, data)
    render_report(state, results, config, table, events, name, evidence_file, images=images, links=links)
    pack_report(state, name)


def pack_report(state, name="report.html"):
    """Package the report and its linked local evidence in a portable archive."""
    page = BeautifulSoup((state.root / name).read_bytes(), "html.parser")
    files = {name}
    for anchor in page.select("a[href]"):
        href = anchor["href"]
        if href.startswith(("https://", "http://", "#")):
            continue
        path = (state.root / href).resolve()
        if path.is_relative_to(state.root.resolve()) and path.is_file():
            files.add(path.relative_to(state.root.resolve()).as_posix())
    destination = state.root / (Path(name).stem + ".zip")
    temporary = destination.with_name(destination.name + "." + uuid4().hex + ".tmp")
    try:
        with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
            for path in sorted(files):
                archive.write(state.root / path, path)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def pair_detail(pair, results, table, mark, external_identity=True):
    parts = []
    citing = pair["citing"]
    css_class = "case positive" if mark[2] else "case"
    parts.append(f'<article class="{css_class}" id="{h(pair["id"])}"><h3>{link(citing["source_url"], citing["title"])}</h3><p>{h(citing["year"])}　'
                 f'{h(", ".join(a["name"] for a in citing["authors"]))}</p>')
    if directed := pair.get("acceptance_control"):
        parts.append(f'<p class="revision"><strong>定向选入 · {h(directed["kind"])}</strong>　'
                     f'人工核对 {h(directed["expected"])}。{h(directed["reason"])} '
                     f'{link(directed["source"], "查看原文")}</p>')
    for role in ("body", "identity"):
        if role == "identity" and results.get("acceptance_sample"):
            continue
        if role not in pair["approved"]:
            check = pair["checks"][role]
            label = "正文" if role == "body" else "身份"
            phase = ""
            if role == "body":
                phase = "，已定位引文" if check["located"] else "，未定位正文引文" if check["versions"] else "，未取得可读全文"
            parts.append(f'<p><small>{label}核查未确认{phase}。{h(check["reason"] or "尚无通过两级验收的主张")}</small></p>')
            continue
        entry = pair["approved"][role]
        verdict = entry["verdict"]
        if role == "body":
            label = USES_CN[verdict["use"]]
            if "assessment" not in pair:
                label += " · " + EVAL_CN[verdict["evaluation"]]
        else:
            label = "知名署名" if external_identity else "身份核验 · 本次调研对象"
        ids_html = " ".join(f'<a href="#{h(i)}">{h(i)}</a>' for i in verdict["ids"])
        if role == "body" and mark[1]:
            parts.append(f'<p class="revision"><strong>{h(mark[0])}</strong>　{h(mark[1])}</p>')
            label = "原系统裁决 · " + label
        parts.append(f'<p data-claim="{h(verdict["claim_id"])}"><strong>{h(label)}</strong>　'
                     f'<span class="claim-text">{h(verdict["text"])}</span>　{ids_html}</p>')
        for e in entry["evidence"]:
            more = (f'PDF/HTML 页索引 {e["page"]}，页内字符 {e["offset"]}，引用标记 {h(e["marker"])}，'
                    f'版本 {h(e["version"]["id"])}' if role == "body" else
                    f'作者署名第 {e["author_slot"]} 位，官方来源页 {e.get("official_page", 1)}，'
                    f'{h("；".join(e.get("identity_link", [])))}')
            parts.append(f'<details id="{h(e["id"])}" open><summary><code>{h(e["id"])}</code>　{more}</summary>'
                         f'{evidence_excerpt(e)}<p>{source_link(e)}　'
                         f'<a href="{h(e["snapshot"])}">来源快照</a></p></details>')
    if assessment := pair.get("assessment"):
        status = {"confirmed": "独立评价已确认", "none": "所读原文未发现明确评价",
                  "uncertain": "评价证据尚无法归因", "unavailable": "评价验收暂未完成"}
        parts.append(f'<p><strong>{status[assessment["status"]]}</strong>　{h(assessment["reason"])}</p>')
        for index, finding in enumerate(assessment["findings"]):
            finding = presentation(finding, pair.get("evaluation_attribution"), table["evidence"])
            e = table["evidence"][finding["id"]]
            label = "明确肯定" if finding["polarity"] == "positive" else "明确局限"
            parts.append(f'<details open id="evaluation-{h(pair["id"])}-{index}" data-evaluation="{h(pair["id"])}-{index}">'
                         f'<summary><strong>{label}</strong> · 第 {e["page"]} 页 · <code>{h(finding["id"])}</code></summary>'
                         f'<p class="evaluation-text">{h(finding["text"])}</p>'
                         f'{evidence_excerpt(e | {"quote": finding["quote"]})}'
                         f'<p>{source_link(e)}　<a href="{h(e["snapshot"])}">来源快照</a></p></details>')
    if "identity" in pair["approved"] and mark[2]:
        parts.append("<p>以上是该论文团队的正向使用或评价。身份记录对应参与署名的作者。</p>")
    parts.append("</article>")
    return "".join(parts)


def render_report(state, results, config, table, events, name="report.html", evidence_file="evidence.json",
                  editorial=None, images=None, links=None):
    from .impact_report import render_impact_report

    if links is None:
        scholars, _ = scholar_index(results, table, config)
        links = check_scholar_links(scholars, images or {})
    render_impact_report(state, results, config, table, events, name, evidence_file,
                         editorial or {}, images or {}, links)


def check_report(state, results, config, fulltext, report="report.html", evidence="evidence.json", historical=False):
    published = json.loads((state.root / evidence).read_text(encoding="utf-8"))
    if historical:
        pairs = {p["id"]: p for p in results["pairs"]}
        for row in published["pairs"]:
            for role, approved in row["approved"].items():
                verdict = approved["verdict"]
                if (published["verdicts"].get(verdict["id"]) != verdict
                        or published["claims"].get(verdict["claim_id"]) != approved["claim"]
                        or verdict["decision"] not in {"approve", "narrow"}):
                    raise ValueError("历史主张与原始验收表不一致")
                for e in approved["evidence"]:
                    if published["evidence"].get(e["id"]) is None or check_evidence(
                            state, config, fulltext, pairs[row["id"]], role, e):
                        raise ValueError("历史证据或存档快照无法回查")
    elif published != collect(state, results, config, fulltext):
        raise ValueError("已导出证据表与当前 SQLite 原始记录或离线回查结果不一致")
    soup = BeautifulSoup((state.root / report).read_text(encoding="utf-8"), "html.parser")
    report_format = soup.select_one('meta[name="citetrace-report-format"]')
    version = report_format.get("content") if report_format else None
    if version in {"impact-v1", "impact-v2"}:
        from .impact_report import report_sections
        ids = [node["id"] for node in soup.select("[id]")]
        if len(ids) != len(set(ids)) or any(a["href"][1:] not in ids for a in soup.select('a[href^="#"]')):
            raise ValueError("报告内部证据链接失效或锚点重复")
        expected_sections = [anchor for anchor, _ in report_sections(results)] if version == "impact-v2" else [
            "overview", "distribution", "uses", "authors", "edition", "works",
            "cases", "network", "coverage", "all14", "decisions",
        ]
        if [node["id"] for node in soup.select("main > section")] != expected_sections:
            raise ValueError("报告章节不完整")
        if {node["id"] for node in soup.select(".row14")} != {"full-" + p["id"] for p in published["pairs"]}:
            raise ValueError("报告逐篇引用记录与证据不一致")
    evaluations = {}
    by_id = {p["id"]: p for p in results["pairs"]}
    for row in published["pairs"]:
        for index, finding in enumerate(row.get("assessment", {}).get("findings", [])):
            finding = presentation(finding, row.get("evaluation_attribution"), published["evidence"])
            e = published["evidence"][finding["id"]]
            if (finding["quote"] not in e["context"] or
                    check_evidence(state, config, fulltext, by_id[row["id"]], "body", e)):
                raise ValueError("评价原文无法回查")
            evaluations[f'{row["id"]}-{index}'] = (finding, e)
    assessment_nodes = soup.select("[data-evaluation]")
    if len(evaluations) != len(assessment_nodes) or set(evaluations) != {n["data-evaluation"] for n in assessment_nodes}:
        raise ValueError("报告独立评价与证据表不一致")
    for node in assessment_nodes:
        finding, e = evaluations[node["data-evaluation"]]
        if (node.select_one(".evaluation-text").get_text() != finding["text"]
                or node.blockquote.get_text() != finding["quote"]
                or not report_sources_match(node, e)):
            raise ValueError("报告独立评价的表述或来源不一致")
    claims = {row["verdict"]["claim_id"]: row for p in published["pairs"] for row in p["approved"].values()}
    nodes = soup.select("[data-claim]")
    if set(claims) != {n["data-claim"] for n in nodes} or len(claims) != len(nodes):
        raise ValueError("报告与证据表的主张集合不一致")
    for node in nodes:
        entry = claims[node["data-claim"]]
        if node.select_one(".claim-text").get_text() != entry["verdict"]["text"]:
            raise ValueError("报告主张文本与验收表述不一致")
        if {a["href"] for a in node.select("a")} != {"#" + e["id"] for e in entry["evidence"]}:
            raise ValueError("报告主张链接与证据 ID 不一致")
        for evidence_item in entry["evidence"]:
            foot = soup.find(id=evidence_item["id"])
            if not foot or foot.blockquote.get_text() != evidence_item["quote"]:
                raise ValueError("报告原文短引与证据表不一致")
            if not report_sources_match(foot, evidence_item):
                raise ValueError("报告缺少原始来源或快照定位")
            state.read(evidence_item["snapshot"])
    return {"verified_claims": len(claims), "verified_evidence": sum(len(v["evidence"]) for v in claims.values())}
