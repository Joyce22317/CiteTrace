"""Bounded browser jobs for the existing CLI audit engine."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from time import time
from urllib.parse import urlsplit
from uuid import uuid4

from .config import effective

PROJECT = Path(__file__).resolve().parents[1]
JOBS = Path(tempfile.mkdtemp(prefix="citetrace-audits-"))
LOCK = threading.Lock()
TIME_LIMIT = 30 * 60
RETENTION = 24 * 60 * 60
SERVICES = {
    "sjtu": ("deepseek", "https://models.sjtu.edu.cn/api/v1", "deepseek-chat", "deepseek-reasoner"),
    "deepseek": ("deepseek", "https://api.deepseek.com", "deepseek-chat", ""),
    "openai": ("openai", "https://api.openai.com/v1", "gpt-4.1-mini", ""),
    "minimax": ("compatible", "https://api.minimaxi.com/v1", "MiniMax-M3.1-Flash", ""),
}
EXPORTS = {
    "report.html", "evidence.json", "catalog.json", "coverage.json", "events.json", "actions.json",
    "failures.json", "verdicts.json", "model-usage.json", "revisions.json", "report-check.json",
    "effective-config.json", "identity-resolution.json", "prompts.json", "models.json",
}


class AuditBusy(Exception):
    pass


def submission(data):
    if not isinstance(data, dict):
        raise ValueError("请提交调查配置。")

    def string(field, maximum, required=True):
        value = data.get(field, "")
        if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
            raise ValueError(f"{field} 缺失或超出长度限制。")
        return value.strip()

    def number(field, minimum, maximum):
        value = data.get(field)
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{field} 取值范围为 {minimum} 至 {maximum}。")
        return value

    def credential(field, required=True):
        value = string(field, 1024, required)
        if value and not re.fullmatch(r"[!-~]+", value):
            raise ValueError(f"{field} 的密钥格式有误。")
        return value

    source = string("source", 30)
    scholar = {"name": string("name", 160), "aliases": [string("author_name", 160)],
               "affiliation": string("affiliation", 160)}
    if homepage := string("homepage", 400, required=False):
        url = urlsplit(homepage)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.port not in {None, 443}:
            raise ValueError("主页需要使用标准 HTTPS 链接。")
        scholar["homepage"] = homepage
    orcid = string("orcid", 45, required=False)
    if orcid:
        if not re.fullmatch(r"(?:https://orcid\.org/)?\d{4}-\d{4}-\d{4}-\d{3}[\dX]", orcid):
            raise ValueError("ORCID 格式有误。")
        scholar["orcid"] = orcid
    if source == "openalex":
        author = string("author_id", 20)
        if not re.fullmatch(r"A[1-9]\d{0,18}", author):
            raise ValueError("请先确认有效的 OpenAlex 作者。")
        scholar["openalex_id"] = author
    elif source == "semantic_scholar":
        author = string("s2_id", 20, required=not orcid)
        if author:
            if not re.fullmatch(r"\d{1,20}", author):
                raise ValueError("Semantic Scholar 作者编号有误。")
            scholar["s2_id"] = author
    service = SERVICES.get(string("service", 20))
    if not service:
        raise ValueError("请选择支持的模型服务。")
    provider, address, default_model, reasoner = service
    model = string("model", 100, required=False) or default_model
    if not re.fullmatch(r"[a-zA-Z0-9_.:-]+", model):
        raise ValueError("模型名称格式有误。")
    model_key = credential("model_key")
    tavily_key = credential("tavily_key", required=False) or os.getenv("TAVILY_API_KEY", "")
    if not tavily_key:
        raise ValueError("请提供 Tavily API Key 以检索官方身份来源。")
    model_budget = number("model_budget", 8, 120)
    settings = effective({
        "scholar": scholar, "source": source, "focus": string("focus", 800, required=False),
        "work_years": [number("work_from", 1800, 2100), number("work_to", 1800, 2100)],
        "citation_years": [number("cite_from", 1800, 2100), number("cite_to", 1800, 2100)],
        "representative_rule": string("representative_rule", 30), "candidate_rule": string("candidate_rule", 30),
        "representatives": number("representatives", 1, 3), "publication_scan": 70,
        "candidates_per_work": number("candidates_per_work", 1, 6), "candidate_scan": 35,
        "model_budget": model_budget, "verifier_reserve": number("verifier_reserve", 1, 30),
        "tool_budget": number("tool_budget", 8, 240), "network_budget": number("network_budget", 10, 260),
        "max_steps": number("max_steps", 3, 24), "body_max_steps": number("max_steps", 3, 24),
        "identity_candidates": 8, "identity_min_authors": 6, "official_search": True,
        "concurrency": 2, "timeout": 12,
        "models": {"default": {"provider": provider, "base_url": address, "model": model,
                               "key_env": "PUBLIC_AUDIT_LLM_KEY", "timeout": 45, "max_retries": 1}},
        "routing": {"reasoner_model": reasoner, "enabled": bool(reasoner), "timeout": 85},
    })
    # Isolate per-request model environment from both the service and the local research station.
    names = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA",
             "OPENALEX_API_KEY", "SEMANTIC_SCHOLAR_API_KEY"}
    env = {key: value for key, value in os.environ.items() if key.upper() in names}
    env.update(PUBLIC_AUDIT_LLM_KEY=model_key, TAVILY_API_KEY=tavily_key,
               CITETRACE_PUBLIC_WORKER="1", PYTHONPATH=str(PROJECT), PYTHONIOENCODING="utf-8")
    return settings, env


def execute(directory, env):
    state = directory / "status.json"
    try:
        result = subprocess.run(
            [sys.executable, "-m", "citation_audit", "run", "--config", "input.json", "--output", "result"],
            env=env, cwd=directory, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=TIME_LIMIT, check=False,
        )
        if result.returncode == 0 and (directory / "result" / "report-check.json").is_file():
            status = {"status": "complete"}
        else:
            status = {"status": "failed", "message": "调查中止。请检查身份线索、服务凭据及已生成的过程记录。"}
    except subprocess.TimeoutExpired:
        status = {"status": "failed", "message": "调查超过线上运行时限。可缩小核查范围后重试。"}
    except OSError:
        status = {"status": "failed", "message": "服务暂时无法启动调研任务。"}
    pending = directory / "status.tmp"
    pending.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
    pending.replace(state)


def start(data):
    config, env = submission(data)
    with LOCK:
        for directory in JOBS.iterdir():
            marker = directory / "status.json"
            if not marker.exists():
                raise AuditBusy("当前已有调查正在运行，请稍后提交。")
            if time() - marker.stat().st_mtime > RETENTION:
                shutil.rmtree(directory)
        id_ = uuid4().hex
        directory = JOBS / id_
        directory.mkdir()
        (directory / "input.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        threading.Thread(target=execute, args=(directory, env), daemon=True).start()
        return id_


def audit_path(token):
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise FileNotFoundError
    directory = JOBS / token
    if not directory.is_dir():
        raise FileNotFoundError
    marker = directory / "status.json"
    if marker.exists() and time() - marker.stat().st_mtime > RETENTION:
        raise FileNotFoundError
    return directory


def status(token):
    directory = audit_path(token)
    marker = directory / "status.json"
    result = directory / "result"
    if marker.is_file():
        state = json.loads(marker.read_text(encoding="utf-8"))
        state["files"] = [name for name in sorted(EXPORTS) if (result / name).is_file()]
        if (result / "original" / "report.html").is_file():
            state["files"].append("original/report.html")
        if state["status"] == "failed" and (result / "events.json").is_file():
            with (result / "events.json").open(encoding="utf-8") as events:
                blocked = next((entry for entry in reversed(json.load(events)) if entry["kind"] == "catalog_blocked"), None)
            if blocked:
                state["message"] = blocked["data"]["reason"]
        return state
    return {"status": "running", "phase": "分析引用语境与身份" if (result / "catalog.json").is_file() else "核对作者与筛选文献"}


def artifact(token, name):
    root = audit_path(token) / "result"
    if name.startswith("original/"):
        root = root / "original"
        name = name.removeprefix("original/")
    if name not in EXPORTS and not re.fullmatch(r"snapshots/[a-f0-9]{64}\.(?:html|pdf|json)", name):
        raise FileNotFoundError
    path = root / name
    return path.read_bytes(), path.suffix
