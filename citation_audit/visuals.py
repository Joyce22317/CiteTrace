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
