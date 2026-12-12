"""Replay saved full-text versions with independent evaluation in a fresh directory."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.__main__ import load_env, models, open_run
from citation_audit.controller import Controller
from citation_audit.evaluation import assess
from citation_audit.report import h, link
from citation_audit.state import State, atomic_write, stable_id


def render(root, rows):
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>作者评价前后对照</title>',
             '<style>body{max-width:65rem;margin:2rem auto;padding:0 1rem;font:16px/1.65 sans-serif;'
             'background:#edf3f5;color:#173142}article{background:#fff;padding:1rem 1.4rem;border-radius:.6rem;'
             'margin:1rem 0}blockquote{border-left:3px solid #33917f;margin:0;padding-left:1rem}</style>',
             '<h1>作者评价前后对照</h1>',
             '<p>同一全文上的旧引用裁决与独立评价结果。结果中「未见明确评价」仅适用于送审片段。</p>']
    for row in rows:
        before, after = row["before"], row["after"]
        cohort = "定向对照" if row["cohort"] == "controls" else "未参与调试的样本"
        parts.append(f'<article><p>{cohort}</p><h2>{link(row["source"], row["citing"])}</h2>'
                     f'<p>代表作　{h(row["representative"])}</p><p>旧裁决　{h(before["text"])}</p>')
        if not after:
            parts.append("<p>缺少可送审的原文证据。</p>")
        else:
            parts.append(f'<p>独立评价　{h(after["reason"])}</p>')
            for item in after["findings"]:
                name = "明确肯定" if item["polarity"] == "positive" else "明确局限"
                evidence = next(e for e in row["evidence"] if e["id"] == item["id"])
                snapshot = Path(row["label"]) / evidence["snapshot"]
                parts.append(f'<p><strong>{name}</strong>　{h(item["text"])}　'
                             f'<a href="{h(snapshot.as_posix())}">第 {evidence["page"]} 页快照</a></p>'
                             f'<blockquote>{h(item["quote"])}</blockquote>')
        parts.append("</article>")
    atomic_write(root / "report.html", "".join(parts).encode())


def run_case(root, spec, shared):
    source, cfg = open_run(spec["run"])
    pair = next(p for p in source.get("catalog", "result")["pairs"] if p["id"] == spec["pair"])
    tid = stable_id("T", [pair["id"], "body"])
    prior = source.get("task", tid)
    baseline = source.get("verdict", prior.get("approved"), {})
    case = State(root / spec["label"])
    case.emit("effective-config.json", cfg)
    for version in prior["versions"].values():
        rel = version["snapshot"]
        source.read(rel)
        if not (case.root / rel).exists():
            try:
                os.link(source.root / rel, case.root / rel)
            except OSError:
                shutil.copyfile(source.root / rel, case.root / rel)
    task = case.get("task", tid) or prior | {"history": [], "evidence_ids": [], "issues": []}
    controller = Controller(case, cfg, models(cfg))
    if "verifier_reasoner" not in controller.llm.models:
        raise ValueError("独立评价验收需要配置 Reasoner")
    for role in controller.llm.semaphores:
        controller.llm.semaphores[role] = shared
    if not task["evidence_ids"]:
        for version in task["versions"]:
            controller.dispatch(pair, task, "locate_citation", {"version": version},
                                "重放已登记的正文版本", "评价对照", manual=True)
    assess(controller, pair, task)
    data = {"label": spec["label"], "cohort": spec["cohort"], "source": pair["citing"]["source_url"],
            "citing": pair["citing"]["title"], "representative": pair["target"]["title"],
            "before": {k: baseline.get(k) for k in ("use", "evaluation", "text")},
            "after": task.get("assessment"), "evidence": controller.evidences(task)}
    case.emit("comparison.json", data)
    print(spec["label"], (data["after"] or {}).get("status"),
          [x["polarity"] for x in (data["after"] or {}).get("findings", [])], flush=True)
    return data


if __name__ == "__main__":
    from threading import BoundedSemaphore

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    load_env()
    specs = json.loads(args.spec.read_bytes())
    shared = BoundedSemaphore(2)
    rows = []
    for cohort in dict.fromkeys(spec["cohort"] for spec in specs):
        subset = [spec for spec in specs if spec["cohort"] == cohort]
        with ThreadPoolExecutor(max_workers=2) as pool:
            rows.extend(pool.map(lambda spec: run_case(args.output, spec, shared), subset))
        render(args.output, rows)
