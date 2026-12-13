"""Accessible static charts for HTML citation reports."""
from html import escape


CHART_CSS = """
.chart{margin:1.1rem 0;padding:.85rem 1rem;border:1px solid #d4e2de;border-radius:.65rem}
.chart h3{margin:.15rem 0 .75rem}
.chart-row{display:grid;grid-template-columns:minmax(8rem,1fr) 2.7fr 3rem;align-items:center;gap:.7rem;margin:.45rem 0}
.chart-track{height:.65rem;background:#edf2f3;border-radius:9px;overflow:hidden}
.chart-fill{height:100%;background:#557b9f;border-radius:9px}
.chart-fill.accent{background:#22826c}.chart-fill.warning{background:#ab622e}
.chart-row strong{text-align:right;font-variant-numeric:tabular-nums}
.funnel{display:grid;gap:.55rem;text-align:center;margin:.7rem 0}
.funnel-step{width:max(var(--width),29%);margin:auto;background:#527b9e;color:white;border-radius:.42rem;padding:.38rem .7rem;line-height:1.4}
.funnel-step.accent{background:#176c58}.funnel-step strong{display:block;color:white;font-size:1.1rem}
.relationship{display:flex;flex-direction:column;align-items:center;gap:.8rem;margin:.9rem 0}
.relationship>*{position:relative;padding:.55rem 1rem;background:#e9f1f7;border:1px solid #d4e2de;border-radius:.45rem;text-align:center}
.relationship>*+*::before{content:'';position:absolute;height:.82rem;background:#7896a6;width:2px;top:-.85rem;left:50%}
.relationship>:last-child{background:#e6f5ee}
@media(max-width:520px){.chart-row{grid-template-columns:minmax(6rem,1.1fr) 1fr 2rem;gap:.4rem;font-size:.86rem}}
"""


def bars(title, series, denominator):
    output = [f'<div class="chart"><h3>{escape(title)}</h3>']
    for label, count, tone in series:
        percentage = min(100, 100 * count / max(1, denominator))
        output.append(f'<div class="chart-row"><span>{escape(label)}</span>'
                      f'<div class="chart-track" aria-hidden="true"><div class="chart-fill {tone}" style="width:{percentage:.2f}%"></div></div>'
                      f'<strong>{count}</strong></div>')
    return "".join(output) + "</div>"


def funnel(series):
    limit = max((count for _, count in series), default=1)
    steps = []
    for i, (label, count) in enumerate(series):
        tone = " accent" if i == len(series)-1 else ""
        steps.append(f'<div class="funnel-step{tone}" style="--width:{count/max(1,limit)*100:.2f}%">'
                     f'{escape(label)}<strong>{count}</strong></div>')
    return '<div class="chart"><h3>调查覆盖漏斗</h3><div class="funnel">' + "".join(steps) + "</div></div>"

def citation_map(person, work, anchor, rows):
    """Each branch describes authorship separately from the paper's use."""
    if not rows:
        return ""
    def node(label, dest):
        return f'<a href="#{escape(dest)}">{escape(label)}</a>'
    branches = []
    for title, dest, authors, use, evidence in rows:
        people = " · ".join(node(n, ref) if ref else escape(n) for n, ref in authors)
        branches.append(f'<li><div>{node(title, dest)}<small>署名　{people}</small></div>'
                        f'<div>{node(use, evidence)}</div></li>')
    return (f'<div class="tree"><div class="root"><b>{escape(person)}</b>共同署名{node(work,anchor)}</div>'
            '<div class="limbs"><small>被以下论文引用　 /　 点击论文、作者或用途查看证据</small>'
            '<ul>' + ''.join(branches) + '</ul></div></div>')


def audit_trace(events, pairs, uses):
    tasks = {p["approved"]["body"]["verdict"].get("task_id"): p for p in pairs if "body" in p["approved"]}
    labels = {"read_span":"扩读上下文", "find_open_version":"寻找公开版本", "lookup_official":"查询官方来源",
              "resolve_author":"核对作者身份", "stop":"停止补查", "submit":"提交初判"}
    steps = []
    for event in events:
        data = event["data"]
        if event["kind"] != "decision" or data.get("action") not in labels:
            continue
        pair = tasks.get(event["task"])
        reason = escape(str(data.get("reason") or "未记录理由"))
        evidence = ""
        outcome = ""
        if pair:
            body = pair["approved"]["body"]
            ids = body["verdict"]["ids"]
            if ids:
                eid = escape(data["trigger"] if data.get("trigger") in ids else ids[0])
                evidence = f'<a href="#{eid}">{escape(pair["citing"]["title"])} ↗</a>'
            if data["action"] == "submit":
                use = body["verdict"]["use"]
                outcome = f'<b class="pill">最终验收 · {escape(uses.get(use, use))}</b>'
        steps.append(f'<li><strong>事件 {event["seq"]} · {labels[data["action"]]}</strong>{evidence}<p>{reason}</p>{outcome}</li>')
    if not steps:
        return ""
    more = ('<details><summary>其余决策记录</summary><ol class="trail">' + ''.join(steps[4:]) +
            '</ol></details>') if len(steps)>4 else ""
    return '<h3>智能体决策回放</h3><ol class="trail">'+''.join(steps[:4])+'</ol>'+more
