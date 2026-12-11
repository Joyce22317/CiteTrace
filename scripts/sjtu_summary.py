"""Assemble completed citation audits into one reader-facing HTML report."""
import argparse
import json
import os
from html import escape
from pathlib import Path


CSS = """
:root{color-scheme:light;font:16px/1.65 'Microsoft YaHei','Noto Sans SC',sans-serif;color:#17323e;background:#f6f8f5}
*{box-sizing:border-box}body{margin:0}header{background:#10383c;color:white;padding:3.3rem max(5vw,calc((100vw - 72rem)/2))}
header p{margin:0;color:#cfe6df}h1{font-size:clamp(2rem,6vw,3.4rem);line-height:1.2;margin:.3em 0}
main{max-width:74rem;margin:auto;padding:1.6rem 1rem 4rem}h2{margin-top:2rem;font-size:1.45rem}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(15rem,1fr));gap:.8rem}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(10rem,1fr));gap:.7rem;margin-top:-2.7rem}
.metric,article{background:white;padding:1rem 1.2rem;border:1px solid #d7e3df;border-radius:.65rem}
.metric strong{display:block;color:#19685e;font-size:2rem;line-height:1.2}article h3{margin:0}
article small{color:#46606a}a{color:#09675d;text-underline-offset:.23em;overflow-wrap:anywhere}
a:focus-visible{outline:2px solid #136259;outline-offset:4px}ul{padding-left:1.3rem}
blockquote{padding:.8rem;margin:.7rem 0;background:#eff6f3;border-left:.22rem solid #679c90}
summary{cursor:pointer;font-weight:600}footer{margin-top:2.5rem;color:#45616b}
"""


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def h(value):
    return escape(str(value), quote=True)


def relative(path, parent):
    return Path(os.path.relpath(path.resolve(), parent.resolve())).as_posix()


