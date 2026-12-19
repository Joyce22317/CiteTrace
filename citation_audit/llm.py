from __future__ import annotations

import json
import os
import re
import threading
import time
from email.utils import parsedate_to_datetime

import requests

from .net import Unavailable
from .quota import Quota
from .state import json_text, stable_id

REDACT_ENV = ("LLM_API_KEY", "MINIMAX_CN_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY",
              "TAVILY_API_KEY", "SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY", "LLM_BODY_API_KEY",
              "LLM_IDENTITY_API_KEY", "LLM_VERIFIER_API_KEY")


def safe_response(data, model):
    redacted = json_text(data)
    for key in {*REDACT_ENV, model.key_env}:
        token = os.getenv(key, "")
        if len(token) > 6:
            redacted = redacted.replace(token, "[REDACTED]")
    return redacted


def parse_object(raw):
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    if cleaned.startswith(chr(96) * 3):
        cleaned = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", cleaned, flags=re.I).strip()
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("JSON output must be an object")
    return data


def public_completion(data):
    """Retain final answers and usage without saving provider-specific reasoning."""
    result = {k: data[k] for k in ("id", "model", "created", "usage") if k in data}
    if isinstance(data.get("base_resp"), dict):
        result["base_resp"] = {"status_code": data["base_resp"].get("status_code", 0)}
    result["choices"] = []
    for choice in data.get("choices") or []:
        message = choice.get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content
                              if isinstance(p, dict) and p.get("type") in {"text", "output_text"}
                              and isinstance(p.get("text"), str))
        if isinstance(content, str):
            content = re.sub(r"<think>.*?(?:</think>|$)", "", content, flags=re.S | re.I).strip()
        else:
            content = ""
        result["choices"].append({"index": choice.get("index"), "finish_reason": choice.get("finish_reason"),
                                  "message": {"role": "assistant", "content": content}})
    return result


