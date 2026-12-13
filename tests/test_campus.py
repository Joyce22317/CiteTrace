import pytest
from citation_audit.public_search import search
from citation_audit.public_audit import submission


@pytest.mark.parametrize("key,count", [("rui-wang",120),("lu-chen",81),("kai-yu",165)])
def test_fixed_plan(key,count,monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    data = search("/api/preset", {"id":[key]})
    payload = dict(data["plan"], name=data["name"], affiliation=data["affiliation"],
                   author_name=data["aliases"][0], author_id=data["openalex_id"],
                   homepage=data["homepage"], campus_sample="on", source="openalex",
                   catalog_only=True, service="sjtu", work_from=2015, work_to=2026,
                   cite_from=2015, cite_to=2026, representative_rule="most_cited",
                   candidate_rule="open_then_cited")
    settings, _, _ = submission(payload)
    assert len(set(sum(settings["campus_sample"].values(), []))) == count
    assert settings["max_steps"] == 48
    with pytest.raises(ValueError):
        submission(dict(payload,author_id="A123"))
    custom, _, _ = submission(dict(payload,campus_sample="", representatives=12, max_steps=100))
    assert "campus_sample" not in custom
