"""Persist immutable evidence and a digest-bound handoff inbox in SQLite."""

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time

from .evidence import check_id, digest, encode


def searchable_text(bundle):
    manifest = bundle["manifest"]
    metrics = json.dumps(bundle["metrics"], ensure_ascii=False, sort_keys=True)
    parts = [manifest["title"], manifest["hypothesis"], manifest["conditions"],
             manifest["cost_basis"], bundle["report"], metrics]
    return "\n".join(parts).casefold()


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise ValueError("The database must be a regular local file")
        self.path.touch(mode=0o600, exist_ok=True)
        self.path.chmod(0o600)
        with self.connection() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS evidence (
                    id TEXT PRIMARY KEY, topic TEXT NOT NULL, decision TEXT NOT NULL,
                    evidence_status TEXT NOT NULL, title TEXT NOT NULL,
                    searchable TEXT NOT NULL, body TEXT NOT NULL, digest TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS handoffs (
                    id TEXT PRIMARY KEY, body TEXT NOT NULL, digest TEXT NOT NULL,
                    created_at REAL NOT NULL, received_at REAL
                );
                CREATE TABLE IF NOT EXISTS handoff_audit (
                    sequence INTEGER PRIMARY KEY, id TEXT NOT NULL,
                    event TEXT NOT NULL, occurred_at REAL NOT NULL
                );
            """)
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                    db.executemany("UPDATE evidence SET searchable=? WHERE id=?", (
                        (searchable_text(json.loads(row["body"])), row["id"])
                        for row in db.execute("SELECT id, body FROM evidence")
                    ))
                    db.execute("PRAGMA user_version = 1")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def publish(self, bundle):
        manifest = bundle["manifest"]
        check_id(manifest["experiment_id"])
        body = encode(bundle)
        checksum = digest(body.encode())
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT digest FROM evidence WHERE id=?", (manifest["experiment_id"],)).fetchone()
            if row and row["digest"] != checksum:
                raise ValueError("Experiment ID already names a different bundle")
            if row is None:
                db.execute("INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?)", (
                    manifest["experiment_id"], manifest["topic"], manifest["decision"],
                    bundle["evidence_status"], manifest["title"], searchable_text(bundle), body, checksum,
                ))
        return {"experiment_id": manifest["experiment_id"], "digest": checksum,
                "evidence_status": bundle["evidence_status"]}

    def read(self, experiment_id):
        check_id(experiment_id, existing=True)
        with self.connection() as db:
            row = db.execute("SELECT body,digest FROM evidence WHERE id=?", (experiment_id,)).fetchone()
        if not row:
            raise ValueError("Experiment not found")
        if digest(row["body"].encode()) != row["digest"]:
            raise ValueError("Stored evidence failed integrity verification")
        return {**json.loads(row["body"]), "digest": row["digest"]}

    def search(self, query="", topic=None, decision=None, evidence_status=None, limit=10, after=""):
        terms = query.casefold().split()
        filters = ["id > ?"]
        parameters = [after]
        for field, value in (("topic", topic), ("decision", decision), ("evidence_status", evidence_status)):
            if value is not None:
                filters.append(f"{field} = ?")
                parameters.append(value)
        for term in terms:
            filters.append("(instr(searchable, ?) > 0 OR instr(id, ?) > 0)")
            parameters.extend((term, term))
        with self.connection() as db:
            rows = db.execute(
                f"""SELECT id AS experiment_id, title, topic, decision, evidence_status, digest FROM evidence
                    WHERE {' AND '.join(filters)} ORDER BY id LIMIT ?""",
                (*parameters, limit + 1),
            ).fetchall()
        result = [dict(row) for row in rows[:limit]]
        return {"items": result, "next_after": result[-1]["experiment_id"] if len(rows) > limit else None}

    def research_map(self):
        with self.connection() as db:
            rows = db.execute("""
                SELECT topic, evidence_status, decision, COUNT(*) AS count
                FROM evidence GROUP BY topic, evidence_status, decision ORDER BY topic, evidence_status, decision
            """).fetchall()
        return {"topics": [dict(row) for row in rows],
                "reading_order": ["search_experiments", "read_experiment"]}

    @staticmethod
    def _receipt(row):
        return {"request_id": row["id"], "digest": row["digest"],
                "status": "RECEIVED" if row["received_at"] is not None else "QUEUED",
                "created_at": row["created_at"], "received_at": row["received_at"]}

    def submit(self, request_id, message, references):
        check_id(request_id)
        if not isinstance(message, str) or not 1 <= len(message) <= 4000 or not message.strip():
            raise ValueError("Expected a nonempty suggestion of at most 4,000 characters")
        ids = [item["experiment_id"] for item in references]
        if not 1 <= len(ids) <= 8 or len(set(ids)) != len(ids):
            raise ValueError("Include one to eight distinct evidence references")
        body = encode({"message": message, "evidence": sorted(references, key=lambda item: item["experiment_id"])})
        checksum = digest(body.encode())
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM handoffs WHERE id=?", (request_id,)).fetchone()
            if row:
                if row["digest"] != checksum:
                    raise ValueError("Request ID already names a different handoff")
                return self._receipt(row)
            for reference in references:
                row = db.execute("SELECT digest FROM evidence WHERE id=?", (reference["experiment_id"],)).fetchone()
                if not row or row["digest"] != reference["digest"]:
                    raise ValueError("Evidence reference does not match a catalog digest")
            if db.execute("SELECT COUNT(*) FROM handoffs WHERE received_at IS NULL").fetchone()[0] >= 64:
                raise ValueError("Inbox is full")
            now = time.time()
            db.execute("INSERT INTO handoffs VALUES (?,?,?,?,NULL)", (request_id, body, checksum, now))
            db.execute("INSERT INTO handoff_audit(id,event,occurred_at) VALUES (?,?,?)", (request_id, "QUEUED", now))
            row = db.execute("SELECT * FROM handoffs WHERE id=?", (request_id,)).fetchone()
            return self._receipt(row)

    def receipt(self, request_id):
        check_id(request_id)
        with self.connection() as db:
            row = db.execute("SELECT * FROM handoffs WHERE id=?", (request_id,)).fetchone()
        if row is None:
            raise ValueError("Handoff not found")
        return self._receipt(row)

    def inbox(self, limit=10):
        return self.inbox_page(limit)["items"]

    def inbox_page(self, limit=10, after=None):
        with self.connection() as db:
            after_time = None
            if after is not None:
                anchor = db.execute("SELECT created_at FROM handoffs WHERE id=?", (after,)).fetchone()
                if anchor is None:
                    raise ValueError("Unknown inbox cursor")
                after_time = anchor["created_at"]
            rows = db.execute("""
                SELECT * FROM handoffs WHERE received_at IS NULL
                    AND (? IS NULL OR (created_at, id) > (?, ?))
                ORDER BY created_at, id LIMIT ?
                """, (after, after_time, after, limit + 1)).fetchall()
        items = [{**self._receipt(row), **json.loads(row["body"])} for row in rows[:limit]]
        return {"items": items, "next_after": items[-1]["request_id"] if items and len(rows) > limit else None}

    def acknowledge(self, request_id, checksum):
        check_id(request_id)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM handoffs WHERE id=?", (request_id,)).fetchone()
            if row is None or row["digest"] != checksum or digest(row["body"].encode()) != checksum:
                raise ValueError("The handoff ID and digest do not match")
            if row["received_at"] is None:
                now = time.time()
                db.execute("UPDATE handoffs SET received_at=? WHERE id=?", (now, request_id))
                db.execute("INSERT INTO handoff_audit(id,event,occurred_at) VALUES (?,?,?)",
                           (request_id, "RECEIVED", now))
            row = db.execute("SELECT * FROM handoffs WHERE id=?", (request_id,)).fetchone()
            return self._receipt(row)
