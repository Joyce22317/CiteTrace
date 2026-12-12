"""Rerun the exact candidate pairs of prior audits in a new batch directory."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.__main__ import archive_original, new_run, open_run, load_env, models
from citation_audit.controller import Controller
from citation_audit.report import check_report, write_report
from citation_audit.state import json_text


def seed_sources(source, target):
    seen = set()
    for row in reversed(source.records("action")):
        if row["kind"] != "http" or row["status"] != "ok" or row["signature"] in seen:
            continue
        data, result = row["data"], row["result"]
        snapshot = result.get("snapshot", "")
        if data.get("body") is not None or not snapshot.endswith((".pdf", ".html")):
            continue
        try:
            source.read(snapshot)
        except (OSError, ValueError):
            continue
        if not (target.root / snapshot).exists():
            try:
                os.link(source.root / snapshot, target.root / snapshot)
            except OSError:
                shutil.copyfile(source.root / snapshot, target.root / snapshot)
        with target.tx():
            target.db.execute(
                "INSERT INTO action(time,task,kind,signature,status,data,result) VALUES(?,?,?,?,?,?,?)",
                (row["time"], row["task"], "http", row["signature"], "ok",
                 json_text(data | {"snapshot_imported_from": source.root.name}), json_text(result)),
            )
        seen.add(row["signature"])
    return len(seen)


def prepare(source_path, target_path):
    source, config = open_run(source_path)
    result = source.get("catalog", "result")
    if not result or not result["pairs"]:
        raise ValueError(f"{source_path} 缺少候选目录")
    ids = {pair["id"] for pair in result["pairs"]}
    if (target_path / "effective-config.json").exists():
        target, config = open_run(target_path)
        saved = target.get("catalog", "result")
        if not saved or {pair["id"] for pair in saved["pairs"]} != ids:
            raise ValueError(f"{target_path} 的候选集与原运行不一致")
        return target, config
    count = len(ids)
    config.update(max_steps=17, identity_candidates=10, identity_min_authors=10, concurrency=4,
                  model_budget=max(300, count * 38), verifier_reserve=max(30, count * 6),
                  tool_budget=max(200, count * 35), network_budget=max(300, count * 85), timeout=15)
    for layer in config.setdefault("models", {"default": {"provider": "deepseek"}}).values():
        layer.update(max_tokens=1800, rpm=7, tpm=180000, concurrency=2)
    config.setdefault("routing", {}).update(max_tokens=6144)
    target, config = new_run(config, str(target_path))
    target.put("catalog", "result", result)
    imported = seed_sources(source, target)
    target.emit("fixed-sample.json", {"source_run": source.root.name, "pairs": count,
                                      "imported_source_requests": imported})
    target.event("run", "fixed_sample_seeded", source=source.root.name,
                 pairs=count, imported_source_requests=imported)
    return target, config


def complete(controller):
    state, config = controller.state, controller.config
    result = controller.run()
    for task in state.all("task").values():
        if task["status"] == "stopped" and task.get("retryable"):
            task["step_limit"] = max(task["step_limit"], task["steps"] + 4)
            state.put("task", task["id"], task)
            state.event(task["id"], "recheck_requested", reason="重试可恢复的模型调用错误")
            pair = next(p for p in result["pairs"] if p["id"] == task["pair_id"])
            controller.loop(pair, task)
    write_report(state, result, config, controller.fulltext)
    verified = check_report(state, result, config, controller.fulltext)
    state.emit("report-check.json", verified)
    if not (state.root / "original" / "report.html").exists():
        archive_original(state)
    print(state.root, json_text(verified), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix")
    parser.add_argument("sources", nargs="+", type=Path)
    args = parser.parse_args()
    load_env()
    controllers = []
    semaphores = {}
    for i, source in enumerate(args.sources, 1):
        state, config = prepare(source, Path("runs") / f"{args.prefix}-{i}")
        if (state.root / "report-check.json").exists():
            result = state.get("catalog", "result")
            check_report(state, result, config, Controller(state, config, {}).fulltext)
            continue
        model_set = models(config)
        if not {"body", "identity", "verifier"} <= model_set.keys() or not model_set["body"].key:
            raise ValueError("缺少可用模型配置")
        controller = Controller(state, config, model_set)
        state.emit("models.json", {role: model.public() for role, model in model_set.items()})
        for role, quota in controller.llm.quotas.items():
            controller.llm.semaphores[role] = semaphores.setdefault(quota.scope, controller.llm.semaphores[role])
        controllers.append(controller)
        print(f"开始 {state.root}", flush=True)
    with ThreadPoolExecutor(max_workers=max(1, len(controllers))) as pool:
        list(pool.map(complete, controllers))


if __name__ == "__main__":
    main()
