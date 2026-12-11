from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from citation_audit.catalog import Catalog, duplicate_keys, later
from citation_audit.config import Model, effective
from citation_audit.controller import Controller, decision_parser
from citation_audit.fulltext import clean, locate
from citation_audit.llm import LLM, parse_object
from citation_audit.net import Unavailable
from citation_audit.prompts import VERIFY
from citation_audit.report import check_report, write_report
from citation_audit.state import State, stable_id
from citation_audit.verify import check_evidence, verdict_parser


def config(**extras):
    return effective({"scholar": {"name": "Jane Example", "affiliation": "Example University",
                                 "research_terms": ["Natural Language"]}} | extras)


def work(id_="https://openalex.org/W101", **extra):
    return {"id": id_, "title": "A Verifiable Method for Sample Text Analysis", "year": 2020,
            "date": "2020-04-16", "authors": [{"name": "Jane Example", "id": "https://openalex.org/A10",
                                               "affiliations": ["Example University"]}],
            "versions": [], "cited": 20, "doi": "", "arxiv": None, "source_url": id_} | extra


def pair():
    return {"id": "P-fixture", "target": work(), "citing": work("https://openalex.org/W102",
        title="An Independent Follow-up of Sample Text Analysis", year=2022, date="2022-08-13")}


class ExampleCatalog(Catalog):
    def oa(self, path, **kw):
        return {"results": self.rows}

    def author(self, id_, org):
        return {"id": id_, "display_name": "Jane Example", "affiliations": [org],
                "topics": [{"display_name": "Natural Language Processing"}]}


def test_target_same_name_and_institution_conflict(tmp_path):
    state = State(tmp_path)
    catalog = ExampleCatalog(None, state, config())
    catalog.rows = [catalog.author("A10", "Example University"), catalog.author("A11", "Another University")]
    assert catalog.resolve()["author_id"] == "A10"
    catalog.rows[1]["affiliations"] = ["Example University"]
    with pytest.raises(Unavailable, match="2 "):
        catalog.resolve()
    for entry in catalog.rows:
        entry["affiliations"] = ["Another University"]
    with pytest.raises(Unavailable, match="0 "):
        catalog.resolve()


def test_incoming_uses_cites_and_accepts_only_incoming(tmp_path):
    state = State(tmp_path)
    cfg = config()
    catalog = Catalog(None, state, cfg)
    seed = work(outgoing=["https://openalex.org/W999"])
    row = {"id": "https://openalex.org/W102", "title": "A Verifiable Followup Citation", "publication_year": 2022,
           "referenced_works": [seed["id"]]}
    catalog.oa = Mock(return_value={"results": [row]})
    assert catalog.incoming(seed)[0]["outgoing"] == [seed["id"]]
    assert catalog.oa.call_args.kwargs["filter"] == "cites:W101"
    assert not later(work(year=2019), seed)
    assert not later(work(date="2020-02-02"), seed)
    assert later(work(year=2021), seed)


def test_dedupe_versions(tmp_path):
    catalog = Catalog(None, State(tmp_path), config())
    a = work(doi="10.0000/version", versions=["https://example.org/a.pdf"])
    b = work("v2", doi="10.0000/version", versions=["https://example.edu/preprint.pdf"])
    assert duplicate_keys(a) & duplicate_keys(b)
    picked, rows = catalog.select([a, b], 2, lambda w: w["id"], lambda w: None)
    assert len(picked) == 1 and len(picked[0]["versions"]) == 2 and rows[1]["status"] == "版本归并"


def doc_fixture():
    return {"pages": ["An Independent Follow-up of Sample Text Analysis\nJane Example\n"
                      "Prior studies used many approaches (Example, 2020; Another, 2020). "
                      "In our experiment, we applied the algorithm developed by Example (2020) "
                      "on all validation documents.\nReferences\n"
                      "Jane Example. 2020. A Verifiable Method for Sample Text Analysis. Journal.\n"
                      "John Another. 2020. A Different Method. Journal."],
            "kind": "pdf", "title": "", "doi": ""}


