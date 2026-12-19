from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def json_text(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def stable_id(prefix, value):
    return prefix + "-" + hashlib.sha256(json_text(value).encode()).hexdigest()[:20]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic_write(path, data):
    tmp = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


class State:
    tables = ("task", "evidence", "claim", "verdict", "catalog", "revision")

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "snapshots").mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.root / "state.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        for table in self.tables:
            self.db.execute(f"CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS event(seq INTEGER PRIMARY KEY, time TEXT, task TEXT, kind TEXT, data TEXT);
        CREATE TABLE IF NOT EXISTS action(id INTEGER PRIMARY KEY, time TEXT, task TEXT, kind TEXT,
          signature TEXT, status TEXT, data TEXT, result TEXT);
        CREATE INDEX IF NOT EXISTS action_lookup ON action(kind, signature, status);
        """)

    @contextmanager
    def tx(self):
        with self.lock, self.db:
            yield

    def put(self, table, id_, value):
        assert table in self.tables
        with self.tx():
            self.db.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?)", (id_, json_text(value)))

    def get(self, table, id_, default=None):
        with self.lock:
            row = self.db.execute(f"SELECT data FROM {table} WHERE id=?", (id_,)).fetchone()
        return json.loads(row[0]) if row else default

    def all(self, table):
        with self.lock:
            rows = list(self.db.execute(f"SELECT id,data FROM {table} ORDER BY rowid"))
        return {row["id"]: json.loads(row["data"]) for row in rows}

    def event(self, task, kind, **data):
        with self.tx():
            self.db.execute("INSERT INTO event(time,task,kind,data) VALUES(?,?,?,?)",
                            (now(), task, kind, json_text(data)))

    def begin(self, task, kind, signature, data, budgets=None):
        with self.tx():
            if budgets:
                kinds, limit = budgets
                slots = ",".join("?" for _ in kinds)
                count = self.db.execute(f"SELECT count(*) FROM action WHERE kind IN ({slots})",
                                        kinds).fetchone()[0]
                if count >= limit:
                    return None
            cur = self.db.execute(
                "INSERT INTO action(time,task,kind,signature,status,data) VALUES(?,?,?,?,?,?)",
                (now(), task, kind, signature, "pending", json_text(data)))
            return cur.lastrowid

    def end(self, action, status, result):
        with self.tx():
            self.db.execute("UPDATE action SET status=?,result=? WHERE id=?",
                            (status, json_text(result), action))

    def model_tokens_spent(self):
        with self.lock:
            return self.db.execute("""
                SELECT COALESCE(SUM(CASE
                    WHEN json_type(result, '$.usage.total_tokens') = 'integer'
                         AND json_extract(result, '$.usage.total_tokens') >= 0
                    THEN json_extract(result, '$.usage.total_tokens')
                    ELSE COALESCE(json_extract(result, '$.estimated_tokens'),
                                  json_extract(data, '$.estimated_tokens'), 0)
                END), 0) FROM action WHERE kind IN ('agent_model', 'verifier_model')
            """).fetchone()[0]

    def records(self, table):
        assert table in {"event", "action"}
        with self.lock:
            rows = [dict(r) for r in self.db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
        for row in rows:
            for field in ("data", "result"):
                if row.get(field):
                    row[field] = json.loads(row[field])
        return rows

    def cached(self, kind, sig):
        with self.lock:
            rows = list(self.db.execute(
                "SELECT result FROM action WHERE kind=? AND signature=? AND status='ok' ORDER BY id DESC",
                (kind, sig)))
        return json.loads(rows[0][0]) if rows else None

    def recover(self):
        with self.tx():
            pending = list(self.db.execute("SELECT id,task FROM action WHERE status='pending'"))
            self.db.execute("UPDATE action SET status='interrupted' WHERE status='pending'")
        for action in pending:
            self.event(action["task"], "interrupted", action_id=action["id"],
                       reason="调用中断，远端结果未知，已计入原预算")

    def save(self, payload, extension):
        digest = hashlib.sha256(payload).hexdigest()
        key = f"snapshots/{digest}.{extension}"
        path = self.root / key
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            atomic_write(path, payload)
        return key

    def read(self, key):
        path = self.root / key
        if path.parent != self.root / "snapshots":
            raise ValueError("invalid snapshot path")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != path.name.split(".")[0]:
            raise ValueError("snapshot checksum mismatch")
        return raw

    def emit(self, name, value):
        atomic_write(self.root / name, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())
