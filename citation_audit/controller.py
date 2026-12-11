from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy

from .catalog import Catalog
from .fulltext import Fulltext, clean, locate
from .identity import IdentityTools
from .llm import LLM
from .net import Network, Unavailable
from .prompts import BODY, IDENTITY, VERIFY
from .state import stable_id
from .verify import check_evidence, fields, ids, string, validate_types, verdict_parser

PARAMS = {
    "fetch_fulltext": ["index"], "locate_citation": ["version"], "read_span": ["id", "scope"],
    "find_open_version": [], "lookup_official": ["slot"], "resolve_author": ["slot"], "stop": [],
}
TOOLS = {"body": {"fetch_fulltext", "locate_citation", "read_span", "find_open_version"},
         "identity": {"lookup_official", "resolve_author"}}


def decision_parser(role):
    def validate(value):
        fields(value, ["action", "args", "reason", "trigger"])
        string(value["reason"], 1, 650)
        string(value["trigger"], 0, 200)
        args, name = value["args"], value["action"]
        if not isinstance(args, dict) or name not in TOOLS[role] | {"stop", "submit"}:
            raise ValueError("未知动作或参数")
        if name == "submit":
            keys = ["ids", "text"] + (["use", "evaluation"] if role == "body" else [])
            fields(args, keys)
            ids(args["ids"])
            string(args["text"], 1, 650)
            if role == "body":
                validate_types(args)
        else:
            fields(args, PARAMS[name])
            for key, item in args.items():
                if key in {"index", "slot"}:
                    if type(item) is not int or item < int(key == "slot"):
                        raise ValueError("索引格式无效")
                else:
                    string(item, 1, 100)
            if name == "read_span" and args["scope"] not in {"near", "page"}:
                raise ValueError("超出支持的扩读范围")
        return value
    return validate


