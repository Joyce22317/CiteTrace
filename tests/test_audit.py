from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from citation_audit.catalog import Catalog, duplicate_keys, later
from citation_audit.config import Model, effective
from citation_audit.controller import Controller, decision_parser
from citation_audit.evaluation import validate_assessment
from citation_audit.fulltext import clean, locate
from citation_audit.identity import biography_passages, profile_passages, title_passages
from citation_audit.llm import LLM, parse_object
from citation_audit.net import Unavailable
from citation_audit.prompts import BODY, VERIFY
from citation_audit.report import check_report, write_report
from citation_audit.state import State, stable_id
from citation_audit.verify import check_evidence, verdict_parser


def test_title_in_single_speaker_biography():
    biography = "Jane Example works at Example University. " + "Prior academic work. " * 32
    html = f"<p><b>Bio:</b> {biography} She is an IEEE Fellow.</p>"
    [(_, evidence)] = biography_passages(html.encode(), "Example, Jane")
    assert evidence["quote"] == "IEEE Fellow"
    assert "Example University" in evidence["context"]
    unrelated = f"<p>Bio: {biography}</p><p>John Other is an IEEE Fellow.</p>"
    assert not list(biography_passages(unrelated.encode(), "Jane Example"))


def test_named_introduction_can_continue_into_next_paragraph():
    intro = "This talk featured, Jane Example, at Example University. " + "Prior work. " * 35
    body = "<p>An IEEE Fellow, she leads the research group.</p>"
    [(_, evidence)] = profile_passages(f"<p>{intro}</p>{body}".encode(), "Example, Jane")
    assert evidence["quote"] == "IEEE Fellow"
    assert "Example University" in evidence["context"]
    assert not list(profile_passages(f"<p>{intro}</p><p>Another speaker is an IEEE Fellow.</p>".encode(), "Jane Example"))
    assert not list(title_passages("Jane Example spoke at the Nobel Prize Dialogue.", "Jane Example"))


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


def test_identity_scan_reaches_last_author_without_model_planning(tmp_path):
    state = State(tmp_path)
    settings = config(identity_candidates=4, identity_min_authors=4, official_search=False,
                      official_directories=["https://example.edu"])
    controller = Controller(state, settings, {})
    controller.identity.read_official = Mock(return_value=[])
    p = pair()
    p["citing"]["authors"] = [{"name": f"Author {i}"} for i in range(1, 7)]
    task = {"id": "identity-fixture", "role": "identity", "status": "running", "attempted_slots": [],
            "history": [], "steps": 0, "step_limit": 8, "evidence_ids": [], "issues": []}
    controller.scan_identity(p, task)
    assert task["attempted_slots"] == [1, 6, 2, 5]
    assert task["steps"] == 4
    assert task["status"] == "stopped"
    assert controller.identity.read_official.call_count == 4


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


def test_body_initial_versions_try_html_when_pdf_fails(tmp_path):
    control = Controller(State(tmp_path), config(), {})
    p = pair()
    p["citing"]["arxiv"] = "2101.12345"
    task = task_for(p, options=["https://arxiv.org/pdf/2101.12345", "https://arxiv.org/abs/2101.12345"])
    control.dispatch = Mock(side_effect=[{"error": "PDF 页数不在解析范围内"},
                                         {"version": "V-html"}, {"evidence_ids": ["E-html"]}])
    control.prepare_body(p, task)
    assert task["options"][2] == "https://arxiv.org/html/2101.12345"
    assert [call.args[2:4] for call in control.dispatch.call_args_list] == [
        ("fetch_fulltext", {"index": 0}), ("fetch_fulltext", {"index": 2}),
        ("locate_citation", {"version": "V-html"}),
    ]


def test_same_surname_and_year_require_exact_bibliography_suffix():
    target = work(title="A Verifiable Method for Sample Text Analysis", year=2021,
                  authors=[{"name": "Chen, Li"}])
    document = {"pages": [
        "An unrelated method appears in Chen et al. (2021a). The target appears in Chen et al. (2021b). "
        "Chen et al. (2021) is ambiguous.\nReferences\n"
        "Jie Chen, A. Lee. 2021a. An unrelated method.\n"
        "Li Chen, B. Jones. 2021b. A Verifiable Method for Sample Text Analysis.\n"
        "L. Chen. 2021c. Another different method."
    ]}
    assert [item["marker"] for item in locate(document, target)] == ["Chen et al. (2021b)"]
    document["pages"][0] = document["pages"][0].replace(
        "Li Chen, B. Jones. 2021b. A Verifiable Method for Sample Text Analysis.",
        "Li Chen, B. Jones. A Verifiable Method for Sample Text Analysis. In the 2021 Conference, pp. 40–50, 2021b.")
    assert [item["marker"] for item in locate(document, target)] == ["Chen et al. (2021b)"]


