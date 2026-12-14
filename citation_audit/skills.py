from __future__ import annotations

from pathlib import Path
import re

from .state import stable_id


def load_citation_attribution():
    path = Path(__file__).resolve().parents[1] / "SKILLS.md"
    instructions = path.read_text(encoding="utf-8").strip()
    if not instructions:
        raise ValueError("SKILLS.md 缺少正文归因技能内容")
    return {"id": "citation-attribution", "version": stable_id("skill", instructions),
            "instructions": instructions}


def citation_attribution_triggers(evidence):
    triggers = {}
    for item in evidence:
        if item.get("grouped"):
            triggers.setdefault("grouped_citation", []).append(item["id"])
        if re.search(r"(?<!\d)(?:19|20)\d{2}[a-z]\b", item.get("marker") or "", re.I):
            triggers.setdefault("author_year_suffix", []).append(item["id"])
        if item.get("named_reference"):
            triggers.setdefault("named_reference", []).append(item["id"])
    return triggers
