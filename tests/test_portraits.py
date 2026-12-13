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


def test_topic_panels_separate_publications_from_unique_citations():
    from bs4 import BeautifulSoup
    from citation_audit.portrait import topic_panels
    work = {"id":"W1", "topics":["Topic Modeling", "Topic Modeling"]}
    citation = {"id":"W2", "topics":["Computer Science"]}
    data = {"publication_rows":[{"status":"超出配置的研究范围", "work":work}],
            "pairs":[{"citing":citation}, {"citing":citation}, {"citing":{"id":"W3"}}]}
    doc = BeautifulSoup(topic_panels(data), "html.parser")
    assert doc.select_one("#topics p b").text == "1 篇发表论文"
    assert doc.select_one("#topics .topicgrid li b").text == "1 篇"
    assert doc.select_one("#impact-topics p b").text == "2 篇施引论文"
    assert "1 篇未标注" in doc.select_one("#impact-topics small").text
    assert "计算机科学" in doc.select_one("#impact-topics li").text


def test_official_chen_list_and_sample_photos():
    from bs4 import BeautifulSoup
    from citation_audit.portrait import topic_panels, sample_portrait
    page = topic_panels({"publication_rows": [], "pairs": [],
                         "identity": {"author_id": "https://openalex.org/A5100605093"}}, True)
    soup = BeautifulSoup(page, "html.parser")
    links = soup.select("#chen-papers li a")
    assert len({a["href"] for a in links}) == len(links) == 95
    assert all(a["href"].startswith("https://x-lance.sjtu.edu.cn/") for a in links)
    assert sum(int(b.text.split()[0]) for b in soup.select("#topics .topicgrid li b")) == 95
    for key in ("A5023802054", "A5002971435", "A5036357902", "A5165945433"):
        data, url, credit = sample_portrait(key)
        assert data.startswith("data:image/jpeg") and url.startswith("https://")
    assert sample_portrait("unmatched") is None
