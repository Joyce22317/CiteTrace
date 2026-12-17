from types import SimpleNamespace

import pytest

from citation_audit.quotation import presentation, resolve, review_candidates


def test_comparison_restores_scope_without_inventing_words():
    sentence = "Model X was the best of the three baselines."
    context = "Under low-resource conditions we tested all models. " + sentence
    result = dict(kind="comparison", start="Model X", end="three baselines.", text="在低资源条件下表现最好。")
    assert resolve(result, context, sentence) == context
    assert resolve(result | {"end": "three baselines"}, context, sentence) == context
    with pytest.raises(ValueError):
        resolve(result | {"end": "best of the"}, context, sentence)
    with pytest.raises(ValueError):
        resolve(result | {"start": "Model Y"}, context, sentence)


def test_restore_leading_clause():
    sentence = "In our setup, we adopt an effective encoder [4]."
    choice = dict(kind="direct", start="we adopt", end="encoder [4].", text="作者采用了有效的编码器。")
    assert resolve(choice, sentence, sentence) == sentence
    passage = "ExampleNet [5] uses graphs. This method was successful."
    choice.update(start="This method", end="was successful.")
    assert resolve(choice, passage, passage) == passage


def test_expansion_reuses_evidence_and_preserves_uncertain_decision():
    sentence = "It performs well on novel domains."
    context = "We used ExampleNet [5]. " + sentence
    evidence = dict(id="E1", context=sentence, page=1, marker="[5]", reference="ExampleNet",
                    offset=20, version="v1")
    expanded = evidence | dict(id="E2", context=context)
    replies = iter([dict(kind="read_span", start="", end="", text="查找主语"),
                    dict(kind="direct", start="We used", end="novel domains.", text="作者肯定了 ExampleNet。")])
    ctrl = SimpleNamespace(
        llm=SimpleNamespace(call=lambda role, task, prompt, request, validate: validate(next(replies))),
        dispatch=lambda *args: {"evidence_ids": ["E2"]},
        state=SimpleNamespace(get=lambda *args: expanded, event=lambda *args, **kwargs: None))
    pair = dict(target={"title": "ExampleNet"}, citing={"title": "Transfer"})
    finding = dict(id="E1", quote=sentence, polarity="positive", text="旧摘录")
    audit = {"reviews": [finding | {"decision": "uncertain"}]}
    records = review_candidates(ctrl, pair, {"id": "T"}, [], {"E1": evidence}, audit)
    assert records[0]["quote"] == context
    sources = {"E1": evidence, "E2": expanded}
    assert presentation(finding, audit, sources) == finding
    records[0]["pending_attribution"] = False
    assert presentation(finding, audit, sources)["id"] == "E2"
    with pytest.raises(ValueError):
        presentation(finding, audit, sources | {"E2": expanded | {"page": 2}})
