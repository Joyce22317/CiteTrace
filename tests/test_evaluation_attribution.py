import pytest

from citation_audit.evaluation_attribution import adjudicate, validate_review, verdict

QUOTE = "A (Li, 2021) and B (Yu, 2022) achieved excellent results."
REVIEW = dict(target="joint", kind="praise", subject="A and B",
              predicate="achieved excellent results", reason="明确共同肯定")


@pytest.mark.parametrize("target,kind,expected", [
    ("self", "effectiveness", "rejected"), ("other", "praise", "rejected"),
    ("direct", "score", "rejected"), ("direct", "description", "rejected"),
    ("unclear", "recognition", "uncertain"), ("joint", "praise", "verified"),
    ("direct", "effectiveness", "verified"),
])
def test_target_and_type(target, kind, expected):
    assert verdict(dict(target=target, kind=kind)) == expected


def test_joint_quote_requires_contiguous_evidence():
    result = validate_review(REVIEW, QUOTE)
    assert result["subject"] == "A (Li, 2021) and B"
    for change in (dict(subject="A and Z"), dict(predicate="strongest"), dict(kind="invalid")):
        with pytest.raises(ValueError):
            validate_review(REVIEW | change, QUOTE)


def test_preserve_limitation_and_audit():
    class Model:
        def call(self, role, task, prompt, context, validate):
            assert "text" not in context and "polarity" not in context
            return validate(REVIEW | dict(target="self"))

    evidence = dict(context=QUOTE, reference="B", marker="[1]", grouped=True, page=5)
    pair = dict(target=dict(title="B"), citing=dict(title="C"))
    candidate = dict(polarity="positive", id="E-1", quote=QUOTE, text="old")
    limit = dict(candidate, polarity="limitation")
    original = dict(status="confirmed", findings=[candidate, limit], reason="old")
    audit = []
    result = adjudicate(Model(), "task", pair, original, {"E-1": evidence}, audit)
    assert result["findings"] == [limit] and len(original["findings"]) == 2
    assert audit[0]["decision"] == "rejected"

def test_failed_review_does_not_promote_method_use():
    from citation_audit.report import positive_finding
    pair = {"assessment": {"status": "unavailable", "findings": []},
            "evaluation_attribution": {"reviews": []},
            "approved": {"body": {"verdict": {"evaluation": "positive", "use": "method_adoption"}}}}
    assert not positive_finding(pair)


@pytest.mark.parametrize("subject", [
    "AST-based approaches", "the CNNs", "this model", "LGESQL-v2", "Text-to-SQL",
])
def test_class_or_variant_does_not_identify_target(subject):
    from citation_audit.evaluation_attribution import bind_review
    evidence = {"marker": "[3, 4]", "grouped": True}
    bound = bind_review(REVIEW | {"subject": subject}, "LGESQL: Text-to-SQL", evidence)
    assert verdict(bound) == "uncertain"


def test_named_joint_and_single_author_binding():
    from citation_audit.evaluation_attribution import bind_review
    evidence = {"marker": "Cao et al. (2021)", "grouped": True}
    title = "LGESQL: Line Graph Enhanced Text-to-SQL"
    joint = REVIEW | {"subject": "RatSQL and LGESQL"}
    assert bind_review(joint, title, evidence)["binding"] == "LGESQL"
    author = REVIEW | {"subject": evidence["marker"], "target": "direct"}
    assert verdict(bind_review(author, title, evidence)) == "uncertain"
    assert verdict(bind_review(author, title, evidence | {"grouped": False})) == "verified"


def test_invalid_span_preserves_other_finding():
    class Model:
        def call(self, role, task, prompt, context, validate):
            if "anchor" in prompt:
                return validate(dict(decision="direct", anchor="B", predicate="untraceable", reason="test"))
            return validate(REVIEW | {"predicate": "untraceable"})

    evidence = dict(context=QUOTE, reference="B", marker="[1]", grouped=True, page=5)
    pair = dict(target=dict(title="B"), citing=dict(title="C"))
    item = dict(polarity="positive", id="E-1", quote=QUOTE, text="old")
    limitation = dict(item, polarity="limitation")
    audit = []
    result = adjudicate(Model(), "task", pair, {"findings": [item, limitation]}, {"E-1": evidence}, audit)
    assert result["findings"] == [limitation]
    assert audit[0]["decision"] == "uncertain"


@pytest.mark.parametrize("predicate,expected", [
    ("displays in the 1st rank position", "rejected"),
    ("selects examples to improve accuracy", "uncertain"),
    ("has significantly improved accuracy", "verified"),
])
def test_objective_rank_and_design_intent(predicate, expected):
    from citation_audit.evaluation_attribution import bind_review
    raw = REVIEW | {"subject": "ExampleNet", "predicate": predicate}
    assert verdict(bind_review(raw, "ExampleNet: A model", {})) == expected


