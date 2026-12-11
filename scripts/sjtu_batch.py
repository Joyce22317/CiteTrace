"""Wait for reusable checkpoints, expand the sample and publish a verified summary."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import time


def execute(*args):
    subprocess.run([sys.executable, *map(str,args)], check=True)


def ready(source, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        expansion = source / "expansion.json"
        checked = source / "report-check.json"
        if expansion.is_file() and checked.is_file():
            if "admitted_pairs" in json.loads(expansion.read_text(encoding="utf8")):
                return
        time.sleep(20)
    raise SystemExit(f"等待源检查点超时：{source}")


def main():
    cmd = argparse.ArgumentParser()
    cmd.add_argument("sources", nargs="+", type=Path)
    cmd.add_argument("--per-work", type=int, default=20)
    cmd.add_argument("--tag", required=True)
    cmd.add_argument("--output", required=True, type=Path)
    cmd.add_argument("--supplement", action="append", default=[], type=Path)
    cmd.add_argument("--positive-target", type=int, default=0)
    cmd.add_argument("--max-per-work", type=int)
    cmd.add_argument("--deep-recheck", action="store_true")
    args = cmd.parse_args()
    maximum = args.max_per_work or args.per_work
    if not 0 < args.per_work <= maximum or args.positive_target < 0:
        cmd.error("核查上限或正向目标无效")
    rounds = list(range(args.per_work, maximum + 1, 10))
    if rounds[-1] != maximum:
        rounds.append(maximum)
    def run(item):
        source, target, limit = item
        print(f"等待 {source}，完成后扩样至每篇代表作 {limit} 篇",flush=True)
        if target.exists():
            if not (target / "report-check.json").exists():
                execute("-m","citation_audit","resume",target)
            trace = target / "expansion.json"
            if not trace.is_file():
                raise ValueError(f"扩样目录缺少来源记录：{target}")
            prior = json.loads(trace.read_text(encoding="utf8"))
            if "admitted_pairs" not in prior:
                catalog = json.loads((target/"catalog.json").read_text(encoding="utf8"))
                prior["admitted_pairs"] = len(catalog["pairs"])
                trace.write_text(json.dumps(prior,ensure_ascii=False,indent=2),encoding="utf8")
        else:
            ready(source, 3600)
            extra_args = ["--deep-recheck"] if args.deep_recheck else []
            execute("scripts/expand_sample.py",source,target,"--per-work",limit,*extra_args)
        execute("-m","citation_audit","check",target)
        print(f"已验收 {target}",flush=True)
    extra = [z for path in args.supplement for z in ("--supplement",path)]
    sources = args.sources
    for limit in rounds:
        stage = args.tag if limit == args.per_work else f"{args.tag}-n{limit}"
        targets = [Path("runs") / f"{stage}-{i+1}" for i in range(len(sources))]
        with ThreadPoolExecutor(max_workers=len(targets)) as pool:
            list(pool.map(run,((source,target,limit) for source,target in zip(sources,targets))))
        stats = [json.loads((target/"coverage.json").read_text(encoding="utf8")) for target in targets]
        positive = sum(row["positive"] for data in stats for row in data["by_work"])
        status = {"per_work":limit,"positive_pairs":positive,"target":args.positive_target,
                  "max_per_work":maximum,"runs":[str(p) for p in targets],
                  "target_reached":positive >= args.positive_target}
        Path("runs",args.tag+"-goal.json").write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding="utf8")
        interim = args.output.with_name(f"{args.output.stem}-n{limit}{args.output.suffix}")
        execute("scripts/sjtu_summary.py",*targets,"--output",interim,*extra)
        if positive >= args.positive_target or limit == maximum:
            break
        sources = targets
    execute("scripts/sjtu_summary.py",*targets,"--output",args.output,*extra)
    print(f"已生成 {args.output.resolve()}",flush=True)


if __name__ == "__main__":
    main()
