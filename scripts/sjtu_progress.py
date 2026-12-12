"""Show SQLite checkpoints for any OpenAlex citation-audit runs."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.verify import positive


def status(root):
    file = root / "state.sqlite3"
    if not file.is_file():
        print(root, "等待创建", sep=" | ")
        return
    with sqlite3.connect(file.as_uri()+"?mode=ro",uri=True,timeout=10) as db:
        db.execute("BEGIN")
        tasks = [json.loads(r[0]) for r in db.execute("select data from task")]
        verdicts = {key: json.loads(data) for key, data in db.execute("select id,data from verdict")}
        evidence = {key for key, in db.execute("select id from evidence")}
        actions = [(k,s,json.loads(a),json.loads(b) if b else {}) for k,s,a,b in db.execute(
            "select kind,status,data,result from action where kind in ('agent_model','verifier_model')")]
        versions = db.execute("select data from catalog where id='result'").fetchone()
    phases = Counter(t["status"] for t in tasks)
    pair_count = len(json.loads(versions[0])["pairs"]) if versions else 0
    checked = defaultdict(set)
    author_positions = 0
    budget_stops = Counter()
    for task in tasks:
        pair = task["pair_id"]
        if task["role"] == "identity":
            author_positions += len(set(task.get("attempted_slots", [])))
        if task["status"] == "stopped" and re.search(
                r"余量|步数上限|步骤.*不足|预算耗尽|Token 上限", task.get("failure") or ""):
            budget_stops[task["role"]] += 1
        if task["role"] == "body":
            if task.get("versions"):
                checked["fulltext"].add(pair)
            if any(key in evidence for key in task.get("evidence_ids", [])):
                checked["located"].add(pair)
        verdict = verdicts.get(task.get("approved"))
        if task["status"] != "done" or not verdict or verdict["decision"] not in {"approve", "narrow"}:
            continue
        checked[task["role"]].add(pair)
        if task["role"] == "body" and positive(verdict):
            checked["positive"].add(pair)
    model = defaultdict(Counter)
    for _, st, action, result in actions:
        name = result.get("model") or action.get("model", {}).get("model")
        model[name]["completed"] += st == "ok"
        model[name]["429"] += result.get("http_status") == 429
        model[name]["tokens"] += (result.get("usage") or {}).get("total_tokens") or 0
    report = "report.html" if (root / "report-check.json").exists() else "待生成"
    print(f"{root.name} | 配对 {pair_count} | 已验收 {phases['done']}，已停止 {phases['stopped']}，"
          f"处理中 {phases['running']+phases['needs_more']}，待开始 {phases['pending']} | 报告 {report}")
    print("  论文配对 | " + " | ".join(f"{label} {len(checked[key])}" for key,label in
          (("fulltext","取得全文"),("located","定位引文"),("body","正文通过"),
           ("positive","正向通过"),("identity","署名身份通过"))))
    print(f"  已查作者位次 {author_positions} | 因余量或预算停止 正文 {budget_stops['body']}，身份 {budget_stops['identity']}")
    for name, data in model.items():
        print(f"  {name} | 成功 {data['completed']} 次 | 已报告 Token {data['tokens']} | HTTP 429 {data['429']}")
    return pair_count, len(checked["body"]), len(checked["positive"])


def stage(path):
    match = re.search(r"-n(\d+)-\d+$", path.name)
    return int(match[1]) if match else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pattern",nargs="?",default="sjtu-*")
    parser.add_argument("--watch", type=int, metavar="SECONDS")
    parser.add_argument("--latest", action="store_true", help="大批次只显示当前最高轮次")
    args=parser.parse_args()
    if args.watch is not None and args.watch < 1:
        parser.error("--watch 至少为 1 秒")
    try:
        while True:
            roots = sorted(p for p in Path("runs").resolve().glob(args.pattern) if p.is_dir())
            if args.latest and roots:
                highest = max(map(stage, roots))
                roots = [p for p in roots if stage(p) == highest]
            print(datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"))
            totals = [value for root in roots if (value := status(root)) is not None]
            if args.latest and totals:
                admitted, body, found = map(sum,zip(*totals))
                print(f"当前轮已创建 {len(totals)} 个运行 | 纳入 {admitted} | 正文通过 {body} | 正向通过 {found}")
            if not roots:
                print("暂无匹配的运行目录。后台批处理可能仍在等前一轮结束。")
            if args.watch is None:
                break
            sys.stdout.flush()
            time.sleep(args.watch)
    except KeyboardInterrupt:
        pass
