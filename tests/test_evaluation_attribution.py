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