def test_grouped_location_verbatim_and_missing():
    doc = doc_fixture()
    matches = locate(doc, work())
    assert len(matches) == 2
    assert matches[0]["grouped"] and not matches[1]["grouped"]
    assert all(item["quote"] in clean(doc["pages"][item["page"]-1]) for item in matches)
    assert not locate(doc, work(title="An entirely missing reference"))


def test_resolution_missing_fulltext(tmp_path):
    control = Controller(State(tmp_path), config(), {})
    control.fulltext.net.get = Mock(side_effect=Unavailable("HTTP 403"))
    with pytest.raises(Unavailable, match="403"):
        control.fulltext.fetch(pair()["citing"], "https://example.org/p.pdf", "test")


def test_citing_same_name_and_conflict(tmp_path):
    state = State(tmp_path)
    control = Controller(state, config(), {})
    p = pair()
    raw = b"<html><body>Jane Example is an IEEE Fellow at Other University.</body></html>"
    control.identity.net.get = Mock(return_value=(raw, {"url": "https://other.edu/jane",
                                                        "snapshot": state.save(raw, "html")}))
    candidates = control.identity.read_official(p, 1, "https://other.edu/jane", "t")
    assert candidates
    assert "机构、ORCID" in check_evidence(state, config(), control.fulltext, p, "identity", candidates[0])
    assert "位次" in check_evidence(state, config(), control.fulltext, p, "identity",
                                  candidates[0] | {"author_slot": 2})
    raw = b"<html><body>Jane Example is an IEEE Fellow at Example University.</body></html>"
    control.identity.net.get.return_value = (raw, {"url": "https://example.edu/jane",
                                                     "snapshot": state.save(raw, "html")})
    entry = control.identity.read_official(p, 1, "https://example.edu/jane", "t")[0]
    assert check_evidence(state, config(), control.fulltext, p, "identity", entry) is None


def test_invalid_model_output_and_rate_limit_retries(tmp_path, monkeypatch):
    state = State(tmp_path)
    model = Model("compatible", "https://example.edu/v1", "fixture", "NO_KEY")
    assert parse_object(" \x60\x60\x60json\n{\"hello\": true}\n\x60\x60\x60 ") == {"hello": True}
    with pytest.raises(ValueError):
        decision_parser("body")({"action": "unregistered"})
    rejected = Mock(status_code=429, headers={"Retry-After": "1"})
    invalid = Mock(status_code=200, headers={})
    invalid.json.return_value = {"choices": [{"message": {"content": "not json"}}]}
    good = Mock(status_code=200, headers={})
    good.json.return_value = {"choices": [{"message": {"content": '{"decision":"reject","ids":[],"reason":"fixture","text":"","use":"unclear","evaluation":"none"}'}}]}
    requests = Mock(side_effect=[rejected, invalid, good])
    monkeypatch.setattr("citation_audit.llm.requests.post", requests)
    monkeypatch.setattr("citation_audit.llm.time.sleep", lambda _: None)
    llm = LLM(state, {"verifier": model}, config())
    assert llm.call("verifier", "t", VERIFY, {"test": "fixture"}, verdict_parser)["decision"] == "reject"
    assert [r["status"] for r in state.records("action")] == ["error", "error", "ok"]


def task_for(p, **extras):
    return {"id": "t", "pair_id": p["id"], "role": "body", "status": "pending", "issues": [], "steps": 0,
            "versions": {}, "evidence_ids": [], "options": [], "history": [], "step_limit": 1,
            "initialized": True, "attempted_slots": []} | extras