def test_exhausted_sources_skip_model(tmp_path):
    control = Controller(State(tmp_path), config(), {})
    p, task = pair(), task_for(pair())
    control.fulltext.alternatives = Mock(return_value=[])
    control.llm.call = Mock(return_value={"action": "find_open_version", "args": {}, "reason": "fixture", "trigger": ""})
    control.dispatch(p, task, "find_open_version", {}, "fixture", "")
    control.loop(p, task)
    assert control.fulltext.alternatives.call_count == 1
    assert task["status"] == "stopped"
    control.llm.call.assert_not_called()
    assert task["steps"] == 0
    assert any(e["kind"] == "actions_exhausted" for e in control.state.records("event"))


def test_named_evaluation_requires_nearby_formal_binding():
    target = work(title="QX-Drive: A Verifiable Method for Sample Text Analysis", year=2021,
                  authors=[{"name": "Li Chen"}])
    reference = "\nReferences\nLi Chen and Bo Li. 2021b. QX-Drive: A Verifiable Method for Sample Text Analysis."
    statement = "This technique was tested with several datasets. " * 12 + "QX-Drive was a strong baseline."
    plain = {"pages": [statement + reference]}
    assert not locate(plain, target)
    linked = {"pages": ["Contents\nReferences\n", "We used QX-Drive (Chen et al., 2021b). " + statement,
                        reference]}
    assert any(span.get("named_reference") and "strong baseline" in span["context"]
               for span in locate(linked, target))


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


@pytest.mark.parametrize(("status", "grouped", "enabled", "trigger"), [
    ("running", False, True, None),
    ("running", True, True, "grouped_citation"),
    ("needs_more", False, True, "verification_feedback"),
    ("needs_more", True, False, None),
])
def test_body_attribution_loads_on_evidence_or_saved_feedback(tmp_path, status, grouped, enabled, trigger):
    state = State(tmp_path)
    control = Controller(state, config(citation_attribution_skill=enabled), {})
    p = pair()
    task = task_for(p, status=status, step_limit=1, initialized=True, evidence_ids=["E-fixture"])
    state.put("task", task["id"], task)
    state.put("evidence", "E-fixture", {"id": "E-fixture", "type": "body", "grouped": grouped,
                                       'version': {'id': 'V-test'}, 'page': 1, 'offset': 0, 'scope': 'anchor',
                                       "marker": "[1]", "reference": p["target"]["title"]})
    control.llm.call = Mock(return_value={"action": "stop", "args": {}, "reason": "fixture", "trigger": ""})
    control.review_background = Mock(return_value=False)

    control.loop(p, state.get("task", task["id"]))

    _, _, prompt, context, _ = control.llm.call.call_args.args
    applied = [row["data"] for row in state.records("event") if row["kind"] == "skill_applied"]
    if trigger:
        assert control.citation_attribution["instructions"] in prompt
        assert trigger in context["attribution_triggers"]
        assert context["evidence"][0]["reference"] == p["target"]["title"]
        assert applied[0]["phase"] == "body"
        assert applied[0]["version"] == control.citation_attribution["version"]
    else:
        assert prompt == BODY
        assert "attribution_triggers" not in context
        assert not applied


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
    _, _, prompt, context, _ = control.llm.call.call_args.args
    assert control.citation_attribution["instructions"] in prompt
    assert context["attribution_triggers"]["substantive_claim"]
    [applied] = [row["data"] for row in state.records("event") if row["kind"] == "skill_applied"]
    assert applied["phase"] == "verifier" and applied["claim_id"] == context["claim"]["id"]
    assert json.loads(state.read(applied["snapshot"])) == control.citation_attribution
    unrelated = task_for(p, id="unrelated", role="identity", status="stopped")
    state.put("task", unrelated["id"], unrelated)
    revision = {"url": version["url"], "author": "fixture", "reason": "fixture"}
    state.put("revision", stable_id("R", revision), revision)
    control.review(p, task, args)
    assert task["status"] == "done" and state.get("task", unrelated["id"]) == unrelated
    control.persist(task)
    assessment = {"status": "confirmed", "reason": "原文同时记录肯定和局限", "findings": [
        {"polarity": "positive", "id": e["id"], "quote": e["quote"], "text": "评价测试证据"},
        {"polarity": "limitation", "id": e["id"], "quote": e["quote"], "text": "局限测试证据"},
    ]}
    task["assessment"] = assessment
    control.persist(task)
    assert validate_assessment(assessment, {e["id"]: e}) == assessment
    absent = {"status": "none", "findings": [], "reason": "没有明确评价"}
    assert validate_assessment(absent, {e["id"]: e}) == absent
    with pytest.raises(ValueError):
        validate_assessment(absent | {"findings": assessment["findings"]}, {e["id"]: e})
    forged = assessment | {"findings": [assessment["findings"][0] | {"quote": "原文中并不存在的评价句子"}]}
    with pytest.raises(ValueError):
        validate_assessment(forged, {e["id"]: e})
    result = {"identity": {"person": {"name":"Fixture"}, "author_id":"fixture","rule":"fixture"},
              "publication_rows": [], "groups": [{"representative":p["target"] | {"selection_reason":"fixture"},
              "candidates":[],"retrieved":0,"relation":"fixture","error":None}], "pairs": [p]}
    write_report(state, result, config(), control.fulltext)
    assert check_report(state, result, config(), control.fulltext)["verified_claims"] == 1
    path = tmp_path / "report.html"
    page = path.read_text(encoding="utf8")
    for anchor in ("overview", "topics", "network", "authors", "coverage", "decisions"):
        assert f'id="{anchor}"' in page and f'href="#{anchor}"' in page
    assert "调查覆盖漏斗" in page and "引用意图与用途" in page
    html = path.read_text(encoding="utf-8")
    assert "明确肯定" in html and "明确局限" in html
    path.write_text(path.read_text(encoding="utf-8").replace("合成样例", "篡改内容"), encoding="utf-8")
    with pytest.raises(ValueError, match="主张文本"):
        check_report(state, result, config(), control.fulltext)

