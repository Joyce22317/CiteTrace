"""Shared quota ledger across roles, investigations and local processes."""
import hashlib
import os
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit

from .net import Unavailable


class Quota:
    def __init__(self, model):
        self.model = model
        self.scope = hashlib.sha256((urlsplit(model.base_url).netloc.lower() + "\0" + model.key).encode()).hexdigest()
        folder = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "CitationAudit"
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "model-quota.sqlite3"

    def reserve(self, tokens):
        m = self.model
        if not (m.rpm or m.tpm or m.weekly_tokens):
            return None
        if (m.tpm and tokens > m.tpm) or (m.weekly_tokens and tokens > m.weekly_tokens):
            raise Unavailable("模型单次请求预计超出 Token 配额")
        while True:
            current = time.time()
            with sqlite3.connect(self.path, timeout=25, isolation_level=None) as db:
                db.execute("CREATE TABLE IF NOT EXISTS request(id INTEGER PRIMARY KEY, scope TEXT, sent REAL, tokens INTEGER)")
                db.execute("CREATE INDEX IF NOT EXISTS request_scope ON request(scope,sent)")
                db.execute("CREATE TABLE IF NOT EXISTS pause(scope TEXT PRIMARY KEY, until REAL)")
                db.execute("BEGIN IMMEDIATE")
                db.execute("DELETE FROM request WHERE sent < ?", (current-604800,))
                recent = list(db.execute("SELECT sent,tokens FROM request WHERE scope=? AND sent>? ORDER BY sent",
                                         (self.scope,current-60)))
                weekly = db.execute("SELECT coalesce(sum(tokens),0) FROM request WHERE scope=?", (self.scope,)).fetchone()[0]
                if m.weekly_tokens and weekly+tokens > m.weekly_tokens:
                    raise Unavailable("模型滚动七日 Token 配额不足")
                paused = db.execute("SELECT until FROM pause WHERE scope=?", (self.scope,)).fetchone()
                wait = max(0, (paused[0]-current) if paused else 0)
                if m.rpm and recent:
                    # Pace bursts across processes, as well as respecting the rolling window.
                    wait = max(wait, recent[-1][0] + 60/m.rpm - current)
                    if len(recent) >= m.rpm:
                        wait = max(wait, recent[0][0]+60-current)
                if m.tpm and sum(t for _,t in recent)+tokens > m.tpm:
                    wait = max(wait, recent[0][0]+60-current)
                if not wait:
                    row = db.execute("INSERT INTO request(scope,sent,tokens) VALUES(?,?,?)", (self.scope,current,tokens))
                    db.commit()
                    return row.lastrowid
                db.rollback()
            time.sleep(min(10,wait+0.08))

    def settle(self, reservation, usage=None, delay=0):
        if reservation is None:
            return
        with sqlite3.connect(self.path, timeout=25) as db:
            if type(usage) is int and usage >= 0:
                db.execute("UPDATE request SET tokens=? WHERE id=? AND scope=?", (usage,reservation,self.scope))
            if delay:
                db.execute("INSERT INTO pause VALUES (?,?) ON CONFLICT(scope) DO UPDATE SET until=max(until,excluded.until)",
                           (self.scope,time.time()+delay))
