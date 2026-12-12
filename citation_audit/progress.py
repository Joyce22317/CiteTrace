"""Read a consistent progress snapshot from an active audit."""
import json
import sqlite3
from contextlib import closing

from .verify import positive


def read_progress(directory):
    cfg = json.loads((directory / "effective-config.json").read_text(encoding="utf-8"))
    snapshot = {"id":directory.name,"name":cfg["scholar"]["name"],"affiliation":cfg["scholar"].get("affiliation"),
                "time":(directory/"effective-config.json").stat().st_mtime,
                "counts":dict(pairs=0,fulltext=0,located=0,approved=0,positive=0,finished=0,tasks=0),
                "report":None,"status":"waiting","activity":[]}
    if (directory/"state.sqlite3").exists():
        uri = (directory/"state.sqlite3").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("BEGIN")
            catalog=db.execute("SELECT data FROM catalog WHERE id='result'").fetchone()
            if catalog:
                snapshot["counts"]["pairs"]=len(json.loads(catalog[0])["pairs"])
                snapshot["status"]="catalog"
            tasks=[json.loads(x[0]) for x in db.execute("SELECT data FROM task")]
            verdicts={x:json.loads(y) for x,y in db.execute("SELECT id,data FROM verdict")}
            counts=snapshot["counts"]
            counts["tasks"]=len(tasks)
            for t in tasks:
                counts["finished"]+=t["status"] in {"done","stopped"}
                if t["role"]!="body":
                    continue
                counts["fulltext"]+=bool(t.get("versions"))
                counts["located"]+=bool(t.get("evidence_ids"))
                verdict=verdicts.get(t.get("approved"))
                if verdict and t["status"]=="done":
                    counts["approved"]+=1
                    counts["positive"]+=positive(verdict)
            if tasks:
                snapshot["status"]="running" if counts["finished"]<len(tasks) else "processing"
            for seq,kind,data in db.execute(
                """SELECT seq,kind,data FROM event WHERE kind IN
                ('tool_result','verdict','model_blocked','catalog_blocked','run_started','step_budget_exhausted')
                ORDER BY seq DESC LIMIT 6"""
            ):
                val=json.loads(data)
                snapshot["activity"].append({"seq":seq,"kind":kind,
                   "message":val.get("tool") or val.get("decision") or val.get("reason") or ""})
            if any(e["kind"]=="catalog_blocked" for e in snapshot["activity"]) and not catalog:
                snapshot["status"]="failed"
    if (directory/"report-check.json").exists() and (directory/"report.html").exists():
        snapshot["status"]="complete"
    return snapshot
