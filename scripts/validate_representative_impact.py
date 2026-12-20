"""Replay the full 2026-12-18 experiment's representative selection only."""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from citation_audit.net import Network
from citation_audit.representative import DIMENSIONS, SCALE, ReviewedEvidence, impact_settings, rank_representatives
from citation_audit.state import State

EXPERIMENT = ROOT / "docs" / "experiments" / "2026-12-18"


def read(name):
    return json.loads((EXPERIMENT / name).read_text(encoding="utf-8"))


def validate(net, weights=None):
    settings = impact_settings({"discover_paper_links": False, **({"weights_bp": weights} if weights else {})})
    candidates = read("representative-impact-candidates.json")
    evidence = read("representative-impact-reviewed.json")
    plan = read("plan.json")
    results = {}
    for name, batches in zip(("王瑞", "陈露", "俞凯"), plan):
        old_ids = {pair["t"] for batch in batches for pair in batch}
        assert len(old_ids) == 12
        works = candidates[name]["candidates"]
        expected_order = [w["id"] for w in sorted(works, key=lambda w: (-w["cited"], w["id"]))[:12]]
        assert set(expected_order) == old_ids
        candidates_ranked = copy.deepcopy(works)
        picked = rank_representatives(candidates_ranked, 12, settings, ReviewedEvidence(net, settings, evidence),
                                      citation_query_time="2026-12-12/13 historical OpenAlex snapshot")
        actual_ids = {work["id"] for work in picked}

        # Compare the old set with the worst possible assignment of evidence tiers.
        def adversarial(work):
            return {key: {"tier": int(work["id"] not in old_ids), "status": "stress test", "evidence": []}
                    for key in DIMENSIONS}

        worst = rank_representatives(copy.deepcopy(works), 12, settings, adversarial)
        worst_ids = {work["id"] for work in worst}
        lowest = min(work["cited"] + 1 for work in works if work["id"] in old_ids)
        highest = max(work["cited"] + 1 for work in works if work["id"] not in old_ids)
        cap = 2 * sum(settings["weights_bp"].values())
        actual_low = min(w["representative_impact"]["score_scaled"] for w in candidates_ranked if w["id"] in old_ids)
        actual_high = max(w["representative_impact"]["score_scaled"] for w in candidates_ranked if w["id"] not in old_ids)
        results[name] = {
            "scanned": candidates[name]["scanned"], "eligible": len(works),
            "expected_ids": sorted(old_ids), "selected_ids": [w["id"] for w in picked],
            "same_order": [w["id"] for w in picked] == expected_order,
            "same_members": actual_ids == old_ids, "same_under_worst_case": worst_ids == old_ids,
            "missing": sorted(old_ids - actual_ids), "added": sorted(actual_ids - old_ids),
            "worst_margin": (lowest * SCALE - highest * (SCALE + cap)) / SCALE,
            "actual_margin": (actual_low - actual_high) / SCALE,
            "with_positive_evidence": sum(w["representative_impact"]["bonus_percent"] > 0 for w in picked),
            "candidates": sorted(candidates_ranked, key=lambda w: w["representative_impact"]["final_rank"]),
        }
    return {"settings": settings, "scholars": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--weights-bp", nargs=3, type=int, metavar=("GITHUB", "HUGGINGFACE", "AWARD"))
    parser.add_argument("--require-order", action="store_true", help="require the historical ordering as well as membership")
    args = parser.parse_args()
    state = State(args.output)
    net = Network(state, {"network_budget": 100, "timeout": 12})
    weights = dict(zip(DIMENSIONS, args.weights_bp)) if args.weights_bp else None
    result = validate(net, weights)
    filename = f'weight-sweep-{"-".join(map(str, args.weights_bp))}.json' if weights else "representative-impact-result.json"
    state.emit(filename, result)
    state.emit("actions.json", state.records("action"))
    for name, row in result["scholars"].items():
        print(f'{name}: {len(row["expected_ids"])} 篇，历史名单一致={row["same_members"]}，'
              f'顺序一致={row["same_order"]}，'
              f'极端加分仍一致={row["same_under_worst_case"]}，'
              f'实测分差={row["actual_margin"]:.3f}，极端分差={row["worst_margin"]:.3f}，'
              f'有实际加分={row["with_positive_evidence"]} 篇')
    if not all(row["same_members"] and (row["same_order"] or not args.require_order)
               for row in result["scholars"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
