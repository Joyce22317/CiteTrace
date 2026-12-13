from unittest.mock import Mock

import pymupdf

from citation_audit.fulltext import Fulltext, locate, parse, public_versions
from citation_audit.net import Unavailable


def test_reference_formats_and_suffix():
    target = {"title": "Structured Representation Learning", "year": 2021,
              "authors": [{"name": "Lu Chen"}]}
    text = ("We use Chen et al. [2021b] and compare [2; 6−9]. Ignore Chen et al. [2021a].\n"
            "VIII. REFERENCES:\n[ 7 ] L. Chen. 2021b. Structured Representation Learning.")
    spans = locate({"pages": [text]}, target)
    assert [s["marker"] for s in spans] == ["Chen et al. [2021b]", "[2; 6−9]"]
    assert spans[1]["grouped"]


def test_repository_links_survive_unavailable_index():
    net = Mock()
    net.json.side_effect = Unavailable("HTTP 429")
    work = {"doi": "10.18653/v1/P19-1234", "title": "Test", "arxiv": "1901.00001v2"}
    assert Fulltext(Mock(), net).alternatives(work, "task") == [
        "https://aclanthology.org/P19-1234.pdf", "https://arxiv.org/pdf/1901.00001v2",
        "https://arxiv.org/html/1901.00001v2"]
    assert public_versions({"doi":"10.48550/arXiv.2301.12345"})[0].endswith("/2301.12345")


def test_long_document_keeps_original_page_numbers():
    with pymupdf.open() as pdf:
        for _ in range(181):
            pdf.new_page()
        pdf[-1].insert_text((45, 60), "References")
        result = parse(pdf.tobytes(), "https://example.org/test.pdf")
    assert len(result["pages"]) == 181 and "References" in result["pages"][-1]


def test_cover_requires_title_and_author_on_next_page():
    from citation_audit.fulltext import heading_matches
    work = {"title": "Structured Representation Learning", "authors": [{"name": "Jane Example"}]}
    doc = {"kind": "pdf", "title": "", "pages": ["Repository", work["title"] + " Jane Example"]}
    assert heading_matches(work, doc, "https://example.org/paper.pdf")
    doc["pages"][1] = work["title"] + " Other Author"
    assert not heading_matches(work, doc, "https://example.org/paper.pdf")


def test_html_snapshot_survives_wrong_or_corrupt_linked_pdf():
    html = b"""<meta name="citation_pdf_url" content="/file.pdf">
    <article><h1>Learning from Examples</h1><p>Jane Example</p>
    <p>We apply the baseline [7].</p><h5>References</h5>
    <div role="doc-biblioentry">[7] <p>Lu Chen. 2021. Structured Representation Learning.</p></div>
    </article>"""
    url = "https://example.org/paper"
    work = {"id":"W1", "title":"Learning from Examples", "authors":[{"name":"Jane Example"}]}
    target = {"title":"Structured Representation Learning", "year":2021, "authors":[{"name":"Lu Chen"}]}
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((30, 60), "Another document")
        wrong = pdf.tobytes()
    for data in [wrong, b"%PDF-invalid"]:
        state, net = Mock(), Mock()
        state.read.side_effect = {"landing":html, "wrong":data}.__getitem__
        net.get.side_effect = [(html, {"url":url, "snapshot":"landing"}),
                               (data, {"url":"https://example.org/file.pdf", "snapshot":"wrong"})]
        source = Fulltext(state, net)
        version = source.fetch(work, url, "T")
        assert (version["url"], version["snapshot"], version["format"]) == (url, "landing", "html")
        doc = source.open_snapshot(version)
        assert doc["pages"][0].count(target["title"]) == 1
        assert [x["marker"] for x in locate(doc, target)] == ["[7]"]
        state.event.assert_called_once()
