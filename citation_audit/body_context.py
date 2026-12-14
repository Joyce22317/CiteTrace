"""Rebuild body working memory from persisted facts, including pre-upgrade tasks."""
from collections import defaultdict
import re

from .fulltext import ASSESSMENT
from .state import stable_id


def retryable(name, attempts):
    return bool(name == "fetch_fulltext" and len(attempts) == 1 and re.search(
        r"ConnectionError|Timeout|HTTP (?:408|429|5\d\d)|下载时限", attempts[0].get("error", "")))


def location(e):
    return (e["version"]["id"], e["page"], e["offset"])


def evidence_window(task, evidence, limit=12):
    # One excerpt per anchor. A wider read supersedes a narrower one.
    latest = {}
    for e in evidence:
        key = location(e)
        if key not in latest or (latest[key]["scope"] != "page" and e["scope"] != "anchor"):
            latest[key] = e
    shown = set(task.get("shown_ids", []))
    terms = set(re.findall(r"[a-z]{4,}|[一-鿿]{2,4}", task.get("review_gap", "").lower()))

    pinned = set(task.get("draft", {}).get("ids", []))

    def score(e):
        text = e.get("context", "").lower()
        return (e["id"] in pinned, sum(word in text for word in terms), e["scope"] != "anchor",
                e.get("named_reference", False), not e.get("grouped", False),
                bool(ASSESSMENT.search(text)))

    ranked = sorted(latest.values(), key=score, reverse=True)
    # Keep salient past context, always reserve room for unseen positions.
    window = ranked[:limit // 2]
    remaining = ranked[limit // 2:]
    window.extend(sorted(remaining, key=lambda e: e["id"] in shown)[:limit-len(window)])
    pending = [e for e in remaining if e["id"] not in shown and e not in window]
    return window, {"locations": len(ranked), "remaining": len(pending),
                    "next_ids": [e["id"] for e in pending[:limit]]}


def body_plan(task, evidence):
    attempts = defaultdict(list)
    for row in task["history"]:
        attempts[row["signature"]].append(row)
    available, memory, retries = [], [], []

    def consider(name, args, resource=None):
        sig = stable_id("tool", [task["id"], name, args, resource])
        history = attempts.get(sig, [])
        action = {"action": name, "args": args}
        if history:
            last = history[-1]
            result = {k: last[k] for k in ("version", "locations_found", "new_count", "gap", "error") if k in last}
            memory.append(action | {"attempts": len(history), "result": result})
            if retryable(name, history):
                retries.append(action)
        else:
            available.append(action)

    for version in task["versions"]:
        consider("locate_citation", {"version": version})
    for i, url in enumerate(task["options"]):
        consider("fetch_fulltext", {"index": i}, url)
    consider("find_open_version", {})
    available.extend(retries)
    for action in span_actions(evidence):
        consider(action["action"], action["args"])
    if evidence:
        available.append({"action": "submit"})
    available.append({"action": "stop"})
    return memory, available


def span_actions(window):
    actions = []
    for e in window:
        for scope in ("near", "page"):
            if e["scope"] == "page" or e["scope"] == scope:
                continue
            actions.append({"action": "read_span", "args": {"id": e["id"], "scope": scope}})
    return actions