@pytest.mark.parametrize("decision,anchor,predicate,expected", [
    ("direct", "ExampleNet [7]", "improved performance", "verified"),
    ("joint", "ExampleNet [7]", "improved performance", "verified"),
    ("class", "ExampleNet [7]", "improved performance", "rejected"),
    ("neutral", "", "", "rejected"),
    ("other", "", "", "rejected"),
    ("direct", "OtherNet [7]", "improved performance", "uncertain"),
    ("direct", "ExampleNet [7]", "invented", "uncertain"),
])
def test_context_binding(decision, anchor, predicate, expected):
    from citation_audit.evaluation_attribution import context_decision
    context = {"representative": "ExampleNet: A model", "quote": "It improved performance.",
               "evidence": {"marker": "[7]", "grouped": False,
                            "context": "We tested ExampleNet [7]. It improved performance."}}
    review = dict(decision=decision, anchor=anchor, predicate=predicate, reason="test")
    assert verdict(context_decision(REVIEW, review, context)) == expected


def test_grouped_marker_cannot_identify_a_specific_model():
    from citation_audit.evaluation_attribution import context_decision
    quote = "These networks [1, 2] performed well."
    context = {"representative": "ExampleNet: A model", "quote": quote,
               "evidence": {"marker": "[1, 2]", "grouped": True, "context": quote}}
    review = dict(decision="direct", anchor=quote, predicate="performed well", reason="test")
    assert verdict(context_decision(REVIEW, review, context)) == "uncertain"


def test_pdf_word_breaks_return_source_span_but_do_not_join_omissions():
    from citation_audit.evaluation_attribution import exact_span
    source = "improve struc- tural reasoning"
    assert exact_span("improve structural reasoning", source) == source
    assert exact_span("improve reasoning", source) == ""


@pytest.mark.parametrize("qualifier,expected", [
    ("namely", "verified"), ("e.g.", "rejected"), ("excluding", "rejected"),
])
def test_closed_list_vs_class_examples(qualifier, expected):
    from citation_audit.evaluation_attribution import context_decision
    anchor = f"Both models, {qualifier} Alpha [1] and Beta [2]"
    quote = anchor + ", have excellent accuracy."
    context = {"representative": "Beta: A model", "quote": quote,
               "evidence": {"marker": "[2]", "grouped": False, "context": quote}}
    review = dict(decision="class", anchor=anchor, predicate="excellent accuracy", reason="test")
    assert verdict(context_decision(REVIEW, review, context)) == expected


def test_context_call_recovers_unique_antecedent_without_showing_first_decision():
    from citation_audit.evaluation_attribution import review_quote

    class Model:
        def call(self, role, task, prompt, context, validate):
            assert "initial_reason" not in context and "decision" not in context
            if "anchor" in prompt:
                return validate(dict(decision="direct", anchor="Beta [2]",
                                     predicate="improved accuracy", reason="explicit effect"))
            return validate(REVIEW | dict(subject="It", predicate="improved accuracy"))

    quote = "It improved accuracy."
    evidence = dict(marker="[2]", grouped=False, context="We used Beta [2]. " + quote,
                    page=1, reference="Beta")
    pair = dict(target=dict(title="Beta: A model"), citing=dict(title="Comparison"))
    result = review_quote(Model(), "T", pair, {"quote": quote}, evidence)
    assert verdict(result) == "verified" and result["binding_quote"] == "Beta [2]"


def test_predicate_cannot_drop_purpose_infinitive():
    from citation_audit.evaluation_attribution import context_decision
    quote = "Alpha [3] selects examples to improve accuracy."
    context = {"representative": "Alpha: A model", "quote": quote,
               "evidence": {"marker": "[3]", "grouped": False, "context": quote}}
    review = dict(decision="direct", anchor="Alpha [3]", predicate="improve accuracy", reason="test")
    assert verdict(context_decision(REVIEW, review, context)) == "rejected"


@pytest.mark.parametrize("previous,expected", [
    ("The Alpha framework [7] uses graphs.", "verified"),
    ("We tested Alpha [7] and Beta [8].", "uncertain"),
    ("We tested Alpha [7]. Next we tested Beta.", "uncertain"),
])
def test_recover_only_unique_previous_sentence(previous, expected):
    from citation_audit.evaluation_attribution import context_decision
    quote = "This method achieved excellent results."
    context = {"representative": "Alpha: A model", "quote": quote,
               "evidence": {"marker": "[7]", "grouped": False, "context": previous + " " + quote}}
    review = dict(decision="direct", anchor="This method [7]", predicate="excellent results", reason="test")
    result = context_decision(REVIEW, review, context)
    assert verdict(result) == expected
    if expected == "verified":
        assert result["binding_quote"] == previous


def test_reported_claim_alone_is_not_endorsement():
    from citation_audit.evaluation_attribution import context_decision
    quote = "their approach can reduce errors"
    anchor = "Zhang et al. (2020) report that"
    context = {"representative": "A new approach", "quote": quote,
               "evidence": {"marker": "Zhang et al. (2020)", "grouped": False,
                            "context": anchor + " " + quote}}
    review = dict(decision="direct", anchor=anchor, predicate="can reduce errors", reason="test")
    assert verdict(context_decision(REVIEW, review, context)) == "rejected"


def test_praise_of_shared_technique_is_not_praise_of_applications():
    from citation_audit.evaluation_attribution import context_decision
    quote = "Prior knowledge is highly effective as in Alpha [1] and Beta [2]."
    context = {"representative": "Alpha: A model", "quote": quote,
               "evidence": {"marker": "[1]", "grouped": False, "context": quote}}
    review = dict(decision="joint", anchor=quote, predicate="highly effective", reason="test")
    assert verdict(context_decision(REVIEW, review, context)) == "rejected"