class LLM:
    def __init__(self, state, configs, run_config):
        self.state, self.models, self.run_config = state, configs, run_config
        self.quotas = {role: Quota(model) for role, model in configs.items()}
        self.auth_failed = set()
        limits = {}
        for role, quota in self.quotas.items():
            cap = configs[role].concurrency
            limits[quota.scope] = min(cap, limits.get(quota.scope, cap))
        shared = {key: threading.BoundedSemaphore(cap) for key, cap in limits.items()}
        self.semaphores = {role: shared[q.scope] for role, q in self.quotas.items()}

    def call(self, role, task, prompt, context, validate):
        reasoner = f"{role}_reasoner"
        model_role = reasoner if context.get("routing_reason") and reasoner in self.models else role
        model = self.models.get(model_role)
        if not model:
            raise Unavailable(f"未配置 {role} 模型")
        quota = self.quotas[model_role]
        if quota.scope in self.auth_failed:
            raise Unavailable("模型 HTTP 401，当前进程已暂停使用此凭据")
        prompt_id = stable_id("prompt", prompt)
        context_id = stable_id("context", context)
        kind = "verifier_model" if role == "verifier" else "agent_model"
        signature = stable_id("model", [role, task, prompt_id, context_id, model.public()])
        cached = self.state.cached(kind, signature)
        if cached:
            try:
                self.state.read(cached["snapshot"])
                return validate(cached["object"])
            except (ValueError, OSError):
                self.state.event(task, "model_cache_invalid", call=signature)
        invalid_outputs = set()
        correction = ""
        token_limit = self.run_config.get("token_budget")
        for attempt in range(model.max_retries+1):
            messages = [{"role": "system", "content": prompt},
                        {"role": "user", "content": json_text(context)}]
            if attempt:
                messages.append({"role": "user", "content": "重新返回一个符合契约的 JSON 对象。不要写代码围栏或额外文本。" + correction})
            estimate = len(json_text(messages).encode("utf-8")) + model.max_tokens + 64
            limit = self.run_config["model_budget"]
            kinds = ("agent_model", "verifier_model")
            if kind == "agent_model":
                limit -= self.run_config["verifier_reserve"]
                kinds = ("agent_model",)
            with self.state.lock, self.state.db:
                if token_limit is not None:
                    self.state.db.execute("BEGIN IMMEDIATE")
                    if self.state.model_tokens_spent() + estimate > token_limit:
                        raise Unavailable("本次调查的 Token 预算不足以发起下一次模型请求")
                if kind == "agent_model":
                    used = self.state.db.execute(
                        "SELECT count(*) FROM action WHERE kind IN ('agent_model','verifier_model')").fetchone()[0]
                    if used >= self.run_config["model_budget"]:
                        raise Unavailable("模型全局预算耗尽")
                info = {"role": role, "model_role": model_role, "routing_reason": context.get("routing_reason"),
                        "model": model.public(), "prompt_id": prompt_id,
                        "context_id": context_id, "context": context, "attempt": attempt+1,
                        "estimated_tokens": estimate}
                action = self.state.begin(task, kind, signature, info, (kinds, limit))
            if not action:
                raise Unavailable("该模型分阶段预算耗尽")
            data = {"model": model.model, "messages": messages, "temperature": model.temperature,
                    "max_tokens": model.max_tokens}
            if model.json_mode:
                data["response_format"] = {"type": "json_object"}
            if model.thinking in {"enabled", "disabled"}:
                data["thinking"] = {"type": model.thinking}
            headers = {"Authorization": f"Bearer {model.key}"} if model.key else {}
            result = {"estimated_tokens": 0}
            content = None
            status = None
            delay = 0
            reservation = None
            usage = None
            backoff = 0
            try:
                with self.semaphores[model_role]:
                    if quota.scope in self.auth_failed:
                        raise Unavailable("模型 HTTP 401，当前进程已暂停使用此凭据")
                    reservation = quota.reserve(estimate)
                    result["estimated_tokens"] = estimate
                    response = requests.post(model.base_url + "/chat/completions", headers=headers,
                                             json=data, timeout=model.timeout, allow_redirects=False)
                    if response.status_code == 401:
                        self.auth_failed.add(quota.scope)
                status = response.status_code
                retry_after = response.headers.get("Retry-After", "")
                if retry_after:
                    try:
                        delay = max(0, float(retry_after) if retry_after.isdigit()
                                    else parsedate_to_datetime(retry_after).timestamp() - time.time())
                    except (ValueError, TypeError, OverflowError):
                        pass
                if status == 429:
                    backoff = max(delay, min(60, 6 * 2**attempt))
                    self.quotas[role].settle(reservation, delay=backoff)
                result["http_status"] = status
                if status != 200:
                    raise Unavailable(f"模型 HTTP {status}")
                response_data = public_completion(response.json())
                raw = safe_response(response_data, model)
                result["snapshot"] = self.state.save(raw.encode(), "json")
                sanitized = json.loads(raw)
                result["usage"] = sanitized.get("usage") or {}
                usage = result["usage"].get("total_tokens")
                result["model"] = sanitized.get("model", model.model)
                code = sanitized.get("base_resp", {}).get("status_code", 0)
                if code:
                    raise Unavailable(f"模型服务错误码 {code}")
                choice = sanitized["choices"][0]
                if choice.get("finish_reason") == "length":
                    raise Unavailable("模型输出达到 Token 上限")
                content = choice["message"]["content"]
                result["object"] = validate(parse_object(content or ""))
                self.state.end(action, "ok", result)
                return result["object"]
            except (requests.RequestException, Unavailable, KeyError, IndexError, TypeError, ValueError) as exc:
                result["reason"] = str(exc) if isinstance(exc, Unavailable) else type(exc).__name__
                if status == 200 and isinstance(exc, (ValueError, KeyError, TypeError)):
                    detail = str(exc)[:160] if isinstance(exc, ValueError) else type(exc).__name__
                    result["validation_error"] = detail
                    correction = "校验未通过，请检查证据编号、字段类型和原文连续性。"
                    if detail.startswith("finding E-") or detail.startswith("certification"):
                        correction += detail
                    failure = (stable_id("invalid", content) if content else None, detail)
                    if failure[0] and failure in invalid_outputs:
                        self.state.end(action, "error", result)
                        raise Unavailable("重复输出未通过校验") from None
                    invalid_outputs.add(failure)
                self.state.end(action, "error", result)
                if quota.scope in self.auth_failed or attempt >= model.max_retries or (
                        status and status not in {200, 408, 429, 500, 502, 503, 504}):
                    raise Unavailable(result["reason"]) from None
                if not backoff:
                    time.sleep(max(delay, min(2**attempt, 5)))
                elif reservation is None:
                    time.sleep(backoff)
            finally:
                self.quotas[role].settle(reservation, usage)
        raise Unavailable("模型调用失败")