def assemble(runs, output, supplements=()):
    cards, findings, rechecked = [], [], []
    totals = dict(admitted=0, fulltext=0, located=0, positive=0)
    for run in runs:
        config = read(run / "effective-config.json")
        name = config["scholar"]["name"]
        table = read(run / "evidence.json")
        coverage = read(run / "coverage.json")
        verified = read(run / "report-check.json")
        if any(check["status"] in {"running", "pending", "needs_more"}
               for pair in table["pairs"] for check in pair["checks"].values()):
            raise ValueError(f"运行尚未全部结束：{run.name}")
        counts = {k: sum(row[k] for row in coverage["by_work"]) for k in totals}
        trace = run / "expansion.json"
        review_notes = {}
        if trace.exists() and read(trace).get("requeued") is not None:
            from sjtu_editorial_report import ADJUST
            review_notes = ADJUST
        counts["positive"] = 0
        report = relative(run / "report.html", output.parent)
        evidence = relative(run / "evidence.json", output.parent)
        usage = relative(run / "model-usage.json", output.parent)
        for pair in table["pairs"]:
            entry = pair["approved"].get("body")
            if not entry:
                continue
            verdict = entry["verdict"]
            if verdict["evaluation"] != "positive" and (verdict["use"] not in
                    {"method_adoption", "resource_reuse", "extension"} or verdict["evaluation"] == "negative"):
                continue
            note = next((review_notes[e["id"]] for e in entry["evidence"] if e["id"] in review_notes), None)
            if note and not note[2]:
                continue
            counts["positive"] += 1
            sources = " · ".join(f'<a href="{h(report)}#{h(e["id"])}">{h(e["id"])}</a>'
                                 for e in entry["evidence"])
            quote = entry["evidence"][0]["quote"]
            findings.append(f'<article><small>{h(name)} · {h(pair["target"]["title"])}</small>'
                            f'<h3>{h(pair["citing"]["title"])}</h3><p>{h(note[1] if note else verdict["text"])}</p>'
                            f'<details><summary>原文短引与证据</summary><blockquote lang="en">{h(quote)}</blockquote>'
                            f'<p>{sources}</p></details></article>')
        for k in totals:
            totals[k] += counts[k]
        cards.append(f'<article><h3>{h(name)}</h3><p>核查 {counts["admitted"]} 个配对，取得全文 {counts["fulltext"]} 个，'
                     f'定位 {counts["located"]} 个。</p><p>确认 {counts["positive"]} 条正向配对，'
                     f'{verified["verified_claims"]} 项发布主张通过证据回查。</p>'
                     f'<a href="{h(report)}">查看个人报告</a> · <a href="{h(evidence)}">证据表</a> · '
                     f'<a href="{h(usage)}">模型用量</a></article>')
    for directory in supplements:
        revisions = read(directory / "revisions.json")
        original = set(read(directory / "supplement-scope.json")["prior_claims"])
        accepted = set()
        revision_id = None
        for id_, revision in revisions.items():
            changes = revision.get("changes", [])
            if changes and {c["prior_claim"] for c in changes} == original:
                revision_id = id_
                accepted = {c["new_verdict"] for c in changes if c.get("new_verdict")}
        if not (revision_id and accepted):
            continue
        checked = read(directory / (revision_id + "-evidence.json"))
        scholar = read(directory / "effective-config.json")["scholar"]["name"]
        report = relative(directory / (revision_id + ".html"), output.parent)
        for pair in checked["pairs"]:
            for role, entry in pair["approved"].items():
                verdict = entry["verdict"]
                if verdict["id"] not in accepted:
                    continue
                label = "署名与学术身份" if role == "identity" else "正文证据"
                sources = " · ".join(f'<a href="{h(report)}#{h(e["id"])}">{h(e["id"])}</a>'
                                     for e in entry["evidence"])
                quote = entry["evidence"][0]["quote"]
                rechecked.append(f'<article><small>{h(scholar)} · {label}</small><h3>{h(pair["citing"]["title"])}</h3>'
                                 f'<p>{h(verdict["text"])}</p><details><summary>原文短引与证据</summary>'
                                 f'<blockquote>{h(quote)}</blockquote><p>{sources}</p></details></article>')
    labels = {"admitted":"纳入核查", "fulltext":"取得公开全文", "located":"定位到正文引文", "positive":"确认正向影响"}
    metrics = "".join(f'<div class="metric"><strong>{n}</strong>{labels[key]}</div>' for key,n in totals.items())
    outcome = '<div class="grid">' + ''.join(findings) + '</div>' if findings else '<p>本次抽样尚未确认可发布的正向影响。</p>'
    supplements_html = ('<h2>既有证据的推理模型复验</h2><p>以下条目使用上一轮保存的原文和官方材料，'
                        '通过本次推理模型重验。统计卡仅计算本轮抽样。</p><div class="grid">'
                        + ''.join(rechecked) + '</div>') if rechecked else ''
    html = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>三位学者的引用影响调查</title><style>{CSS}</style>
    <header><p>上海交通大学学者引用调研</p><h1>三位学者的引用影响调查</h1>
    <p>按代表作复查后续论文的正文引文、研究用途与署名来源。</p></header>
    <main><div class="metrics">{metrics}</div><h2>调查覆盖</h2><div class="grid">{''.join(cards)}</div>
    <h2>经证据复核的正向发现</h2>{outcome}{supplements_html}
    <footer>统计单位为代表作与后续论文的配对。同一代表作下的多个引文位置只计一次。
    各运行使用独立的抽样范围，不能从未确认的样本推断全部后续引用。</footer></main></html>'''
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html,encoding="utf-8")


if __name__ == "__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("runs",nargs="+",type=Path)
    cli.add_argument("--output",required=True,type=Path)
    cli.add_argument("--supplement",action="append",default=[],type=Path)
    args=cli.parse_args()
    assemble(args.runs,args.output,args.supplement)
