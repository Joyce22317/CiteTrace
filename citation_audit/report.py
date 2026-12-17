from __future__ import annotations

from collections import Counter
from html import escape
import json
from pathlib import Path
from .portrait import cover, portraits, researcher, topic_panels, frequencies, TRANSLATIONS

from bs4 import BeautifulSoup

from .evaluation import validate_assessment
from .quotation import presentation
from .state import atomic_write
from .verify import check_evidence, positive
from .visuals import CHART_CSS, bars, funnel, audit_trace, citation_map

USES_CN = {"method_adoption": "方法采用", "resource_reuse": "资源复用", "extension": "研究扩展",
           "comparison": "比较", "background": "背景提及", "unclear": "用途未确认"}
EVAL_CN = {"positive": "明确正面评价", "negative": "负面评价或局限", "mixed": "混合评价", "none": "未见明确评价"}


def h(value):
    return escape(str(value or ""), quote=True)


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


def summarize(results, table):
    rows = []
    author_keys = set()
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
            identity = pair["approved"].get("identity")
            if identity:
                a = identity["evidence"][0]["author"]
                author_keys.add(a.get("id") or a["name"])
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
            "distinct_confirmed_authors": len(author_keys), "by_work": rows,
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
    stats = summarize(results, table)
    images = portraits(state, fulltext.net, results["identity"], table["pairs"])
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
    render_report(state, results, config, table, events, name, evidence_file, images=images)


