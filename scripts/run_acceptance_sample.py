"""Build and run a stratified body-only benchmark using documented positive controls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.__main__ import load_env, models, new_run, open_run
from citation_audit.controller import Controller
from citation_audit.report import check_report, write_report
from citation_audit.state import stable_id
from scripts.rerun_fixed_sample import seed_sources


def directed_pair(control, result):
    target = next(g["representative"] for g in result["groups"]
                  if g["representative"]["title"].startswith(control["target_prefix"]))
    source = control["source"]
    versions = list(dict.fromkeys([control.get("pdf", source.split("#")[0]), source.split("#")[0]]))
    work = {"id": source.split("#")[0], "title": control["title"], "year": control["year"], "date": None,
            "authors": [{"name": n, "affiliations": []} for n in control["authors"]],
            "source_url": source, "versions": versions, "arxiv": control.get("arxiv"),
            "doi": control.get("doi", "")}
    return {"id": stable_id("P", [target["id"], work["id"]]), "target": target, "citing": work,
            "acceptance_control": {k: control[k] for k in ("kind", "source", "expected", "reason")}}


def build(source, root, controls, chosen, reasoner_only=False):
    prior, cfg = open_run(source)
    catalog = prior.get("catalog", "result")
    directed = [directed_pair(control, catalog) for control in controls]
    selected = []
    for group in catalog["groups"]:
        target = group["representative"]["id"]
        rows = [p for p in directed if p["target"]["id"] == target]
        for pair in rows:
            chosen.add(pair["citing"]["title"].casefold())
        for pair in catalog["pairs"]:
            title = pair["citing"]["title"].casefold()
            if len(rows) < 10 and pair["target"]["id"] == target and title not in chosen:
                rows.append(pair)
                chosen.add(title)
        if len(rows) != 10:
            raise ValueError("代表作的可用验收样本不足 10 篇")
        group.update(retrieved=len(rows), relation="按原候选次序取样，定向案例单列",
                     candidates=[{"status": "纳入", "work": p["citing"]} for p in rows])
        selected.extend(rows)
    cfg.update(candidates_per_work=10, body_max_steps=24, concurrency=3)
    if reasoner_only:
        cfg["acceptance_reasoner_only"] = True
    catalog.update(pairs=selected, acceptance_sample={"directed": len(directed)})
    if (root / "effective-config.json").exists():
        state, cfg = open_run(root)
        if state.get("catalog", "result") != catalog:
            raise ValueError("续跑样本与已登记的验收名单不一致")
        return state, cfg, catalog
    state, cfg = new_run(cfg, str(root))
    state.put("catalog", "result", catalog)
    state.emit("catalog.json", catalog)
    state.emit("sample-design.json", [
        {"pair": p["id"], "citing_title": p["citing"]["title"], "target": p["target"]["title"],
         "selection": "定向选入" if "acceptance_control" in p else "按原候选顺序",
         "control": p.get("acceptance_control")} for p in selected
    ])
    seed_sources(prior, state)
    return state, cfg, catalog


def run_group(controller, catalog, refresh_controls=False):
    state, cfg = controller.state, controller.config
    state.recover()
    jobs = []
    for pair in catalog["pairs"]:
        id_ = stable_id("T", [pair["id"], "body"])
        task = state.get("task", id_) or {
            "id": id_, "pair_id": pair["id"], "role": "body", "status": "pending", "issues": [],
            "steps": 0, "versions": {}, "evidence_ids": [], "attempted_slots": [], "history": [],
            "options": list(pair["citing"]["versions"]), "step_limit": cfg["body_max_steps"],
            "initialized": False, "failure": None}
        if refresh_controls and pair.get("acceptance_control"):
            state.event(id_, "acceptance_control_recheck", previous_verdict=task.get("approved"))
            task.update(status="pending", approved=None, evidence_ids=[], failure=None,
                        retryable=False, step_limit=task["steps"] + cfg["body_max_steps"])
            if task["versions"]:
                for version in task["versions"]:
                    controller.dispatch(pair, task, "locate_citation", {"version": version},
                                        "使用当前定位规则复查已有全文", "验收复测", manual=True)
            else:
                task["initialized"] = False
                task["history"] = [item for item in task["history"] if not item.get("error")]
        state.put("task", id_, task)
        jobs.append((pair, task))
    with ThreadPoolExecutor(max_workers=cfg["concurrency"]) as pool:
        list(pool.map(lambda job: controller.loop(*job), jobs))
    write_report(state, catalog, cfg, controller.fulltext)
    checked = check_report(state, catalog, cfg, controller.fulltext)
    state.emit("report-check.json", checked)
    print(state.root, checked, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix")
    parser.add_argument("sources", nargs=3, type=Path)
    parser.add_argument("--controls", type=Path, default=Path("configs/acceptance_controls.json"))
    parser.add_argument("--refresh-controls", action="store_true")
    parser.add_argument("--reasoner-only", action="store_true",
                        help="使用已配置的推理模型执行正文取证和验收")
    parser.add_argument("--match-sample-prefix",
                        help="校验三组配对与指定验收集完全相同")
    args = parser.parse_args()
    load_env()
    controls = json.loads(args.controls.read_bytes())
    # Reserve directed titles globally, even if present in an earlier group's ordinary candidates.
    chosen = {c["title"].casefold() for c in controls}
    queues, semaphores = [], {}
    for i, source in enumerate(args.sources, 1):
        root = Path("runs") / f"{args.prefix}-{i}"
        state, cfg, catalog = build(source, root, [c for c in controls if c["group"] == i], chosen,
                                    reasoner_only=args.reasoner_only)
        if args.match_sample_prefix:
            baseline, _ = open_run(Path("runs") / f"{args.match_sample_prefix}-{i}")
            if baseline.get("catalog", "result")["pairs"] != catalog["pairs"]:
                raise ValueError("Reasoner 对照必须使用相同的配对及顺序")
        model_set = models(cfg)
        if cfg.get("acceptance_reasoner_only"):
            if not {"body_reasoner", "verifier_reasoner"} <= model_set.keys():
                raise ValueError("请配置推理模型后运行 Reasoner 对照")
            for role in ("body", "verifier"):
                model_set[role] = model_set[f"{role}_reasoner"]
        state.emit("models.json", {k: model.public() for k, model in model_set.items()})
        paused = root / "paused.json"
        if paused.is_file():
            paused.unlink()
        controller = Controller(state, cfg, model_set)
        for role, quota in controller.llm.quotas.items():
            controller.llm.semaphores[role] = semaphores.setdefault(quota.scope, controller.llm.semaphores[role])
        queues.append((controller, catalog))
        print(root, len(catalog["pairs"]), catalog["acceptance_sample"]["directed"], flush=True)
    assert sum(len(catalog["pairs"]) for _, catalog in queues) == 60
    with ThreadPoolExecutor(max_workers=len(queues)) as pool:
        list(pool.map(lambda job: run_group(*job, refresh_controls=args.refresh_controls), queues))


if __name__ == "__main__":
    main()
