import json
from pathlib import Path
from unittest.mock import Mock

from citation_audit.catalog import Catalog
from citation_audit.config import effective
from citation_audit.net import Unavailable
from citation_audit.representative import DIMENSIONS, ReviewedEvidence, impact_settings, rank_representatives
from citation_audit.state import State


def evidence(tier):
    return {key: {"tier": tier, "status": "test", "evidence": []} for key in DIMENSIONS}


def paper(id_, cited, **extra):
    return {"id": id_, "title": "A distinct method for ranking " + id_, "cited": cited, "year": 2020,
            "authors": [{"id": "A1", "name": "A Researcher"}], "versions": [], "source": "openalex"} | extra


def claim(url, downstream=None):
    return {"url": url, "association_url": url, "verified": True, "paper_specific": True,
            "downstream": downstream or []}


def test_integer_ranking_bound_and_ties():
    settings = impact_settings({"weights_bp": {"github": 1000, "huggingface": 0, "award": 0}})
    lookup = Mock(side_effect=lambda work: evidence(1 if work["id"] != "A" else 0))
    works = [paper("A", 109), paper("B", 99), paper("C", 98)]
    assert [w["id"] for w in rank_representatives(works, 1, settings, lookup)] == ["A"]
    assert [call.args[0]["id"] for call in lookup.call_args_list] == ["A", "B"]
    assert works[1]["representative_impact"]["score"] == 110
    assert works[2]["representative_impact"]["dimensions"]["github"]["status"] == "低于理论入选线"
    assert [w["id"] for w in rank_representatives([paper("B", 1), paper("A", 1)], 3, settings,
                                                    lambda _: evidence(0))] == ["A", "B"]


def test_reviewed_evidence_and_cross_platform_duplicate():
    net = Mock()
    net.json.side_effect = lambda url, task: {"stargazers_count": 105, "downloads": 2000}
    downstream = [{"url": "https://example.org/reuse", "key": "same-work", "verified": True, "independent": True}]
    claims = {"A": {"github": [claim("https://github.com/lab/code", downstream)],
                    "huggingface": [claim("https://huggingface.co/lab/model", downstream)],
                    "award": [{"url": "https://conference.example.org/awards", "verified": True,
                               "paper_specific": True, "name": "Test of Time", "level": "full"}]}}
    collector = ReviewedEvidence(net, impact_settings({"discover_paper_links": False}), claims)
    collector.prepare([paper("A", 5)])
    score = collector(paper("A", 5))
    assert [score[key]["tier"] for key in DIMENSIONS] == [1, 0.5, 1]
    assert score["huggingface"]["evidence"][0]["deduplicated_downstream"]
    net.json.side_effect = Unavailable("network unavailable")
    assert collector(paper("A", 5))["github"]["tier"] == 0
    claims["B"] = {"github": claims["A"]["github"]}
    collector = ReviewedEvidence(net, impact_settings({"discover_paper_links": False}), claims)
    collector.prepare([paper("A", 5), paper("B", 5)])
    assert collector(paper("A", 5))["github"]["evidence"][0]["reason"].startswith("多篇论文共享资源")


def test_catalog_citation_impact_preserves_version_selection(tmp_path):
    config = effective({"scholar": {"name": "A Researcher"}, "representative_rule": "citation_impact",
                        "representatives": 1, "representative_impact": {"discover_paper_links": False},
                        "representative_evidence": {"B": {"github": [claim("https://github.com/lab/code")]}}})
    net = Mock()
    net.json.return_value = {"stargazers_count": 200}
    catalog = Catalog(net, State(tmp_path), config)
    catalog.resolve = Mock(return_value={"author_id": "A1"})
    catalog.publications = Mock(return_value=[paper("A", 100), paper("B", 99, doi="10.1/b"),
                                             paper("C", 90, doi="10.1/b", versions=["https://example.org/c.pdf"])])
    catalog.incoming = Mock(return_value=[])
    result = catalog.build()
    chosen = result["groups"][0]["representative"]
    assert chosen["id"] == "B"
    assert chosen["versions"] == ["https://example.org/c.pdf"]
    assert "辅助加分" in chosen["selection_reason"]
    assert [r["status"] for r in result["publication_rows"]] == ["超出核查上限", "纳入", "版本归并"]


