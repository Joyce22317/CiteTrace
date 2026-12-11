"""Count OpenAlex incoming edges for previously selected works."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.catalog import duplicate_keys, later, normalize_work
from citation_audit.config import load_env
from citation_audit.net import Network, Unavailable
from citation_audit.state import State


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", nargs="+")
    parser.add_argument("--output", required=True)
    parser.add_argument("--deduplicate", action="store_true")
    args = parser.parse_args()
    load_env()
    state = State(args.output)
    net = Network(state, {"network_budget": 80, "timeout": 30})
    rows = []
    for directory in map(Path, args.runs):
        catalog = json.loads((directory / "catalog.json").read_text(encoding="utf8"))
        config = json.loads((directory / "effective-config.json").read_text(encoding="utf8"))
        for group in catalog["groups"]:
            target = group["representative"]
            if target["source"] != "openalex":
                raise ValueError("This census supports OpenAlex work IDs")
            first, last = config["citation_years"]
            first = max(first, target["year"])
            id_ = target["id"].split("/")[-1]
            row = {"run": directory.name, "target_id": id_, "target": target["title"],
                   "publication_years": [first, last]}
            try:
                common = {"filter": f"cites:{id_},publication_year:{first}-{last}"}
                endpoint = "https://api.openalex.org/works"
                data = net.json(endpoint, "census", params=common | {"per_page": 1, "select": "id"})
                row["direct_graph_records"] = data["meta"]["count"]
                if args.deduplicate:
                    fetched = {}
                    for i in range(1, (row["direct_graph_records"] + 99) // 100 + 1):
                        batch = net.json(endpoint, "census", params=common | {
                            "per_page": 100, "page": i, "sort": "cited_by_count:desc",
                            "select": "id,ids,title,doi,publication_year,publication_date,authorships,locations,referenced_works",
                        })
                        fetched.update({w["id"]:normalize_work(w,"openalex") for w in batch["results"]})
                    if len(fetched) != row["direct_graph_records"]:
                        row["count_changed_or_incomplete"] = True
                    groups = []
                    for work in fetched.values():
                        keys = duplicate_keys(work)
                        if not later(work, target) or target["id"] not in work["outgoing"] or keys & duplicate_keys(target):
                            continue
                        matched = [g for g in groups if g & keys]
                        for group in matched:
                            keys.update(group)
                        groups = [g for g in groups if g not in matched] + [keys]
                    row.update(fetched_distinct_ids=len(fetched), deduplicated_eligible=len(groups))
            except Unavailable as exc:
                row["error"] = str(exc)
            rows.append(row)
    state.emit("candidate-census.json", {"works": rows, "total_edges": sum(r.get("direct_graph_records", 0) for r in rows),
                                        "scope": "OpenAlex 日期年份窗口内的入边记录，未做跨版本、同年日期或全文筛选"})
    state.emit("actions.json", state.records("action"))


if __name__ == "__main__":
    main()
