import json
from citation_audit.portrait import commons_photo, source_photo, portraits
from citation_audit.net import Unavailable


def test_conflicting_profiles_skip_image():
    def read(url, params=None):
        assert params
        return json.dumps({"results": {"bindings": [
            {"person": {"value": key}, "image": {"value": "FilePath/sample.jpg"}}
            for key in ("Q1", "Q2")]}})
    assert commons_photo("0000-0002-7481-0810", read) is None
    assert commons_photo(None, read) is None


def test_profile_requires_unique_matching_photo():
    page = "https://faculty.example/profile"
    body = b'<title>Sam Chen</title><img src="/a.jpg" alt="Sam Chen">'
    assert source_photo(body, page, ["Sam Chen"]) == "https://faculty.example/a.jpg"
    assert source_photo(body, page, ["Other"]) is None
    assert source_photo(body + b'<img src="/b.jpg" alt="Sam Chen">', page, ["Sam Chen"]) is None


def test_no_portrait_on_exhausted_budget():
    class Offline:
        def get(self, *args, **kwargs):
            raise Unavailable("budget")
        def event(self, *args, **kwargs):
            pass
    identity = {"person":{"name":"Example"}, "record":{"orcid":"0000-0002-7481-0810"}}
    assert portraits(Offline(), Offline(), identity, []) == {}


def test_topics_count_eligible_works_once():
    from citation_audit.portrait import frequencies, topics
    rows = [{"status": status, "work": {"topics": labels}} for status, labels in [
        ("纳入", ["A", "A", "B"]), ("超出核查上限", ["A"]),
        ("版本归并", ["B"]), ("超出配置的研究范围", ["C"])]]
    assert frequencies(rows) == (2, [("A", 2), ("B", 1)])
    assert topics(rows).count("<circle ") == 2
    assert "数据库未提供" in topics([{"status": "纳入", "work": {}}])
