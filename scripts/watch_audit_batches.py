"""Write a self-refreshing local progress page until all selected reports pass replay."""
import argparse
from datetime import datetime
from html import escape
from pathlib import Path
import contextlib
import io
import json
import os
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.state import atomic_write
from scripts.sjtu_progress import status


def report_link(root, name, output, label):
    relative = Path(os.path.relpath(root / name, output.parent)).as_posix()
    return f'<a href="{escape(relative, quote=True)}">{escape(label)}</a>'


def render(runs, output, baseline_prefix, interval):
    parts = []
    all_done = True
    for root in runs:
        complete = (root / "report-check.json").is_file()
        paused = (root / "paused.json").is_file()
        all_done &= complete or paused
        config = root / "effective-config.json"
        settings = json.loads(config.read_bytes()) if config.is_file() else {}
        scholar = settings.get("scholar", {}).get("name", root.name)
        if paused:
            scholar += " · 已暂停，保留检查点"
        elif settings.get("acceptance_reasoner_only"):
            scholar += " · Reasoner 对照"
        message = io.StringIO()
        with contextlib.redirect_stdout(message):
            totals = status(root.resolve())
        parts.append(f"<section><h2>{escape(scholar)}</h2><pre>{escape(message.getvalue())}</pre>")
        if (root / "sample-design.json").is_file():
            records = json.loads((root / "sample-design.json").read_bytes())
            parts.append("<p>" + report_link(root, "sample-design.json", output, "全部验收名单") + "</p>")
            for row in records:
                control = row.get("control")
                if control:
                    parts.append(f'<p><strong>定向选入</strong> · {escape(row["citing_title"])}<br>'
                                 f'{escape(control["expected"])}。{escape(control["reason"])} '
                                 f'<a href="{escape(control["source"], quote=True)}">原文</a></p>')
        if complete:
            parts.append("<p>" + report_link(root, "report.html", output, "打开已回查报告") + "</p>")
            if (root / "fixed-sample.json").exists() and not (root / "sample-design.json").exists():
                suffix = root.name.rsplit("-", 1)[-1]
                old = Path(f"{baseline_prefix}-{suffix}") / "coverage.json"
                if old.is_file() and totals:
                    previous = json.loads(old.read_bytes())
                    evidence = json.loads(old.with_name("evidence.json").read_bytes())
                    before_body = sum("body" in pair["approved"] for pair in evidence["pairs"])
                    before_positive = sum(row["positive"] for row in previous["by_work"])
                    _, body, positive = totals
                    parts.append(f'<p>正文通过 {before_body} → {body}（{body-before_body:+d}）'
                                 f'　正向引用 {before_positive} → {positive}（{positive-before_positive:+d}）</p>')
        parts.append("</section>")
    now = escape(datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"))
    refresh = "" if all_done else f'<meta http-equiv="refresh" content="{interval}">'
    html = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'{refresh}<title>引文核查进度</title><style>html{{background:#edf3f5;color:#153044;font:16px/1.6 sans-serif}}'
            'body{max-width:66rem;margin:2rem auto;padding:0 1rem}section{background:#fff;border:1px solid #d7e5e8;'
            'border-radius:.7rem;margin:1rem 0;padding:1rem 1.4rem}pre{white-space:pre-wrap;font:inherit}'
            'a{color:#146964}h2{margin:.2rem 0}</style><h1>引文核查进度</h1>'
            f'<p>最近刷新 {now} · {"运行已结束或暂停" if all_done else "后台运行中"}</p>' + "".join(parts))
    atomic_write(output, html.encode())
    return all_done


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--baseline-prefix", required=True)
    parser.add_argument("--interval", type=int, default=15)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    while not render(args.runs, args.output, args.baseline_prefix, max(1, args.interval)):
        time.sleep(max(1, args.interval))