def render_report(state, results, config, table, events, name="report.html", evidence_file="evidence.json",
                  editorial=None, images=None):
    images = images or {}
    stats = summarize(results, table)
    person = results["identity"]["person"]
    editorial = editorial or {}
    marks = {}
    for pair in table["pairs"]:
        entry = pair["approved"].get("body")
        if entry:
            verdict = entry["verdict"]
            ids = verdict["ids"]
            note = next((editorial[i] for i in ids if i in editorial), None)
            marks[pair["id"]] = note or (USES_CN[verdict["use"]], "", positive_finding(pair))
        elif positive_finding(pair):
            marks[pair["id"]] = ("明确肯定", "", True)
    if editorial:
        for row in stats["by_work"]:
            row["positive"] = sum(marks.get(p["id"], ("", "", False))[2] for p in table["pairs"]
                                  if p["target"]["id"] == row["work"])
    homepage = results["identity"].get("homepage")
    links = link(homepage["url"], "学者主页") + f'<a href="{h(homepage["snapshot"])}">主页快照</a>' if homepage else ""
    if "target" in images:
        links += link(images["target"][1], images["target"][2])
    _, frequent = frequencies(results["publication_rows"])
    tags = config.get("work_keywords") or [TRANSLATIONS.get(t,t) for t,n in frequent[:3]]
    heading = cover(person["name"], person.get("affiliation") or "机构未提供", results["identity"]["author_id"],
                    "论文引用调研", images.get("target"), tags, links)
    head = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>{h(person["name"])}的论文引用调研</title><style>{CSS}</style><body>{heading}<main>')
    parts = [head, '<nav class="nav" aria-label="报告导航"><a href="#overview">调研速览</a>'
             '<a href="#topics">研究方向</a><a href="#impact-topics">影响力分布</a><a href="#network">引用图谱</a><a href="#authors">引用学者</a>'
             '<a href="#coverage">智能体核查</a>',
             *[f'<a href="#work-{i}">代表作 {i} · 原文证据</a>' for i in range(1, len(results["groups"])+1)],
             '<a href="#decisions">决策与局限</a></nav>',
             '<div id="overview" class="overview"><section><div class="kicker">IMPACT OVERVIEW</div>'
             '<h2>代表作的学术影响力</h2>',
             f'<p>扫描 {stats["publication_records"]} 条发表记录，选出 {stats["representatives"]} 篇代表作。'
             f'核实 {stats["distinct_confirmed_authors"]} 位知名署名作者。</p>']
    maps = []
    for i, group in enumerate(results["groups"], 1):
        rep = group["representative"]
        subset = [p for p in table["pairs"] if p["target"]["id"] == rep["id"]]
        subset.sort(key=lambda p: not marks.get(p["id"], ("", "", False))[2])
        parts.append(f'<a class="worklink" href="#work-{i}">{h(rep["title"])} ↗</a>')
        branches = []
        for k, pair in enumerate(subset):
            record = pair["approved"].get("identity")
            if record:
                e = record["evidence"][0]
                authors = [(e["author"]["name"], e["id"])]
            else:
                authors = [(a["name"], pair["id"]) for a in pair["citing"]["authors"][:2]]
            body = pair["approved"].get("body")
            label = marks.get(pair["id"], ("用途待核",))[0]
            branches.append((pair["citing"]["title"], pair["id"], authors, label,
                             body["verdict"]["ids"][0] if body else pair["id"]))
            if k < 3:
                parts.append(f'<a class="previewline" href="#{h(pair["id"])}"><b>{h(label)}</b>'
                             f'<span>{h(pair["citing"]["title"])}</span></a>')
        if len(subset) > 3:
            parts.append(f'<a href="#work-{i}">查看全部 {len(subset)} 篇引用论文 →</a>')
        if branches:
            maps.append(citation_map(person["name"], rep["title"], f"work-{i}", branches))
    parts.append('</section>' + '<div class="topic-pair">' + topic_panels(results, bool(config.get("campus_sample"))) + '</div>' + '</div>')
    parts.append('<section id="network"><div class="kicker">CITATION MAP</div><h2>哪些论文引用了这些代表作？</h2>')
    parts.extend(maps or ['<p>本次未纳入直接引用论文。</p>'])
    parts.append('<small>展示已核实的知名署名或前两位作者。论文中的使用或评价不能直接归于某位共同作者。</small></section>')
    parts.append('<section id="authors"><div class="kicker">CO-AUTHORS</div><h2>引用论文中的知名学者</h2>')
    if table["pairs"]:
        author_slots = sum(len(p["citing"]["authors"]) for p in table["pairs"])
        examined_slots = 0
        confirmed = {}
        for pair in table["pairs"]:
            examined = set(pair["checks"]["identity"]["checked_slots"])
            approved = pair["approved"].get("identity")
            if approved:
                examined.update(e["author_slot"] for e in approved["evidence"])
                first = approved["evidence"][0]
                author = first["author"]
                confirmed.setdefault(author.get("id") or author["name"], first)
            examined_slots += len(examined)
        parts.append(f'<p>身份核查覆盖 {examined_slots} / {author_slots} 个作者署名位次，'
                     '同一作者参与多篇论文时按论文分别计入。知名引用者仅统计证据验收通过的署名。</p>')
        if confirmed:
            cards = [researcher(e["author"]["name"], e["title"], "查看身份依据 · " + e["id"],
                                e["id"], images.get(key)) for key,e in confirmed.items()]
            parts.append('<h3>已核实的引用论文作者</h3><div class="people">' + "".join(cards)
                         + '</div><small>署名表明参与论文，个人评价需有单独证据。</small>')
    if not stats["distinct_confirmed_authors"]:
        parts.append('<p>本次尚未核实符合条件的引用作者。未核实的身份不计入统计。</p>')
    parts.append('</section>')
    parts.append('<section id="coverage"><div class="kicker">AGENT AUDIT</div><h2>调查范围与覆盖</h2>')
    parts.append('<div class="metrics">' + "".join(
        f'<div class="metric"><strong>{sum(row[key] for row in stats["by_work"])}</strong>{label}</div>'
        for key, label in (("admitted", "纳入核查"), ("fulltext", "取得全文"),
                           ("located", "定位到引文"), ("positive", "确认正向影响"))
    ) + '</div>')
    totals = {k: sum(row[k] for row in stats["by_work"]) for k in ("admitted","fulltext","located","positive")}

    parts.append(f'<p>{h(results["identity"]["rule"])}。运行目录 <code>{h(state.root.name)}</code></p>')
    parts.append('<div class="twins">')
    parts.append(funnel([("纳入配对",totals["admitted"]),("取得全文",totals["fulltext"]),
                        ("定位到正文引文",totals["located"]),("确认正向影响",totals["positive"])]))
    counts = Counter(marks.get(p["id"], ("未通过核查",))[0] for p in table["pairs"])
    labels = list(dict.fromkeys([*USES_CN.values(), *counts]))
    parts.append(bars("引用意图与用途 · 配对数", [(label,counts[label],"accent" if label in
                      {"方法采用","资源复用","研究扩展"} else "") for label in labels],len(table["pairs"])) + '</div>')
    if editorial:
        parts.append('<p class="revision">正向统计采用逐条复核后的结论。案例内附原始验收记录和复核说明。</p>'
                     '<p><a href="report-before-visual.html">查看更新前的报告</a> · '
                     '<a href="../../output/sjtu-学术影响力调研报告.html">三位学者的综合分析</a></p>')
    if evaluations := stats["independent_evaluations"]:
        parts.append(f'<p>独立评价验收 {sum(evaluations.get(k, 0) for k in ("confirmed", "none", "uncertain"))} 篇，'
                     f'含明确肯定 {evaluations.get("positive", 0)} 篇，含明确局限 {evaluations.get("limitation", 0)} 篇。'
                     '同篇可以同时计入肯定和局限。</p>')
    parts.append(f'<p>数据源 {h(config["source"])}。代表作年份 {h(config["work_years"])}，后续作品年份 '
                 f'{h(config["citation_years"])}。代表作按 {h(config["representative_rule"])} 排序，'
                 f'后续作品按 {h(config["candidate_rule"])} 排序。发表记录扫描上限 {config["publication_scan"]} 篇，'
                 f'每篇代表作候选扫描上限 {config["candidate_scan"]} 篇，最多核查 {config["candidates_per_work"]} 篇。</p>'
                 f'<p>本次获取发表记录 {stats["publication_records"]} 条，入选 {stats["representatives"]} 篇代表作。'
                 f'核实知名引用者 {stats["distinct_confirmed_authors"]} 位。{h(stats["denominator"])}</p>')
    parts.append(f'<p>调用预算为 HTTP {config["network_budget"]} 次、工具 {config["tool_budget"]} 次、'
                 f'模型 {config["model_budget"]} 次（验收预留 {config["verifier_reserve"]} 次）。'
                 f'正文最多 {config.get("body_max_steps", config["max_steps"])} 步，'
                 f'身份最多 {config["max_steps"]} 步。</p>')
    if focus := config.get("focus"):
        parts.append(f'<p>关注问题：{h(focus)}</p>')
    if not results.get("acceptance_sample") and (
        any(event["kind"] == "identity_source_unconfigured" for event in events)
        or not (config.get("official_search") or config.get("official_directories"))
    ):
        parts.append('<p>本轮未配置官方身份搜索来源。引用作者的院士、Fellow 和获奖等身份保留为待核验。'
                     '正文结论仍以实际取得并通过验收的证据为准。</p>')
    filters = [(label, config[key]) for key, label in
               (("work_keywords", "代表作研究词"), ("work_exclude_title_terms", "代表作排除词"),
                ("candidate_keywords", "候选优先词"), ("candidate_deprioritize_terms", "候选降序词"))
               if config.get(key)]
    if filters:
        parts.append('<h3>筛选关键词</h3><div class="filter-grid">')
        for label, terms in filters:
            chips = "".join(f"<li><strong>{h(term)}</strong></li>" for term in terms)
            parts.append(f'<div class="filter-group"><h4>{h(label)}</h4><ul>{chips}</ul></div>')
        parts.append("</div>")
    if selection := results.get("acceptance_sample"):
        parts.append('<p class="revision">独立正文验收样本。定向选入案例用于测试能否识别原文评价。'
                     '本批只评估正文，验收集的结果不用于估计一般候选中的评价比例。</p>'
                     f'<p><a href="sample-design.json">查看全部样本的入选记录</a>。本组定向选入 {selection["directed"]} 篇。</p>')
    parts.append('<div class="scroll"><table><thead><tr><th>代表作</th><th>检索</th><th>去重合格</th>'
                 '<th>纳入</th><th>全文</th><th>定位</th><th>正向</th><th>已核实非正向</th>'
                 '<th>知名署名</th></tr></thead><tbody>')
    for row in stats["by_work"]:
        parts.append("<tr><th>" + h(row["title"]) + "</th>" + "".join(
            f'<td>{row[k]}</td>' for k in ("retrieved", "deduplicated_eligible", "admitted", "fulltext", "located",
                                          "positive", "verified_nonpositive", "identity_confirmed")) + "</tr>")
    parts.append('</tbody></table></div><p><a href="catalog.json">候选纳入、排除与版本登记</a>　'
                 f'<a href="{h(evidence_file)}">结构化证据表</a>　<a href="events.json">决策记录</a>　'
                 '<a href="actions.json">原始调用索引</a>　<a href="failures.json">失败记录</a></p></section>')
    for i, group in enumerate(results["groups"], 1):
        rep = group["representative"]
        parts.append(f'<section id="work-{i}"><div class="kicker">代表作　/　{i:02}</div><h2>{h(rep["title"])}</h2><p>{h(rep["selection_reason"])}。'
                     f'{group["retrieved"]} 条检索记录采用 {h(group["relation"])}。</p>')
        if group["error"]:
            parts.append(f'<p>检索失败：{h(group["error"])}</p>')
        pairs = [p for p in table["pairs"] if p["target"]["id"] == rep["id"]]
        uses = Counter(marks[p["id"]][0] for p in pairs if p["id"] in marks)
        if uses:
            parts.append(bars("正文引用用途",[(k,n,"accent" if k in
                             {"方法采用","资源复用","研究扩展","局部设计借鉴"} else "") for k,n in uses.most_common()],
                             len(pairs)))
        if not any(marks.get(p["id"], ("", "", False))[2] for p in pairs):
            parts.append("<p>在本次核查范围内，尚未确认可发布的正向引文证据。</p>")
        pairs.sort(key=lambda p: (not marks.get(p["id"], ("", "", False))[2], "body" not in p["approved"]))
        for pair in pairs:
            citing = pair["citing"]
            mark = marks.get(pair["id"], ("", "", False))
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
                    label = "知名署名"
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
                    parts.append(f'<details open data-evaluation="{h(pair["id"])}-{index}">'
                                 f'<summary><strong>{label}</strong> · 第 {e["page"]} 页 · <code>{h(finding["id"])}</code></summary>'
                                 f'<p class="evaluation-text">{h(finding["text"])}</p>'
                                 f'{evidence_excerpt(e | {"quote": finding["quote"]})}'
                                 f'<p>{source_link(e)}　<a href="{h(e["snapshot"])}">来源快照</a></p></details>')
            if "identity" in pair["approved"] and mark[2]:
                parts.append("<p>以上是该论文团队的正向使用或评价。身份记录对应参与署名的作者。</p>")
            parts.append("</article>")
        parts.append("</section>")
    parts.append('<section id="decisions"><h2>决策回放与调查局限</h2>')
    parts.append(audit_trace(events, table["pairs"], USES_CN))
    parts.append("<p>候选次序受数据库覆盖与公开全文偏好影响。PDF 阅读顺序、组引及版本差异可能留下无法定位的直接引文。"
                 "身份核查只覆盖指定人数，且受官方页面与独立署名关联材料的可得性限制。正向发现的范围以本报告列出的实际材料为限。</p>"
                 "</section></main></html>")
    atomic_write(state.root / name, "".join(parts).encode())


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
