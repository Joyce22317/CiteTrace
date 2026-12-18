from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from .config import effective, load_env, models, read_config, validate_scholar
from .controller import Controller
from .net import Unavailable
from .report import check_report, write_report
from .state import State, atomic_write, now, stable_id


def new_run(config, directory=None):
    config = effective(config)
    validate_scholar(config["scholar"])
    name = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8]
    root = Path(directory) if directory else Path("runs") / name
    if (root / "effective-config.json").exists():
        raise ValueError("该目录已有运行，请使用 resume")
    state = State(root)
    state.emit("effective-config.json", config)
    return state, config


def open_run(directory):
    root = Path(directory)
    if not root.exists() or not (root / "state.sqlite3").exists():
        raise ValueError("运行目录不存在")
    return State(root), effective(read_config(root / "effective-config.json"))


def perform(state, config, catalog_only):
    model_set = models(config)
    controller = Controller(state, config, model_set)
    record = {role: model.public() for role, model in model_set.items()}
    state.emit("models.json", record)
    state.event("run", "run_started", catalog_only=catalog_only, model_settings=record)
    try:
        result = controller.run(catalog_only)
    except Unavailable as exc:
        state.event("catalog", "catalog_blocked", reason=str(exc))
        state.emit("events.json", state.records("event"))
        state.emit("actions.json", state.records("action"))
        state.emit("identity-resolution.json", state.get("catalog", "resolution"))
        raise
    if not catalog_only:
        if not (state.root / "original" / "report.html").exists():
            first = True
        else:
            first = False
        write_report(state, result, config, controller.fulltext)
        verified = check_report(state, result, config, controller.fulltext)
        state.emit("report-check.json", verified)
        if first:
            archive_original(state)
        print(json.dumps(verified, ensure_ascii=False))
    else:
        print(f"代表作 {len(result['groups'])} 篇，候选配对 {len(result['pairs'])} 项")
    return controller, result


def archive_original(state):
    folder = state.root / "original"
    folder.mkdir(exist_ok=True)
    for item in ("report.html", "evidence.json", "coverage.json", "events.json", "actions.json",
                 "verdicts.json", "failures.json", "revisions.json", "report-check.json",
                 "effective-config.json", "catalog.json", "models.json", "prompts.json",
                 "summary.json", "quotes.json", "link-check.json"):
        content = (state.root / item).read_bytes()
        atomic_write(folder / item, content)
    snapshots = folder / "snapshots"
    snapshots.mkdir(exist_ok=True)
    for source in (state.root / "snapshots").iterdir():
        target = snapshots / source.name
        if not target.exists():
            try:
                os.link(source, target)
            except OSError:
                shutil.copy2(source, target)


def bundle_batch(destination, results):
    """Combine the verified per-scholar reports with their relative paths intact."""
    destination.mkdir(parents=True, exist_ok=True)
    archive_path = destination / "学术影响力调查报告.zip"
    temporary = destination / f".{uuid4().hex}.zip.tmp"
    try:
        with ZipFile(temporary, "w", ZIP_DEFLATED) as archive:
            for folder, root in results:
                with ZipFile(root / "report.zip") as individual:
                    for name in individual.namelist():
                        archive.write(root / name, f"{folder}/{name}")
        temporary.replace(archive_path)
    finally:
        temporary.unlink(missing_ok=True)
    return archive_path