def test_repeat_and_step_budget(tmp_path):
    control = Controller(State(tmp_path), config(), {})
    p, task = pair(), task_for(pair())
    control.fulltext.alternatives = Mock(return_value=[])
    control.llm.call = Mock(return_value={"action": "find_open_version", "args": {}, "reason": "fixture", "trigger": ""})
    control.dispatch(p, task, "find_open_version", {}, "fixture", "")
    control.loop(p, task)
    assert control.fulltext.alternatives.call_count == 1
    assert task["status"] == "stopped"
    assert any(e["kind"] == "duplicate_tool" for e in control.state.records("event"))
    assert any(e["kind"] == "step_budget_exhausted" for e in control.state.records("event"))


def test_invalid_snapshot_feedback_and_interrupted_recovery(tmp_path):
    state = State(tmp_path)
    control = Controller(state, config(), {})
    p, task = pair(), task_for(pair(), evidence_ids=["E-fixture"])
    snap = state.save(b"fixture", "pdf")
    (state.root / snap).unlink()
    state.put("evidence", "E-fixture", {"pair_id": p["id"], "work_id": p["citing"]["id"], "type": "body",
                                       "version": {"snapshot": snap}})
    control.review(p, task, {"ids": ["E-fixture"], "text": "fixture"})
    assert task["status"] == "needs_more"
    assert state.records("event")[0]["kind"] == "program_verdict"
    state.begin("t", "tool", "interrupted", {})
    revised = State(tmp_path)
    revised.recover()
    assert revised.records("action")[0]["status"] == "interrupted"
    assert revised.get("claim", next(iter(state.all("claim"))))


def test_review_needs_more_then_approve_without_other_tasks(tmp_path):
    state = State(tmp_path)
    control = Controller(state, config(), {})
    p, task = pair(), task_for(pair(), evidence_ids=["E-fixture"])
    snap = state.save(b"fixture", "pdf")
    version = {"id":"V-test","snapshot":snap,"url":"https://example.org/p.pdf","work_id":p["citing"]["id"]}
    key = {"id": "E-fixture", "pair_id": p["id"], "work_id": p["citing"]["id"], "type": "body",
           "version": version, "snapshot": snap, "source_url": version["url"], "scope": "anchor"}
    control.fulltext.open_snapshot = Mock(return_value=doc_fixture())
    e = key | locate(doc_fixture(), p["target"])[1]
    state.put("evidence", e["id"], e)
    control.llm.call = Mock(side_effect=[
        {"decision":"needs_more","ids":[],"reason":"fixture missing context","text":"","use":"unclear","evaluation":"none"},
        {"decision":"approve","ids":[e["id"]],"reason":"fixture accepted","text":"合成样例","use":"method_adoption","evaluation":"none"},
    ])
    args = {"ids": [e["id"]], "text": "合成样例", "use": "method_adoption", "evaluation": "none"}
    control.review(p, task, args)
    assert task["status"] == "needs_more"
    unrelated = task_for(p, id="unrelated", role="identity", status="stopped")
    state.put("task", unrelated["id"], unrelated)
    revision = {"url": version["url"], "author": "fixture", "reason": "fixture"}
    state.put("revision", stable_id("R", revision), revision)
    control.review(p, task, args)
    assert task["status"] == "done" and state.get("task", unrelated["id"]) == unrelated
    control.persist(task)
    result = {"identity": {"person": {"name":"Fixture"}, "author_id":"fixture","rule":"fixture"},
              "publication_rows": [], "groups": [{"representative":p["target"] | {"selection_reason":"fixture"},
              "candidates":[],"retrieved":0,"relation":"fixture","error":None}], "pairs": [p]}
    write_report(state, result, config(), control.fulltext)
    assert check_report(state, result, config(), control.fulltext)["verified_claims"] == 1
    path = tmp_path / "report.html"
    path.write_text(path.read_text(encoding="utf-8").replace("合成样例", "篡改内容"), encoding="utf-8")
    with pytest.raises(ValueError, match="主张文本"):
        check_report(state, result, config(), control.fulltext)
