from citation_audit import public_search


def test_department_query_looks_up_parent_institution(monkeypatch):
    def lookup(entity, **params):
        assert entity == "institutions"
        assert params["search"] == "Shanghai Jiao Tong University"
        return [{"id": "https://openalex.org/I183067930", "display_name": params["search"],
                 "display_name_acronyms": [], "display_name_alternatives": [], "geo": {}}], 1

    monkeypatch.setattr(public_search, "lookup", lookup)
    result = public_search.institutions("上海交通大学计算机学院")
    assert result["items"][0]["exact"]
    assert result["items"][0]["id"] == "I183067930"


def test_shared_orcid_does_not_share_checked_department(monkeypatch):
    def author(id_, orcid, topic):
        return {"id": "https://openalex.org/" + id_, "display_name": "Xie Chen", "orcid": orcid,
                "topics": [{"display_name": topic}], "works_count": 15, "cited_by_count": 40}

    orcid = "0000-0001-7423-617X"
    rows = [author("A5101293966", orcid, "Distributed Control"),
            author("A5100329117", "https://orcid.org/" + orcid, "Speech and Audio Processing"),
            author("A123", None, "Software Engineering")]
    monkeypatch.setattr(public_search, "lookup", lambda *args, **kwargs: (rows, len(rows)))
    first, duplicate, other = public_search.authors("Xie Chen", "I183067930", "")["items"]
    assert first["id"] == "A5100329117"
    assert first["checked_profile"]["institution"] == "上海交通大学"
    assert first["checked_profile"]["department"] == "计算机学院"
    assert first["shared_orcid"] and duplicate["shared_orcid"]
    assert "checked_profile" not in duplicate
    assert "checked_profile" not in other and not other["shared_orcid"]


def test_paper_example_checks_institution_on_the_same_author(monkeypatch):
    def authorship(author_id, institution_id):
        return {"author": {"id": f"https://openalex.org/{author_id}"},
                "institutions": [{"id": f"https://openalex.org/{institution_id}"}]}

    target = authorship("A5100329117", "I183067930")
    unscoped = [authorship("A5100329117", "I234"), authorship("A123", "I183067930")]
    fields = {"title": "Paper", "publication_year": 2025}
    rows = [dict(fields, id="https://openalex.org/W123", authorships=unscoped),
            dict(fields, id="https://openalex.org/W456", authorships=[target])]
    monkeypatch.setattr(public_search, "lookup", lambda *args, **kwargs: (rows, len(rows)))
    examples = public_search.search("/api/examples", {"id": ["A5100329117"], "institution": ["I183067930"]})
    assert examples["items"] == [{"id": "W456", "title": "Paper", "year": 2025}]