def test_paper_link_discovery_requires_release_context():
    net = Mock()
    net.get.return_value = (b'<blockquote class="abstract">Our code is available at '
                            b'<a href="https://github.com/lab/code">code</a>.</blockquote>'
                            b'<div>Related work <a href="https://github.com/other/code">another project</a></div>',
                            {"url": "https://arxiv.org/abs/2001.12345"})
    net.json.return_value = {"stargazers_count": 200}
    work = paper("A", 10, arxiv="2001.12345")
    collector = ReviewedEvidence(net, impact_settings({}), {})
    rank_representatives([work], 1, impact_settings({}), collector)
    assert work["representative_impact"]["dimensions"]["github"]["tier"] == 0.5
    assert net.json.call_count == 1
    assert net.json.call_args.args[0] == "https://api.github.com/repos/lab/code"


def test_paper_project_page_discovery_checks_title():
    net = Mock()
    work = paper("A", 10, arxiv="2001.12345")
    net.get.side_effect = [
        (b'<blockquote class="abstract">Demo samples can be found at '
         b'<a href="https://lab.github.io/method/">project</a>.</blockquote>', {"url": "https://arxiv.org/abs/2001.12345"}),
        (f'<h1>{work["title"]}</h1><a href="https://github.com/lab/code">Code</a>'.encode(),
         {"url": "https://lab.github.io/method/"}),
    ]
    net.json.return_value = {"stargazers_count": 200}
    collector = ReviewedEvidence(net, impact_settings({}), {})
    rank_representatives([work], 1, impact_settings({}), collector)
    assert work["representative_impact"]["dimensions"]["github"]["tier"] == 0.5


def test_confirmed_default_weights_regression():
    fixtures = Path(__file__).parent / "fixtures"
    candidates = json.loads((fixtures / "representative_candidates.json").read_text(encoding="utf-8"))
    claims = json.loads((fixtures / "representative_evidence.json").read_text(encoding="utf-8"))
    experiment = fixtures.parent.parent / "docs" / "experiments" / "2026-12-18" / "plan.json"
    plan = json.loads(experiment.read_text(encoding="utf-8"))
    settings = impact_settings({"discover_paper_links": False})
    assert settings["weights_bp"] == {"github": 800, "huggingface": 600, "award": 600}
    stars = {"cooelf/SG-Net": 82, "cooelf/UVR-NMT": 91, "X-LANCE/text2sql-lgesql": 157,
             "renll/StateNet": 41, "X-LANCE/text2sql-GPT": 22, "X-LANCE/WebSRC-Baseline": 52,
             "X-LANCE/META-GUI-baseline": 16, "WowCZ/shadowgnn": 4, "SWivid/F5-TTS": 15781,
             "ddlBoJack/MMAR": 228, "X-LANCE/VoiceFlow-TTS": 377}
    metrics = {"https://api.github.com/repos/" + key: {"stargazers_count": value} for key, value in stars.items()}
    metrics.update({"https://huggingface.co/api/models/SWivid/F5-TTS": {"downloads": 1053106},
                    "https://huggingface.co/api/datasets/BoJack/MMAR": {"downloads": 2104}})
    net = Mock()
    net.json.side_effect = lambda url, task: metrics[url]
    for name, batches in zip(("王瑞", "陈露", "俞凯"), plan):
        expected_ids = {pair["t"] for batch in batches for pair in batch}
        selected = rank_representatives(candidates[name]["candidates"], 12, settings,
                                        ReviewedEvidence(net, settings, claims))
        assert len(expected_ids) == len(selected) == 12
        assert {w["id"] for w in selected} == expected_ids
