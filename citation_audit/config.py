from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit


DEFAULTS = {
    "source": "openalex",
    "work_years": [2015, 2026],
    "citation_years": [2015, 2026],
    "representatives": 2,
    "candidates_per_work": 5,
    "candidate_scan": 35,
    "publication_scan": 120,
    "representative_rule": "most_cited",
    "candidate_rule": "open_then_cited",
    "identity_candidates": 10,
    "identity_min_authors": 10,
    "identity_exclude_author_ids": [],
    "max_steps": 17,
    "body_max_steps": 24,
    "tool_budget": 380,
    "model_budget": 300,
    "verifier_reserve": 30,
    "network_budget": 600,
    "concurrency": 4,
    "timeout": 18,
    "official_domains": [],
    "official_search": True,
}
BASES = {"deepseek": "https://api.deepseek.com", "openai": "https://api.openai.com/v1"}


@dataclass(frozen=True)
class Model:
    provider: str
    base_url: str
    model: str
    key_env: str
    temperature: float = 0.1
    max_tokens: int = 2048
    timeout: float = 55
    max_retries: int = 2
    json_mode: bool = False
    concurrency: int = 4
    rpm: int = 0
    tpm: int = 0
    weekly_tokens: int = 0
    thinking: str = ""

    @property
    def key(self):
        return os.getenv(self.key_env, "")

    def public(self):
        return asdict(self)


def load_env(path=Path(".env")):
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name and not name.startswith("#"):
                key = name.strip()
                cleaned = value.strip().strip("\"'")
                if key in {"DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL", "DEEPSEEK_API_KEY", "DEEPSEEK_REASONER_MODEL"}:
                    os.environ[key] = cleaned
                else:
                    os.environ.setdefault(key, cleaned)


def effective(value):
    config = DEFAULTS | value
    person = config.get("scholar", {})
    if not person.get("name"):
        raise ValueError("scholar.name is required")
    exclusions = config["identity_exclude_author_ids"]
    if not isinstance(exclusions, list) or any(not isinstance(value, str) or not value.strip() for value in exclusions):
        raise ValueError("identity_exclude_author_ids must be a list of author identifiers")
    focus = config.get("focus", "")
    if not isinstance(focus, str) or len(focus) > 800:
        raise ValueError("关注问题须为最多 800 字的文本")
    if config["source"] not in {"semantic_scholar", "openalex"}:
        raise ValueError("source must be semantic_scholar or openalex")
    if config["candidate_rule"] not in {"open_then_cited", "most_cited", "recent"}:
        raise ValueError("unknown candidate_rule")
    if config["representative_rule"] not in {"most_cited", "recent", "citation_impact"}:
        raise ValueError("unknown representative_rule")
    if config["representative_rule"] == "citation_impact":
        from .representative import impact_settings
        config["representative_impact"] = impact_settings(config.get("representative_impact", {}))
        evidence = config.get("representative_evidence", {})
        if not isinstance(evidence, dict) or any(not isinstance(v, dict) for v in evidence.values()):
            raise ValueError("representative_evidence must map paper IDs to reviewed evidence")
        for dimensions in evidence.values():
            if any(key not in {"github", "huggingface", "award"} or not isinstance(claims, list)
                   or any(not isinstance(claim, dict) for claim in claims) for key, claims in dimensions.items()):
                raise ValueError("representative evidence dimensions must contain lists of claims")
            for claims in dimensions.values():
                for claim in claims:
                    downstream = claim.get("downstream", [])
                    if not isinstance(downstream, list) or any(not isinstance(item, dict) for item in downstream):
                        raise ValueError("downstream evidence must be a list of claims")
    for field in ("work_years", "citation_years"):
        years = config[field]
        if len(years) != 2 or not all(isinstance(y, int) for y in years) or years[0] > years[1]:
            raise ValueError(f"invalid {field}")
    for field, default in DEFAULTS.items():
        minimum = 0 if field == "identity_min_authors" else 1
        if type(default) is int and (type(config[field]) is not int or config[field] < minimum):
            raise ValueError(f"{field} must be an integer greater than or equal to {minimum}")
    if config["verifier_reserve"] >= config["model_budget"]:
        raise ValueError("verifier_reserve must be smaller than model_budget")
    for layer in config.get("models", {}).values():
        if "api_key" in layer or "key" in layer:
            raise ValueError("put credentials in environment variables, configure only key_env")
    return config


