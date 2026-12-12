"""Review earlier citation reports in separate directories against current evidence rules."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import os
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.__main__ import archive_original, load_env, models, open_run
from citation_audit.controller import Controller
from citation_audit.prompts import BODY, IDENTITY, VERIFY
from citation_audit.report import check_report, write_report
from citation_audit.state import State
from citation_audit.verify import check_evidence


def verdicts(root):
    rows = json.loads((root / "evidence.json").read_bytes())["pairs"]
    return {p["id"]: p for p in rows}


def category(row):
    v = row["approved"].get("body", {}).get("verdict")
    return (v["use"], v["evaluation"]) if v else None


def prepare(prefix, directory, comparison):
    source, cfg = open_run(directory)
    root = Path("runs") / f"{prefix}-{source.root.name.rsplit('-', 1)[-1]}"
    latest = verdicts(source.root)
    earlier = verdicts(comparison)
    if (root / "effective-config.json").exists():
        state, cfg = open_run(root)
        return state, cfg, latest, earlier
    state = State(root)
    with source.lock, state.lock:
        source.db.backup(state.db)
    for item in (source.root / "snapshots").iterdir():
        dest = root / "snapshots" / item.name
        try:
            os.link(item, dest)
        except OSError:
            shutil.copyfile(item, dest)
    cfg["body_max_steps"] = 24
    for key in ("tool_budget", "network_budget", "model_budget"):
        cfg[key] += 300
    for layer in cfg["models"].values():
        layer["max_tokens"] = max(2200, layer.get("max_tokens", 0))
    cfg.setdefault("routing", {})["max_tokens"] = 7168
    state.emit("effective-config.json", cfg)
    return state, cfg, latest, earlier


def recheck(controller, latest, earlier):
    state, cfg = controller.state, controller.config
    result = state.get("catalog", "result")
    state.recover()
    state.emit("catalog.json", result)
    state.emit("models.json", {k: model.public() for k, model in controller.llm.models.items()})
    state.emit("prompts.json", {"body": BODY, "identity": IDENTITY, "verifier": VERIFY})
    def priority(pair):
        row = latest[pair["id"]]
        return (not bool(row["checks"]["body"]["located"]), "body" in row["approved"])

    for pair in sorted(result["pairs"], key=priority):
        id_ = pair["id"]
        before = latest[id_]
        branch = before["checks"]["body"]
        task = state.get("task", branch["task_id"])
        prior = before["approved"].get("body")
        old = category(earlier[id_]) if id_ in earlier else None
        loc_unapproved = branch["located"] and not prior
        current = category(before)
        changed = bool(old and current and old != current and branch["located"])
        invalid = bool(prior and any(check_evidence(state, cfg, controller.fulltext, pair, "body", e)
                                     for e in prior["evidence"]))
        budget = not prior and bool(re.search(r"余量|步数上限|预算", branch["reason"] or ""))
        if not any((loc_unapproved, changed, invalid, budget)):
            if task["status"] in {"running", "needs_more"} and branch["status"] in {"done", "stopped"}:
                # An interrupted older review may have marked a now out-of-scope task as active.
                task.update(status=branch["status"], failure=branch["reason"],
                            approved=prior["verdict"]["id"] if prior else None)
                controller.persist(task)
            continue
        if state.get("revision", "review-" + task["id"]):
            continue
        task["evidence_ids"] = [e["id"] for e in controller.evidences(task)
                                if not check_evidence(state, cfg, controller.fulltext, pair, "body", e)]
        task.update(status="running", failure=None, retryable=False, step_limit=task["steps"]+8)
        for version in task["versions"]:
            controller.dispatch(pair, task, "locate_citation", {"version": version}, "按严格年份后缀重新定位", "报告补查", manual=True)
        evidence = controller.evidences(task)
        for e in evidence[:5]:
            if e.get("scope") == "anchor":
                controller.dispatch(pair, task, "read_span", {"id": e["id"], "scope": "near"}, "补读正文上下文", "报告补查")
        for _ in range(3):
            if task["evidence_ids"] or not (followup := controller.body_stop_followup(task)):
                break
            action, args, reason = followup
            controller.dispatch(pair, task, action, args, reason, "定向正文补查")
            task["steps"] += 1
        if task["evidence_ids"]:
            task["review_instruction"] = "按正文复核每种用途。背景提及与比较可以收录。检查同姓同年标记，并区分实际运行基准实验和引用他人成绩。"
            controller.review_background(pair, task)
        if task["status"] not in {"done", "stopped"}:
            if not task["evidence_ids"]:
                reason = ("已核对可用全文，未定位能绑定代表作的引文" if task["versions"]
                          else "未取得可用全文，正文来源限制见调用记录")
            else:
                reason = task["issues"][-1] if task["issues"] else "正文证据尚不足以支持明确的引用用途"
            task.update(status="stopped", failure=reason)
        if task.get("retryable") and prior and not invalid:
            task.update(status="done", approved=prior["verdict"]["id"], failure=None, retryable=False)
        controller.persist(task)
        state.put("revision", "review-" + task["id"], {"task": task["id"], "before": category(before),
                  "located_without_approval": bool(loc_unapproved), "category_changed": bool(changed),
                  "stricter_match_invalidated_verdict": invalid, "budget_followup": budget,
                  "outcome": task["status"]})
        print(state.root.name, task["id"], task["status"], flush=True)
    write_report(state, result, cfg, controller.fulltext)
    verified = check_report(state, result, cfg, controller.fulltext)
    state.emit("report-check.json", verified)
    archive_original(state)
    print(state.root, verified, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix")
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--previous-prefix", required=True)
    args = parser.parse_args()
    load_env()
    jobs, shared = [], {}
    for source in args.sources:
        i = source.name.rsplit("-", 1)[-1]
        state, cfg, latest, earlier = prepare(args.prefix, source, Path(f"{args.previous_prefix}-{i}"))
        controller = Controller(state, cfg, models(cfg))
        for role, quota in controller.llm.quotas.items():
            controller.llm.semaphores[role] = shared.setdefault(quota.scope, controller.llm.semaphores[role])
        jobs.append((controller, latest, earlier))
    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        list(pool.map(lambda job: recheck(*job), jobs))


if __name__ == "__main__":
    main()
