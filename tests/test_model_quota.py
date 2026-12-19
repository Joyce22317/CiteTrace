from citation_audit.config import effective, load_env, models
from citation_audit.llm import LLM
from citation_audit.quota import Quota
from citation_audit.state import State


def test_run_token_budget_reserves_pending_calls_and_settles_actual_usage(tmp_path, monkeypatch):
    from unittest.mock import Mock

    import pytest

    from citation_audit.config import Model
    from citation_audit.net import Unavailable
    from citation_audit.state import json_text

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    model = Model("compatible", "https://example.edu/v1", "fixture", "TEST_KEY", max_tokens=64)
    prompt, context = "Return JSON", {"passage": "citation"}
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": json_text(context)}]
    estimate = len(json_text(messages).encode("utf-8")) + model.max_tokens + 64
    response = Mock(status_code=200, headers={})
    response.json.return_value = {"usage": {"total_tokens": 31}, "choices": [{"message": {"content": '{"ok":true}'}}]}
    request = Mock(return_value=response)
    monkeypatch.setattr("citation_audit.llm.requests.post", request)
    cfg = effective({"scholar": {"name": "Test"}, "token_budget": estimate + 31})
    state = State(tmp_path / "run")
    pending = state.begin("body-pair", "agent_model", "pending", {"estimated_tokens": estimate})
    engine = LLM(state, {"verifier": model}, cfg)

    with pytest.raises(Unavailable, match="Token 预算"):
        engine.call("verifier", "evaluation", prompt, context, dict)
    request.assert_not_called()
    state.end(pending, "ok", {"usage": {"total_tokens": 31}})
    assert engine.call("verifier", "evaluation", prompt, context, dict) == {"ok": True}
    assert engine.call("verifier", "evaluation", prompt, context, dict) == {"ok": True}
    assert state.model_tokens_spent() == 62
    with pytest.raises(Unavailable, match="Token 预算"):
        engine.call("verifier", "another-pair", prompt, context, dict)
    request.assert_called_once()


def test_campus_environment_and_shared_role_quota(tmp_path, monkeypatch):
    for key in ("LLM_PROVIDER", "LLM_MODEL", "LLM_BASE_URL", "LLM_KEY_ENV", "LLM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-only")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    dotenv = tmp_path / ".env"
    dotenv.write_text("DEEPSEEK_BASE_URL=https://models.sjtu.edu.cn/api/v1\nDEEPSEEK_MODEL=deepseek-chat\n")
    for key in ("DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-reasoner")
    load_env(dotenv)
    cfg = effective({"scholar": {"name": "Test"}})
    selected = models(cfg)
    assert selected["body"].base_url == "https://models.sjtu.edu.cn/api/v1"
    assert selected["body"].model == "deepseek-chat"
    assert selected["body"].key_env == "DEEPSEEK_API_KEY"
    assert (selected["body"].rpm, selected["body"].tpm) == (10, 300000)
    controller = LLM(State(tmp_path / "run"), selected, cfg)
    assert controller.semaphores["identity"] is controller.semaphores["verifier"]
    assert controller.quotas["identity"].scope == controller.quotas["verifier"].scope


def test_persisted_rolling_quota_and_actual_token_settlement(tmp_path, monkeypatch):
    from citation_audit.config import Model
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    model = Model("compatible", "https://example.edu/v1", "fixture", "TEST_KEY",
                  rpm=2, tpm=500, weekly_tokens=2000)
    now = [1000000.0]
    monkeypatch.setattr("citation_audit.quota.time.time", lambda: now[0])
    monkeypatch.setattr("citation_audit.quota.time.sleep", lambda delay: now.__setitem__(0, now[0]+delay))
    first, other = Quota(model), Quota(model)
    reservation = first.reserve(420)
    first.settle(reservation, 80)
    other.reserve(400)
    assert 1000030.0 <= now[0] < 1000060.0
    other.reserve(10)
    assert now[0] >= 1000060.0



def test_reasoner_routes_final_content_without_private_payload(tmp_path, monkeypatch):
    from dataclasses import replace
    from unittest.mock import Mock
    from citation_audit.config import Model

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("TEST_DUAL_KEY", "fixture-key-not-logged")
    base = Model("compatible", "https://example.edu/v1", "fast-fixture", "TEST_DUAL_KEY")
    deep = replace(base, model="judge-fixture")
    response = Mock(status_code=200, headers={})
    response.json.return_value = {
        "model": "judge-fixture", "usage": {"total_tokens": 31},
        "choices": [{"message": {"reasoning_content": "do not persist",
                                  "provider_specific_fields": {"reasoning": "also private"},
                                  "content": [{"type": "reasoning", "text": "private part"},
                                              {"type": "text", "text": '{"ok":true}'}]}}],
    }
    request = Mock(return_value=response)
    monkeypatch.setattr("citation_audit.llm.requests.post", request)
    s = State(tmp_path / "run")
    engine = LLM(s, {"verifier": base, "verifier_reasoner": deep}, effective({"scholar": {"name": "Test"}}))
    assert engine.call("verifier", "pair", "json", {"routing_reason": "grouped quote"}, dict) == {"ok":True}
    assert request.call_args.kwargs["json"]["model"] == "judge-fixture"
    assert engine.semaphores["verifier"] is engine.semaphores["verifier_reasoner"]
    row = s.records("action")[0]
    assert row["kind"] == "verifier_model" and row["data"]["model_role"] == "verifier_reasoner"
    data = s.read(row["result"]["snapshot"])
    assert b"private" not in data and b"reasoning_content" not in data and b"fixture-key" not in data
