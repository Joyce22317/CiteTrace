from decimal import Decimal
import pytest
from citation_audit.finding_validation import compare_columns, certify, scoped_candidate
from citation_audit.evaluation_attribution import context_decision, verdict


def test_mixed_result_is_not_a_loss_on_both_splits():
    comparison = compare_columns({"dev": "75.1", "test": "72.0"}, {"dev": "75.5", "test": "71.9"},
                                 higher_is_better={"dev": True, "test": True})
    assert comparison == {"dev": (Decimal("-0.4"), "worse"), "test": (Decimal("0.1"), "better")}
    assert compare_columns({"WER": 1}, {"WER": 2}, higher_is_better={"WER": False})["WER"][1] == "better"
    with pytest.raises(ValueError):
        compare_columns({"dev": 1}, {"test": 2}, higher_is_better={"dev": True})


def test_do_not_transfer_credit_from_next_reference():
    quote = "AAM is successfully applied to verification [11] and achieves best results [12]."
    item = dict(context=quote, marker="[11]", candidate=quote, polarity="positive")
    first = scoped_candidate(quote, item["marker"])
    assert first.endswith("[11]")
    assert certify(item, dict(status="accept", quote=quote, text="best"))[0] == "uncertain"
    assert certify(item, dict(status="accept", quote=first, text="application"))[1] == first


def test_table_row_alone_is_not_a_limitation():
    quote = "LGESQL + ELECTRA 75.1 - 72.0 -"
    item = dict(context=quote, marker="[1]", candidate=quote, polarity="limitation")
    assert certify(item, dict(status="accept", quote=quote, text="lower"))[0] == "exclude"


def test_truncated_quote_and_pronoun():
    intro = "The authors of SG-Net Zhang et al. (2020) used syntax."
    sentence = "They achieved excellent results on SQuAD."
    quote = "achieved excellent results on SQuAD"
    item = dict(context=intro+" "+sentence, marker="Zhang et al. (2020)", candidate=quote, polarity="positive")
    assert certify(item, dict(status="accept", quote=sentence, text="good"))[1] == item["context"]
    assert certify(item, dict(status="accept", quote=quote[:-2], text="good"))[0] == "uncertain"
    ctx = dict(quote=quote, representative="SG-Net: Syntax", evidence=dict(item, grouped=False))
    review = dict(decision="direct", anchor=sentence, predicate="excellent results", reason="good")
    assert verdict(context_decision(dict(reason="initial"),review,ctx)) == "verified"


def test_exact_same_metric_table_and_ambiguous_layout():
    from citation_audit.finding_validation import matched_em_comparison
    table = "Development Test System EM% EX% EM% EX% Alpha 75.1 - 72.0 - Beta 75.5 79.3 71.9 75.1"
    result = matched_em_comparison(table, "Alpha", "Beta")
    assert result["开发集"][0] == Decimal("-0.4")
    assert result["测试集"][0] == Decimal("0.1")
    assert matched_em_comparison(table.replace("Development", "Validation"), "Alpha", "Beta") is None


def test_reject_class_level_claim_and_keep_explicit_limitation():
    quote = "These methods lack robustness (Lee et al., 2021; Wu et al., 2020)."
    item = dict(target="Alpha: A model", marker="Lee et al., 2021", candidate=quote, context=quote, polarity="limitation")
    assert certify(item, dict(status="accept", quote=quote, text="limitations"))[0] == "exclude"
    direct = "Alpha [4] fails to handle nested queries."
    item.update(context=direct, candidate=direct, marker="[4]")
    assert certify(item, dict(status="accept", quote=direct, text="nested"))[0] == "accept"
