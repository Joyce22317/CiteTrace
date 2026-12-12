"""Local browser UI for the citation-audit CLI."""
import argparse
import json
import mimetypes
import os
import re
import sqlite3
import subprocess
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from citation_audit.config import effective
from citation_audit.verify import positive

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
ASSETS = Path(__file__).with_name("scholar_ui.html")
VALID = re.compile(r"^[\w-]{1,100}$", re.UNICODE)
PRESETS = {"wang":"sjtu_rui_wang.json","chen":"sjtu_lu_chen.json","yu":"sjtu_kai_yu.json"}
WORKERS = {}
LOCK = threading.Lock()
REPORTS = {
    "research": ROOT / "output/sjtu-学术影响力调研报告.html",
    "batch": ROOT / "output/sjtu-final-20261211.html",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def describe(directory):
    cfg = read(directory / "effective-config.json")
    snapshot = {"id":directory.name,"name":cfg["scholar"]["name"],"affiliation":cfg["scholar"].get("affiliation"),
                "time":(directory/"effective-config.json").stat().st_mtime,
                "counts":dict(pairs=0,fulltext=0,located=0,approved=0,positive=0,finished=0,tasks=0),
                "report":None,"status":"waiting","activity":[]}
    if (directory/"state.sqlite3").exists():
        uri = (directory/"state.sqlite3").as_uri() + "?mode=ro"
        with sqlite3.connect(uri,uri=True,timeout=2) as db:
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
        snapshot["report"]=f"/runs/{directory.name}/report.html"
        snapshot["status"]="complete"
    with LOCK:
        worker=WORKERS.get(directory.name)
        if worker:
            exit_code=worker.poll()
            if exit_code is None:
                snapshot["status"]="running"
            elif exit_code:
                snapshot["status"]="failed"
    return snapshot


def config_from(body):
    if not isinstance(body,dict):
        raise ValueError("输入格式无效")
    preset=body.get("preset")
    cfg=read(ROOT/"configs"/PRESETS.get(preset,"custom_scholar.json"))
    if preset not in PRESETS:
        fields={"name":"name","affiliation":"affiliation","homepage":"homepage","openalex_id":"openalex_id","orcid":"orcid"}
        scholar={key:str(body.get(field,"")).strip()[:400] for field,key in fields.items() if body.get(field)}
        scholar["aliases"]=[x.strip() for x in str(body.get("alias","")).split(",") if x.strip()][:8]
        if not scholar.get("name") or not any(scholar.get(k) for k in ("affiliation","homepage","openalex_id","orcid")):
            raise ValueError("请输入姓名，并提供机构、主页、OpenAlex ID 或 ORCID")
        cfg["scholar"]=scholar
        cfg["models"]={"default":{"provider":"deepseek","thinking":"disabled","json_mode":True,"max_tokens":1800}}
    for key,bounds in {"representatives":(1,8),"candidates_per_work":(1,60)}.items():
        if key in body:
            val=body[key]
            if type(val) is not int or not bounds[0]<=val<=bounds[1]:
                raise ValueError(f"超出允许的核查范围 {bounds[0]}–{bounds[1]}")
            cfg[key]=val
    keywords = [term.strip()[:80] for term in str(body.get("keywords", "")).split(",") if term.strip()]
    if keywords:
        cfg["work_keywords"] = keywords[:10]
    base_url = str(body.get("base_url") or "").strip()
    model = str(body.get("model") or "").strip()
    reasoner = str(body.get("reasoner_model") or "").strip()
    if any(len(value) > 256 for value in (base_url, model, reasoner)):
        raise ValueError("模型服务设置过长")
    if base_url:
        parsed = urlsplit(base_url)
        if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or (
            parsed.scheme != "https" and not (
                parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            )
        ):
            raise ValueError("请输入不含凭据的 HTTPS Base URL，本地服务可使用 HTTP")
        if not model and parsed.hostname != "models.sjtu.edu.cn":
            raise ValueError("自定义模型服务需要填写聊天模型名称")
        layer = cfg.setdefault("models", {}).setdefault("default", {})
        layer.update(base_url=base_url, provider="deepseek" if parsed.hostname == "models.sjtu.edu.cn" else "compatible")
        if layer["provider"] == "compatible":
            layer.update(thinking="",json_mode=False)
    if model:
        cfg.setdefault("models", {}).setdefault("default", {})["model"] = model
    if reasoner:
        cfg.setdefault("routing", {})["reasoner_model"] = reasoner
    pairs=cfg["representatives"]*cfg["candidates_per_work"]
    cfg["candidate_scan"]=max(cfg["candidate_scan"],cfg["candidates_per_work"])
    cfg["model_budget"]=max(cfg["model_budget"],pairs*(cfg["max_steps"]*3+8))
    cfg["verifier_reserve"]=max(cfg["verifier_reserve"],pairs*4)
    cfg["tool_budget"]=max(cfg["tool_budget"],pairs*(cfg["max_steps"]*2+4))
    cfg["network_budget"]=max(cfg["network_budget"],pairs*max(18,6+5*cfg.get("identity_min_authors",0)))
    return effective(cfg)


def api_key_from(data):
    if not isinstance(data,dict) or not isinstance(data.get("api_key",""),str):
        raise ValueError("输入格式无效")
    key = data.get("api_key","").strip()
    if len(key) > 1024 or any(not 33 <= ord(c) <= 126 for c in key):
        raise ValueError("API Key 格式无效")
    return key


def launch(directory,args,api_key=""):
    env = os.environ.copy()
    if api_key:
        env.setdefault("DEEPSEEK_BASE_URL","https://models.sjtu.edu.cn/api/v1")
        env.setdefault("DEEPSEEK_MODEL","deepseek-chat")
        for role in ("BODY","IDENTITY","VERIFIER"):
            env[f"LLM_{role}_API_KEY"] = api_key
    with LOCK:
        if directory.name in WORKERS and WORKERS[directory.name].poll() is None:
            raise ValueError("这轮调查正在运行")
        with (directory/"ui.log").open("ab") as log:
            WORKERS[directory.name]=subprocess.Popen([sys.executable,"-m","citation_audit",*args],
                cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))