def revise(state, config, args):
    controller = Controller(state, config, models(config))
    result = state.get("catalog", "result")
    task = state.get("task", args.task)
    if not task or not result:
        raise ValueError("找不到待修订任务")
    pair = next(p for p in result["pairs"] if p["id"] == task["pair_id"])
    revision = {"at": now(), "author": args.author, "reason": args.reason, "url": args.url,
                "task": args.task, "prior_approval": task.get("approved"), "slot": args.slot}
    id_ = stable_id("R", revision)
    state.put("revision", id_, revision | {"status": "pending"})
    working = json.loads(json.dumps(task))
    if working["role"] == "body":
        working["options"].append(args.url)
        loaded = controller.dispatch(pair, working, "fetch_fulltext", {"index": len(working["options"])-1},
                                     args.reason, id_, manual=True)
        if not loaded.get("version"):
            working["failure"] = loaded.get("error")
        else:
            controller.dispatch(pair, working, "locate_citation", {"version": loaded["version"]},
                                args.reason, id_, manual=True)
    else:
        if not args.slot or not 1 <= args.slot <= len(pair["citing"]["authors"]):
            raise ValueError("身份修订需要有效的 --slot")
        new_evidence = controller.identity.read_official(pair, args.slot, args.url, args.task)
        if not new_evidence:
            state.put("revision", id_, revision | {"status": "no_new_evidence"})
            raise ValueError("所提交的官方来源未定位到署名者的头衔片段")
        for e in new_evidence:
            controller.store(working, e)
    working.update(status="needs_more", step_limit=working["steps"]+config["max_steps"], failure=None, approved=None)
    working["issues"].append(f"人工补充来源 {id_}，理由 {args.reason}，只重新验收当前任务")
    controller.persist(working)
    controller.run(only=args.task)
    current = state.get("task", args.task)
    state.put("revision", id_, revision | {"status": current["status"], "new_approval": current.get("approved")})
    write_report(state, result, config, controller.fulltext, id_+".html", id_+"-evidence.json")
    stats = check_report(state, result, config, controller.fulltext, id_+".html", id_+"-evidence.json")
    state.emit(id_+"-check.json", stats)
    print(id_, json.dumps(stats, ensure_ascii=False))


