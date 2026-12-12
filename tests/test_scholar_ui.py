from unittest.mock import Mock

from scripts import scholar_ui


def test_custom_scholar_gets_evidence_search_defaults():
    cfg = scholar_ui.config_from({"name": "Example Scholar", "openalex_id": "A12345678",
                                 "representatives": 1, "candidates_per_work": 2})
    assert cfg["scholar"]["name"] == "Example Scholar"
    assert cfg["official_search"]
    assert cfg["identity_candidates"] >= cfg["identity_min_authors"] >= 6
    assert cfg["max_steps"] > cfg["identity_candidates"]


def test_ui_secret_is_only_sent_in_child_environment(tmp_path, monkeypatch):
    key = "test-only-credential"
    cfg = scholar_ui.config_from({"preset": "wang", "api_key": key, "base_url": "https://api.example.org/v1",
                                 "model": "chat-example", "reasoner_model": "judge-example"})
    assert key not in repr(cfg)
    assert cfg["models"]["default"]["base_url"] == "https://api.example.org/v1"
    assert cfg["routing"]["reasoner_model"] == "judge-example"
    child = Mock()
    monkeypatch.setattr(scholar_ui.subprocess, "Popen", child)
    monkeypatch.setattr(scholar_ui, "WORKERS", {})
    scholar_ui.launch(tmp_path, ["resume", str(tmp_path)], scholar_ui.api_key_from({"api_key": key}))
    assert key not in child.call_args.args[0]
    assert all(child.call_args.kwargs["env"][f"LLM_{role}_API_KEY"] == key
               for role in ("BODY", "IDENTITY", "VERIFIER"))
    assert key.encode() not in (tmp_path / "ui.log").read_bytes()