class Controller:
    def __init__(self, state, config, models):
        self.state, self.config = state, config
        self.net = Network(state, config)
        self.catalog = Catalog(self.net, state, config)
        self.fulltext = Fulltext(state, self.net)
        self.identity = IdentityTools(self.net, state, config)
        self.llm = LLM(state, models, config)

    def run(self, catalog_only=False, only=None, recheck=False):
        self.state.recover()
        self.state.emit("prompts.json", {"body": BODY, "identity": IDENTITY, "verifier": VERIFY})
        result = self.catalog.build()
        self.state.emit("catalog.json", result)
        if catalog_only:
            return result
        with ThreadPoolExecutor(self.config["concurrency"]) as pool:
            jobs = {}
            for pair in result["pairs"]:
                for role in ("body", "identity"):
                    task_id = stable_id("T", [pair["id"], role])
                    if only and task_id != only:
                        continue
                    task = self.state.get("task", task_id) or {
                        "id": task_id, "pair_id": pair["id"], "role": role, "status": "pending",
                        "issues": [], "steps": 0, "versions": {}, "evidence_ids": [],
                        "attempted_slots": [], "options": pair["citing"]["versions"], "history": [],
                        "step_limit": self.config["max_steps"], "failure": None, "initialized": False,
                    }
                    if recheck and task["status"] == "stopped":
                        task.update(status="pending", step_limit=task["steps"]+self.config["max_steps"],
                                    initialized=bool(task["versions"]), issues=task["issues"][-3:])
                        task["options"] = list(dict.fromkeys(task["options"] + pair["citing"]["versions"]))
                        self.state.event(task_id, "recheck_requested", limit=task["step_limit"])
                    self.state.put("task", task_id, task)
                    jobs[pool.submit(self.loop, pair, task)] = task_id
            for job in as_completed(jobs):
                job.result()
        return result

    def persist(self, task):
        self.state.put("task", task["id"], task)

    def store(self, task, evidence):
        id_ = evidence["id"]
        self.state.put("evidence", id_, evidence)
        if id_ not in task["evidence_ids"]:
            task["evidence_ids"].append(id_)

    def evidences(self, task):
        return [self.state.get("evidence", x) for x in task["evidence_ids"]
                if self.state.get("evidence", x) is not None]

    def verify_done(self, task, pair):
        verdict = self.state.get("verdict", task.get("approved"))
        if not verdict:
            return False
        for id_ in verdict["ids"]:
            e = self.state.get("evidence", id_)
            if not e or check_evidence(self.state, self.config, self.fulltext, pair, task["role"], e):
                return False
        return True

    def loop(self, pair, task):
        role, task_id = task["role"], task["id"]
        if task["status"] == "done" and self.verify_done(task, pair):
            return
        if task["status"] == "done":
            self.state.event(task_id, "terminal_invalid", reason="终态证据快照或定位失效")
            task["approved"] = None
            task["initialized"] = False
            task["versions"] = {}
            task["step_limit"] = max(task["step_limit"], task["steps"] + self.config["max_steps"])
            task["issues"].append("已发布来源失效，必须重新取得并重新验收")
        if task["status"] == "stopped" and not task.get("retryable"):
            return
        task["status"] = "running"
        self.persist(task)
        if role == "body" and not task["initialized"]:
            if task["options"]:
                first = self.dispatch(pair, task, "fetch_fulltext", {"index": 0}, "登记来源的首个公开版本", "catalog")
                if first.get("version"):
                    self.dispatch(pair, task, "locate_citation", {"version": first["version"]},
                                  "将参考文献条目映射到正文引文", "initial_version")
            else:
                task["issues"].append("文献登记没有公开全文入口")
                self.state.event(task_id, "initial_gap", reason=task["issues"][-1])
            task["initialized"] = True
            self.persist(task)
        while task["steps"] < task["step_limit"]:
            context = self.context(pair, task)
            if (task["status"] == "needs_more" and not task.get("complex_route_used")
                    and f"{role}_reasoner" in self.llm.models):
                context["routing_reason"] = "验收反馈要求解决证据冲突或归因缺口"
            try:
                choice = self.llm.call(role, task_id, BODY if role == "body" else IDENTITY,
                                       context, decision_parser(role))
            except Unavailable as exc:
                task.update(status="stopped", retryable=True, failure=str(exc))
                self.state.event(task_id, "model_blocked", reason=str(exc))
                self.persist(task)
                return
            self.state.event(task_id, "decision", **choice)
            if context.get("routing_reason"):
                task["complex_route_used"] = True
            name, args = choice["action"], choice["args"]
            if name == "stop" and role == "identity":
                slots = pair["citing"]["authors"]
                checked = set(task["attempted_slots"])
                minimum = min(self.config.get("identity_min_authors", 0), self.config["identity_candidates"], len(slots))
                official_available = bool(self.config.get("official_search") or self.config.get("official_directories"))
                if official_available and len(checked) < minimum and context["steps_remaining"] >= 2:
                    remaining = [(slot, author) for slot, author in enumerate(slots, 1) if slot not in checked]
                    slot, _ = max(remaining, key=lambda item: (bool(item[1].get("orcid")),
                                  bool(item[1].get("affiliations")), item[0] == len(slots), -item[0]))
                    self.state.event(task_id,"stop_followup",slot=slot,reason=choice["reason"])
                    self.dispatch(pair,task,"lookup_official",{"slot":slot},
                                  "仍有预算且存在未核查署名，补查其官方出处","提前停止复核")
                    task["steps"] += 1
                    self.persist(task)
                    continue
            if name == "stop":
                task.update(status="stopped", failure=choice["reason"], retryable=False)
            elif name == "submit":
                self.review(pair, task, args)
            else:
                self.dispatch(pair, task, name, args, choice["reason"], choice["trigger"])
            task["steps"] += 1
            self.persist(task)
            if task["status"] in {"done", "stopped"}:
                return
        task.update(status="stopped", failure="达到单任务补查步数上限", retryable=False)
        self.state.event(task_id, "step_budget_exhausted", reason=task["failure"])
        self.persist(task)

    def context(self, pair, task):
        evidence = self.evidences(task)
        if task["role"] == "body":
            # Prioritize diverse occurrences and recently expanded evidence.
            ranked = sorted(evidence, key=lambda e: (e.get("scope") != "anchor", not e.get("grouped", False),
                                                      e.get("page", 0) > 1), reverse=True)
            evidence = list({e["id"]: e for e in ranked[:8] + evidence[-4:]}.values())
        samples = [{k: e[k] for k in ("id", "quote", "context", "marker", "grouped", "page", "scope",
                                     "author_slot", "title", "source_url") if k in e}
                   for e in evidence[-12:]]
        data = {"pair": pair["id"], "representative": {k: pair["target"][k] for k in ("title", "year", "authors")},
                "citing": pair["citing"]["title"], "steps_remaining": task["step_limit"]-task["steps"],
                "issues": task["issues"][-4:], "evidence": samples, "last_results": task["history"][-4:]}
        if task["role"] == "body":
            data.update(options=task["options"][:18], versions=list(task["versions"]))
        else:
            data.update(authorships=[{"slot": i, **a} for i, a in enumerate(pair["citing"]["authors"], 1)],
                        checked=task["attempted_slots"], max_authors=self.config["identity_candidates"])
        return data

    def dispatch(self, pair, task, name, args, reason, trigger, manual=False):
        task_id = task["id"]
        resource = None
        if name == "fetch_fulltext" and 0 <= args["index"] < len(task["options"]):
            resource = task["options"][args["index"]]
        signature = stable_id("tool", [task_id, name, args, resource])
        done = self.state.cached("tool", signature)
        if done and not manual:
            try:
                for id_ in done.get("evidence_ids", []):
                    self.state.read(self.state.get("evidence", id_)["snapshot"])
                if done.get("version_data"):
                    self.state.read(done["version_data"]["snapshot"])
                    task["versions"][done["version"]] = done["version_data"]
                if done.get("options"):
                    task["options"] = list(dict.fromkeys(task["options"] + done["options"]))
                task["evidence_ids"] = list(dict.fromkeys(task["evidence_ids"] + done.get("evidence_ids", [])))
                if not any(item.get("signature") == signature for item in task["history"]):
                    self.state.event(task_id, "tool_recovered", tool=name, signature=signature)
                    task["history"].append(done | {"tool": name, "signature": signature})
                    self.persist(task)
                    return done
                self.state.event(task_id, "duplicate_tool", tool=name, args=args, trigger=trigger)
                task["issues"].append(f"重复动作 {name} 未产生新证据")
                return {"error": "重复动作"}
            except (OSError, ValueError, TypeError):
                self.state.event(task_id, "tool_cache_invalid", tool=name, args=args)
        if not manual and name != "fetch_fulltext" and any(item.get("signature") == signature for item in task["history"]):
            self.state.event(task_id, "duplicate_tool", tool=name, args=args, trigger=trigger)
            task["issues"].append(f"重复动作 {name} 未产生新证据")
            return {"error": "重复动作"}
        index = self.state.begin(task_id, "tool", signature, {"tool": name, "args": args, "reason": reason, "trigger": trigger},
                                 (("tool",), self.config["tool_budget"]))
        if not index:
            task["issues"].append("工具全局预算耗尽")
            return {"error": task["issues"][-1]}
        try:
            result = self.tool(pair, task, name, args, resource)
            self.state.end(index, "ok", result)
        except (Unavailable, OSError, ValueError, KeyError) as exc:
            result = {"error": str(exc)}
            self.state.end(index, "error", result)
        summary = {k: val for k, val in result.items() if k != "version_data"}
        self.state.event(task_id, "tool_result", tool=name, action_id=index, result=summary)
        task["history"].append(summary | {"tool": name, "signature": signature})
        if result.get("error") or result.get("gap"):
            task["issues"].append(result.get("error") or result["gap"])
        self.persist(task)
        return result

    def tool(self, pair, task, name, args, resource):
        work, task_id = pair["citing"], task["id"]
        if name == "fetch_fulltext":
            if not resource:
                raise Unavailable("版本索引越界")
            version = self.fulltext.fetch(work, resource, task_id)
            task["versions"][version["id"]] = version
            return {"version": version["id"], "version_data": version, "pages": version["pages"]}
        if name == "find_open_version":
            urls = self.fulltext.alternatives(work, task_id)
            new = [url for url in urls if url not in task["options"]]
            task["options"] = list(dict.fromkeys(task["options"] + urls))
            return {"new_count": len(new), "options": new}
        if name == "locate_citation":
            version = task["versions"].get(args["version"])
            if not version:
                raise Unavailable("版本未登记")
            spans = locate(self.fulltext.open_snapshot(version), pair["target"])
            evidence_ids = []
            for span in spans[:45]:
                item = span | {"type": "body", "scope": "anchor", "pair_id": pair["id"], "work_id": work["id"],
                               "version": version, "snapshot": version["snapshot"], "source_url": version["url"]}
                item["id"] = stable_id("E", [pair["id"], version["id"], item["page"], item["offset"], "anchor"])
                self.store(task, item)
                evidence_ids.append(item["id"])
            return {"evidence_ids": evidence_ids, "locations_found": len(spans),
                    "gap": None if spans else "全文可读，参考文献条目或对应正文标记无法定位"}
        if name == "read_span":
            if args["id"] not in task["evidence_ids"]:
                raise Unavailable("当前任务不拥有该位置")
            item = deepcopy(self.state.get("evidence", args["id"]))
            item["scope"] = args["scope"]
            item["id"] = stable_id("E", [pair["id"], item["version"]["id"], item["page"], item["offset"], item["scope"]])
            page = clean(self.fulltext.open_snapshot(item["version"])["pages"][item["page"]-1])
            lo, hi = (860, 1100) if item["scope"] == "near" else (1550, 1950)
            item["context"] = page[max(0, item["offset"]-lo):item["offset"]+hi]
            self.store(task, item)
            return {"evidence_ids": [item["id"]], "previous": args["id"]}
        slot = args["slot"]
        if slot > len(work["authors"]):
            raise Unavailable("署名位次越界")
        if slot not in task["attempted_slots"]:
            if len(task["attempted_slots"]) >= self.config["identity_candidates"]:
                raise Unavailable("已达到引用者核查人数上限")
            task["attempted_slots"].append(slot)
        if name == "resolve_author":
            return {"identity_record": self.identity.resolve(pair, slot, task_id)}
        urls = self.identity.discover(pair, slot, task_id)
        found = []
        for url in urls[:4]:
            try:
                found.extend(self.identity.read_official(pair, slot, url, task_id))
            except Unavailable as exc:
                self.state.event(task_id, "official_page_failed", url=url, reason=str(exc))
        for evidence in found:
            self.store(task, evidence)
        return {"slot": slot, "sources": urls, "evidence_ids": [e["id"] for e in found],
                "gap": None if found else "可达官方来源中没有可定位的头衔片段"}

    def review(self, pair, task, args):
        role = task["role"]
        claim = {"pair_id": pair["id"], "task_id": task["id"], "subject": "论文团队" if role == "body" else "署名作者",
                 "use": "unclear", "evaluation": "none"} | args
        claim_id = stable_id("C", claim)
        claim["id"] = claim_id
        self.state.put("claim", claim_id, claim)
        gaps, checked = [], []
        for id_ in claim["ids"]:
            if id_ not in task["evidence_ids"]:
                gaps.append(f"{id_} 不属于当前任务")
                continue
            e = self.state.get("evidence", id_)
            if isinstance(e, dict):
                gap = check_evidence(self.state, self.config, self.fulltext, pair, role, e)
            else:
                gap = "证据丢失"
            if gap:
                gaps.append(f"{id_} {gap}")
            else:
                checked.append(e)
                self.state.put("evidence", id_, e)
        if role == "identity" and len({e["author_slot"] for e in checked}) > 1:
            gaps.append("身份主张应只涉及一位署名作者")
        self.state.event(task["id"], "program_verdict", claim=claim_id, ids=[e["id"] for e in checked], gaps=gaps)
        if gaps:
            verdict = {"decision": "needs_more", "ids": [], "reason": "; ".join(gaps), "text": "",
                       "use": claim["use"], "evaluation": claim["evaluation"], "layer": "program"}
        else:
            try:
                verifier_context = {"branch": role, "claim": claim,
                                    "representative": pair["target"]["title"], "citing": pair["citing"]["title"],
                                    "evidence": [{k: val for k, val in e.items() if k not in {"version", "snapshot"}}
                                                 for e in checked]}
                if task.get("review_instruction"):
                    verifier_context["audit_issue"] = task["review_instruction"]
                routing = self.config.get("routing", {})
                if routing.get("judge", "complex") == "all":
                    verifier_context["routing_reason"] = "配置要求由推理模型承担语义验收"
                elif routing.get("judge", "complex") == "complex":
                    if role == "identity":
                        verifier_context["routing_reason"] = "交叉核实作者、署名位次及官方头衔归属"
                    elif task.get("review_instruction") or any(e.get("grouped") for e in checked):
                        verifier_context["routing_reason"] = "核对组引指向或处理有争议的裁决"
                    elif claim["use"] in {"method_adoption", "resource_reuse", "extension"} or claim["evaluation"] == "positive":
                        verifier_context["routing_reason"] = "核对实质性影响的证据和表述边界"
                verdict = self.llm.call("verifier", task["id"], VERIFY, verifier_context, verdict_parser)
                verdict["layer"] = "llm"
            except Unavailable as exc:
                task.update(status="stopped", retryable=True, failure=str(exc))
                self.state.event(task["id"], "verifier_blocked", claim=claim_id, reason=str(exc))
                return
            if set(verdict["ids"]) - set(claim["ids"]):
                verdict.update(decision="needs_more", ids=[], reason="验收器引用了未提交的证据")
            elif role == "identity":
                verdict.update(use="unclear", evaluation="none")
        verdict["claim_id"] = claim_id
        verdict["pair_id"] = pair["id"]
        verdict["task_id"] = task["id"]
        verdict["id"] = stable_id("D", verdict)
        self.state.put("verdict", verdict["id"], verdict)
        self.state.event(task["id"], "verdict", **verdict)
        if verdict["decision"] in {"approve", "narrow"}:
            task.update(status="done", approved=verdict["id"], failure=None)
        elif verdict["decision"] == "reject":
            task.update(status="stopped", failure=verdict["reason"], retryable=False)
        else:
            task["status"] = "needs_more"
            task["issues"].append(verdict["reason"])