class Handler(BaseHTTPRequestHandler):
    def allowed(self):
        return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}

    def send(self,value,status=200,content_type="application/json; charset=utf-8",artifact=False,download=False):
        payload=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(payload)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; object-src 'none'"
                         if artifact else "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; object-src 'none'")
        if download:
            self.send_header("Content-Disposition","attachment")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if not self.allowed():
            return self.send({"error":"请使用本机地址"},403)
        path=unquote(urlsplit(self.path).path)
        if path=="/":
            return self.send(ASSETS.read_bytes(),content_type="text/html; charset=utf-8")
        if path=="/api/runs":
            result=[]
            for directory in RUNS.iterdir():
                if directory.is_dir() and (directory/"effective-config.json").is_file():
                    try:
                        result.append(describe(directory))
                    except (OSError,ValueError,sqlite3.Error):
                        continue
            return self.send({"runs":sorted(result,key=lambda x:x["time"],reverse=True),
                              "reports":[k for k,p in REPORTS.items() if p.is_file()]})
        if path.startswith("/api/runs/"):
            name=path.removeprefix("/api/runs/")
            if VALID.fullmatch(name):
                try:
                    return self.send(describe(RUNS/name))
                except (OSError,ValueError,sqlite3.Error):
                    return self.send({"error":"运行记录暂不可读"},404)
        parts=path.split("/")
        if len(parts)==3 and parts[1]=="output":
            match=next((p for p in REPORTS.values() if p.name==parts[2]),None)
            if match and match.is_file():
                return self.send(match.read_bytes(),content_type="text/html; charset=utf-8",artifact=True)
            if parts[2]=="sjtu-复核证据表.csv":
                csv=ROOT/"output"/parts[2]
                if csv.is_file():
                    return self.send(csv.read_bytes(),content_type="text/csv; charset=utf-8",download=True)
        if len(parts)>=4 and parts[1]=="runs" and VALID.fullmatch(parts[2]):
            leaf=parts[-1]
            regular= len(parts)==4 and (leaf in {"report.html","report-before-visual.html","evidence.json","coverage.json","events.json","catalog.json",
                      "actions.json","failures.json","model-usage.json"} or re.fullmatch(r"R-[a-f0-9]+(?:-evidence)?\.(?:html|json)",leaf))
            snapshot= len(parts)==5 and parts[3]=="snapshots" and re.fullmatch(r"[a-f0-9]{64}\.[a-z0-9]+",leaf)
            if regular or snapshot:
                file=ROOT.joinpath(*parts[1:]).resolve()
                if file.is_relative_to((RUNS/parts[2]).resolve()) and file.is_file():
                    kind=mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                    return self.send(file.read_bytes(),content_type=kind,artifact=True,download=bool(snapshot and kind!="application/pdf"))
        return self.send({"error":"找不到文件"},404)

    def do_POST(self):
        if not self.allowed() or self.headers.get("Origin")!=f"http://{self.headers.get('Host')}":
            return self.send({"error":"只接受本机界面的请求"},403)
        if self.headers.get_content_type()!="application/json":
            return self.send({"error":"输入格式无效"},415)
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=8192:
                raise ValueError("输入大小超限")
            data=json.loads(self.rfile.read(length))
            api_key=api_key_from(data)
            if self.path=="/api/runs":
                cfg=config_from(data)
                name="ui-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:8]
                directory=RUNS/name
                directory.mkdir()
                config=directory/"ui-input.json"
                config.write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding="utf-8")
                args=["run","--config",str(config),"--output",str(directory)]
                if data.get("catalog_only") is True:
                    args.append("--catalog-only")
                launch(directory,args,api_key)
            elif self.path=="/api/resume":
                name=data.get("id","")
                if not VALID.fullmatch(name) or not (RUNS/name/"state.sqlite3").is_file():
                    raise ValueError("找不到可续跑的记录")
                directory=RUNS/name
                launch(directory,["resume",str(directory)],api_key)
            else:
                return self.send({"error":"找不到操作"},404)
            return self.send({"id":name},202)
        except (ValueError,TypeError,OSError) as exc:
            return self.send({"error":str(exc)},400)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="启动本地学者引用界面")
    parser.add_argument("--port",type=int,default=8765)
    args=parser.parse_args()
    RUNS.mkdir(exist_ok=True)
    server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler)
    print(f"http://127.0.0.1:{server.server_port}",flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()