def recertify(state, config, args):
    controller = Controller(state, config, models(config))
    result = state.get("catalog", "result")
    changes = []
    for claim_id in args.claim:
        claim = state.get("claim", claim_id)
        if not claim:
            raise ValueError(f"未知主张 {claim_id}")
        task = state.get("task", claim["task_id"])
        previous = state.get("verdict", task.get("approved"))
        if not previous or previous["claim_id"] != claim_id:
            raise ValueError(f"主张 {claim_id} 不是当前已发布版本")
        pair = next(p for p in result["pairs"] if p["id"] == task["pair_id"])
        args_for_review = {k: previous[k] for k in ("ids", "text", "use", "evaluation")}
        # A human flag describes a gap. Both publication labels and wording are decided by the verifier.
        task["review_instruction"] = args.reason
        task["approved"] = None
        controller.review(pair, task, args_for_review)
        controller.persist(task)
        changes.append({"prior_claim": claim_id, "prior_verdict": previous["id"], "task": task["id"],
                        "new_verdict": task.get("approved"), "outcome": task["status"]})
    revision = {"at": now(), "author": args.author, "reason": args.reason, "changes": changes}
    id_ = stable_id("R", revision)
    state.put("revision", id_, revision)
    write_report(state, result, config, controller.fulltext, id_+".html", id_+"-evidence.json")
    stats = check_report(state, result, config, controller.fulltext, id_+".html", id_+"-evidence.json")
    state.emit(id_+"-check.json", stats)
    print(id_, json.dumps(stats, ensure_ascii=False))


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    load_env()
    cli = argparse.ArgumentParser(description="学者引用调研与证据回查")
    commands = cli.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--config")
    run.add_argument("--name")
    run.add_argument("--alias", action="append", default=[])
    run.add_argument("--affiliation")
    run.add_argument("--homepage")
    run.add_argument("--openalex-id")
    run.add_argument("--s2-id")
    run.add_argument("--orcid")
    run.add_argument("--research-term", action="append", default=[])
    run.add_argument("--focus", help="可选的正文取证重点，独立于身份消歧与论文过滤")
    run.add_argument("--source", choices=["openalex", "semantic_scholar"])
    run.add_argument("--output")
    run.add_argument("--catalog-only", action="store_true")
    batch = commands.add_parser("batch")
    batch.add_argument("configs", nargs="+")
    batch.add_argument("--catalog-only", action="store_true")
    batch.add_argument("--output", help="批次输出目录，完成后生成多学者报告 ZIP")
    for name in ("resume", "report", "check", "replay", "revise", "recertify"):
        child = commands.add_parser(name)
        child.add_argument("run_dir", nargs="?")
        child.add_argument("--run-id")
        if name == "resume":
            child.add_argument("--catalog-only", action="store_true")
        if name in {"replay", "revise"}:
            child.add_argument("--task", required=name == "revise")
        if name == "check":
            child.add_argument("--revision")
            child.add_argument("--historical", action="store_true")
        if name == "revise":
            child.add_argument("--url", required=True)
            child.add_argument("--slot", type=int)
        if name == "recertify":
            child.add_argument("--claim", action="append", required=True)
        if name in {"revise", "recertify"}:
            child.add_argument("--author", required=True)
            child.add_argument("--reason", required=True)
    args = cli.parse_args()
    try:
        if args.command in {"run", "batch"}:
            if args.command == "batch":
                names = [Path(p).stem.removeprefix("sjtu_") for p in args.configs]
                if len(set(names)) != len(names):
                    raise ValueError("批次配置文件名称重复")
                batch_root = Path(args.output) if args.output else Path("runs") / ("batch-" + datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8])
                configurations = [read_config(p) for p in args.configs]
                subjects = {person[k] for cfg in configurations for person in [cfg["scholar"]]
                            for k in ("openalex_id", "s2_id", "orcid") if person.get(k)}
                for cfg in configurations:
                    cfg["identity_exclude_author_ids"] = sorted(subjects | set(cfg.get("identity_exclude_author_ids", [])))
                jobs = [(cfg, batch_root / name) for name, cfg in zip(names, configurations)]
            else:
                config = read_config(args.config) if args.config else {}
                person = config.get("scholar", {})
                person.update({k: v for k, v in {"name": args.name, "affiliation": args.affiliation,
                                                "homepage": args.homepage, "openalex_id": args.openalex_id,
                                                "s2_id": args.s2_id, "orcid": args.orcid, "aliases": args.alias,
                                                "research_terms": args.research_term}.items() if v})
                config["scholar"] = person
                if args.focus is not None:
                    config["focus"] = args.focus
                if args.source:
                    config["source"] = args.source
                elif args.openalex_id:
                    config["source"] = "openalex"
                elif args.s2_id:
                    config["source"] = "semantic_scholar"
                jobs = [(config, args.output)]
            failure = False
            completed = []
            for config, output in jobs:
                state, config = new_run(config, output)
                print(state.root.resolve(), flush=True)
                try:
                    perform(state, config, args.catalog_only)
                    if not args.catalog_only:
                        completed.append((state.root.name, state.root))
                except Unavailable as exc:
                    print(str(exc), file=sys.stderr)
                    failure = True
            if args.command == "batch" and not failure and not args.catalog_only:
                print(bundle_batch(batch_root, completed).resolve())
            return int(failure)
        directory = args.run_dir or (str(Path("runs") / args.run_id) if args.run_id else None)
        if not directory:
            cli.error("请指定运行目录或 --run-id")
        state, config = open_run(directory)
        if args.command == "resume":
            perform(state, config, args.catalog_only)
        elif args.command == "report":
            result = state.get("catalog", "result")
            if not result:
                raise ValueError("运行目录尚无候选和证据记录")
            controller = Controller(state, config, {})
            write_report(state, result, config, controller.fulltext)
            verified = check_report(state, result, config, controller.fulltext)
            state.emit("report-check.json", verified)
            print(state.root / "report.zip")
            print(json.dumps(verified, ensure_ascii=False))
        elif args.command == "replay":
            for row in state.records("event"):
                if not args.task or row["task"] == args.task:
                    print(json.dumps(row, ensure_ascii=False))
        elif args.command == "check":
            result = state.get("catalog", "result")
            controller = Controller(state, config, {})
            name = args.revision or "report"
            evidence = args.revision + "-evidence" if args.revision else "evidence"
            print(json.dumps(check_report(state, result, config, controller.fulltext, name+".html",
                                          evidence+".json", historical=args.historical), ensure_ascii=False))
        elif args.command == "revise":
            revise(state, config, args)
        else:
            recertify(state, config, args)
    except (OSError, Unavailable, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
