"""Expand a completed sample in a separate run, reusing snapshots and checkpoints."""
import argparse
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.__main__ import perform
from citation_audit.config import effective, load_env
from citation_audit.state import State
from citation_audit.verify import positive


def prioritize_rechecks(state, cfg):
    tasks = state.all("task")
    decisions = state.all("verdict")
    positives = {t["pair_id"] for t in tasks.values() if t["role"] == "body" and t["status"] == "done"
                 and t.get("approved") in decisions and positive(decisions[t["approved"]])}
    requeued = {"body":0,"identity":0}
    for id_, task in tasks.items():
        if task["status"] != "stopped":
            continue
        role = task["role"]
        if role == "identity" and task["pair_id"] not in positives:
            continue
        task.update(status="pending",retryable=False, failure=None,
                    step_limit=task["steps"]+cfg["max_steps"])
        task["issues"] = [*task["issues"][-2:], "扩样复查。已有记录可用，优先尝试尚未执行且有明确证据价值的动作。"]
        state.put("task",id_,task)
        state.event(id_,"recheck_requested",limit=task["step_limit"])
        requeued[role] += 1
    return requeued


def expand(source, target, per_work, deep_recheck=False):
    cfg = json.loads((source / "effective-config.json").read_text(encoding="utf-8"))
    if per_work <= cfg["candidates_per_work"] or per_work > cfg["candidate_scan"]:
        raise ValueError("扩样上限须高于当前样本，且不得超出候选扫描上限")
    target.mkdir(parents=True, exist_ok=False)
    snapshots = target / "snapshots"
    snapshots.mkdir()
    with sqlite3.connect(source / "state.sqlite3") as original, sqlite3.connect(target / "state.sqlite3") as copy:
        original.backup(copy)
    for item in (source / "snapshots").iterdir():
        try:
            os.link(item, snapshots / item.name)
        except OSError:
            shutil.copyfile(item, snapshots / item.name)
    state = State(target)
    before = state.get("catalog", "result")
    if not before:
        raise ValueError("原运行缺少文献登记结果")
    cfg["candidates_per_work"] = per_work
    requeued = None
    if deep_recheck:
        cfg.update(max_steps=max(cfg["max_steps"],13),identity_candidates=max(cfg["identity_candidates"],8),
                   identity_min_authors=max(cfg.get("identity_min_authors",0),6),concurrency=2)
        for layer in cfg.setdefault("models",{"default":{"provider":"deepseek"}}).values():
            layer.update(rpm=7,tpm=180000,concurrency=2,max_tokens=max(layer.get("max_tokens",1500),1500))
        routing = cfg.setdefault("routing", {})
        routing["max_tokens"] = max(routing.get("max_tokens",6144),6144)
        requeued = prioritize_rechecks(state,cfg)
    expected_pairs = len(before["groups"]) * per_work
    cfg["verifier_reserve"] = max(cfg["verifier_reserve"], expected_pairs * 4)
    cfg["model_budget"] = max(cfg["model_budget"], expected_pairs * (cfg["max_steps"] * 3 + 8))
    cfg["tool_budget"] = max(cfg["tool_budget"], expected_pairs * (cfg["max_steps"] * 2 + 4))
    cfg["network_budget"] = max(cfg["network_budget"], expected_pairs * max(18,6+5*cfg.get("identity_min_authors",0)))
    state.emit("effective-config.json", cfg)
    state.emit("expansion.json", {"source_run": source.name, "prior_pairs": len(before["pairs"]),
                                  "candidates_per_work": per_work,"requeued":requeued})
    with state.tx():
        state.db.execute("DELETE FROM catalog WHERE id='result'")
    state.event("run", "sample_expanded", source=source.name, new_limit=per_work, old_pairs=len(before["pairs"]))
    perform(state, effective(cfg), False)
    current = state.get("catalog", "result")
    old_ids = {p["id"] for p in before["pairs"]}
    new_ids = {p["id"] for p in current["pairs"]}
    state.emit("expansion.json", {"source_run": source.name, "prior_pairs": len(old_ids),
                                  "reused_pairs": len(old_ids & new_ids), "admitted_pairs": len(new_ids),
                                  "added_pairs": len(new_ids - old_ids), "candidates_per_work": per_work,
                                  "requeued":requeued})
    if old_ids - new_ids:
        raise ValueError("重新读取候选记录时原样本发生变化，请核对扩样登记")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--per-work", type=int, required=True)
    parser.add_argument("--deep-recheck", action="store_true")
    args = parser.parse_args()
    load_env()
    expand(args.source, args.target, args.per_work, args.deep_recheck)