def models(config):
    result = {}
    common = config.get("models", {}).get("default", {})
    for role in ("body", "identity", "verifier"):
        settings = common | config.get("models", {}).get(role, {})
        def option(key, default=None, convert=str):
            val = os.getenv(f"LLM_{role.upper()}_{key.upper()}")
            if val is None:
                val = settings.get(key, os.getenv(f"LLM_{key.upper()}", default))
            return convert(val) if val is not None else None

        inferred = "deepseek" if os.getenv("DEEPSEEK_BASE_URL") else "compatible"
        provider = option("provider", inferred)
        prefix = provider.upper()
        model = option("model", os.getenv(f"{prefix}_MODEL", ""))
        if not model:
            continue
        base = option("base_url", os.getenv(f"{prefix}_BASE_URL", BASES.get(provider, ""))).rstrip("/")
        parsed = urlsplit(base)
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(f"invalid base URL for {role}")
        if parsed.scheme != "https" and not (
            parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError(f"unsafe base URL for {role}")
        key_env = option("key_env", {"openai": "OPENAI_API_KEY",
                         "deepseek": "DEEPSEEK_API_KEY"}.get(provider, "LLM_API_KEY"))
        if os.getenv(f"LLM_{role.upper()}_API_KEY"):
            key_env = f"LLM_{role.upper()}_API_KEY"
        elif os.getenv("LLM_API_KEY") and "key_env" not in settings and "LLM_KEY_ENV" not in os.environ:
            key_env = "LLM_API_KEY"
        campus = parsed.hostname == "models.sjtu.edu.cn"
        def quota(name, maximum):
            value = option(name, maximum if campus else 0, int)
            if value < 0:
                raise ValueError(f"invalid {name} for {role}")
            return min(value or maximum, maximum) if campus else value

        concurrency = option("concurrency", min(2, config["concurrency"]) if campus else config["concurrency"], int)
        if concurrency < 1:
            raise ValueError(f"invalid concurrency for {role}")
        result[role] = Model(
            provider, base, model, key_env, option("temperature", 0.1, float),
            option("max_tokens", 2048, int), option("timeout", 55, float),
            option("max_retries", 2, int),
            option("json_mode", provider in BASES and not campus, lambda v: str(v).lower() in {"true", "1", "yes"}),
            min(2, concurrency) if campus else concurrency,
            quota("rpm", 10),
            quota("tpm", 300_000),
            quota("weekly_tokens", 1_000_000_000),
            option("thinking", ""),
        )
    for role, main in list(result.items()):
        routing = config.get("routing", {})
        name = (os.getenv("LLM_REASONER_MODEL") or routing.get("reasoner_model")
                or os.getenv(f"{main.provider.upper()}_REASONER_MODEL"))
        if not name or routing.get("enabled") is False:
            continue
        result[f"{role}_reasoner"] = replace(
            main, model=name,
            max_tokens=int(os.getenv("LLM_REASONER_MAX_TOKENS", routing.get("max_tokens", 4096))),
            timeout=float(os.getenv("LLM_REASONER_TIMEOUT", routing.get("timeout", 120))),
            json_mode=str(routing.get("json_mode", False)).lower() in {"true", "1", "yes"},
            thinking=str(routing.get("thinking", "")),
        )
    return result


def read_config(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def validate_scholar(person):
    if not any(person.get(key) for key in ("affiliation", "homepage", "orcid", "openalex_id", "s2_id", "identity_dois")):
        raise ValueError("请提供机构、主页、ORCID、作者 ID 或代表作 DOI 作为消歧线索")