def test_body_memory_recovers_old_failures_and_limits_retry(tmp_path):
    control = Controller(State(tmp_path), config(), {})
    p = pair()
    task = task_for(p, options=[f"https://example.org/{i}" for i in range(6)])
    control.fulltext.fetch = Mock(side_effect=Unavailable("HTTP 503"))
    for i in range(6):
        control.dispatch(p, task, "fetch_fulltext", {"index": i}, "test", "")
    task = control.state.get("task", "t")
    c = control.context(p, task)
    assert len(c["last_results"]) == 4 and len(c["working_memory"]) == 6
    retry = {"action": "fetch_fulltext", "args": {"index": 0}}
    assert retry in c["available_actions"]
    control.dispatch(p, task, "fetch_fulltext", retry["args"], "test", "")
    assert retry not in control.context(p, task)["available_actions"]


def test_invalid_choice_redirect_and_budget(tmp_path):
    control = Controller(State(tmp_path), config(), {})
    p, task = pair(), task_for(pair(), options=["https://example.org/0"])
    control.fulltext.fetch = Mock(side_effect=Unavailable("HTTP 403"))
    control.fulltext.alternatives = Mock(return_value=[])
    control.dispatch(p, task, "fetch_fulltext", {"index": 0}, "fixture", "")
    control.llm.call = Mock(return_value=dict(action="fetch_fulltext", args={"index": 0}, reason="test", trigger=""))
    control.loop(p, task)
    control.fulltext.fetch.assert_called_once()
    control.fulltext.alternatives.assert_called_once()
    assert task["steps"] == 1
    assert {"action_redirect", "step_budget_exhausted"} <= {e["kind"] for e in control.state.records("event")}


def test_rotate_positions_and_pin_draft(tmp_path):
    control = Controller(State(tmp_path), config(), {})
    task = task_for(pair(), step_limit=8)
    for i in range(21):
        control.store(task, dict(id=f"E-{i}", version={"id":"v"}, page=1, offset=i,
                                 context="fixture", scope="anchor"))
    c = control.context(pair(), task)
    assert len(c["evidence"]) == 12 and c["coverage"]["remaining"] == 9
    choice = dict(action="submit", args={"ids":["E-11"]}, reason="test", trigger="")
    assert control.body_choice(task, c, choice) is None
    for _ in range(3):
        c = control.context(pair(), task)
        assert "E-11" in [e["id"] for e in c["evidence"]]
        if control.body_choice(task, c, choice):
            break
    assert c["coverage"]["remaining"] == 0 and set(task["shown_ids"]) == set(task["evidence_ids"])
    assert "draft" not in task


def test_repeated_submission_after_feedback_uses_new_span(tmp_path):
    control = Controller(State(tmp_path), config(), {})
    task = task_for(pair(), step_limit=8)
    control.store(task, dict(id="E-1", version={"id":"v"}, page=1, offset=1, context="fixture", scope="anchor"))
    choice = dict(action="submit", args={"ids":["E-1"]}, reason="test", trigger="")
    assert control.body_choice(task, control.context(pair(), task), choice) == choice
    task["review_gap"] = "missing context"
    task["issues"] = ["repeat"] * 6
    c = control.context(pair(), task)
    assert c["issues"] == ["repeat"] and c["review_gap"] == "missing context"
    assert control.body_choice(task, c, choice)["action"] == "read_span"
