"""Single-host durable task transitions. Only the authenticated host supplies owner."""
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager, closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from tools.remote.wire import decode, encode, require


class Missing(ValueError):
    """Use one public outcome for unknown, expired and foreign handles."""


class Conflict(ValueError):
    """The operation lost ownership of the current task generation."""


@dataclass(frozen=True)
class Claim:
    owner: str
    task_id: str
    generation: int
    operation: dict
    approved: bool


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def bounded(data):
    raw = encode(data)
    require(len(raw) <= 65536)
    decode(raw)
    return raw


class Store:
    def __init__(self, path, *, now=lambda: time.time_ns() // 1_000_000, capacity=128):
        self.path, self.now = Path(path).absolute(), now
        require(1 <= capacity <= 1024 and self.path.resolve() == self.path)
        self.capacity = capacity
        try:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        stat = self.path.stat()
        require(self.path.is_file() and stat.st_nlink == 1 and not stat.st_mode & 0o077)
        with self.transaction(initial=True) as con:
            con.execute("""CREATE TABLE IF NOT EXISTS prism_tasks_v1(
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, created INTEGER NOT NULL,
                expires INTEGER NOT NULL, updated INTEGER NOT NULL, generation INTEGER NOT NULL,
                stage TEXT NOT NULL, operation BLOB, payload BLOB, approved INTEGER NOT NULL)""")

    @contextmanager
    def transaction(self, *, initial=False):
        with closing(sqlite3.connect(self.path, timeout=0.25, isolation_level=None)) as con:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA synchronous=FULL")
            con.execute("BEGIN IMMEDIATE")
            if not initial:
                con.execute("DELETE FROM prism_tasks_v1 WHERE expires<=?", (self.now(),))
            try:
                yield con
            except Missing:
                con.commit()  # Retain expiry cleanup even on an unavailable read.
                raise
            con.commit()

    def row(self, con, owner, key):
        row = con.execute("SELECT * FROM prism_tasks_v1 WHERE id=? AND owner=? AND expires>?",
                          (key, owner, self.now())).fetchone()
        if row is None:
            raise Missing
        return row

    def change(self, con, row, stage, payload=None, approved=False):
        now = self.now()
        terminal = stage in ("completed", "failed", "cancelled")
        if row["stage"] in ("completed", "failed", "cancelled"):
            raise Conflict
        update = con.execute("""UPDATE prism_tasks_v1 SET stage=?, updated=?, generation=generation+1,
            operation=?, payload=?, approved=? WHERE id=? AND owner=? AND generation=? AND expires>?""",
            (stage, max(now, row["updated"]), None if terminal else row["operation"],
             bounded(payload) if payload is not None else None, approved, row["id"], row["owner"],
             row["generation"], now))
        if not update.rowcount:
            raise Conflict

    @staticmethod
    def describe(row):
        stage = row["stage"]
        status = "working" if stage in ("queued", "running") else stage
        doc = dict(taskId=row["id"], createdAt=stamp(row["created"]), lastUpdatedAt=stamp(row["updated"]),
                   ttlMs=row["expires"] - row["created"], pollIntervalMs=500, status=status)
        if row["payload"] is not None:
            field = {"input_required": "inputRequests", "completed": "result", "failed": "error"}[stage]
            doc[field] = decode(row["payload"])
        return doc

    def create(self, owner, operation, ttl_ms, *, until=None):
        require(isinstance(owner, str) and 0 < len(owner) <= 512 and type(ttl_ms) is int and 1 <= ttl_ms <= 86400000)
        data = bounded(operation)
        with self.transaction() as con:
            if con.execute("SELECT count(*) FROM prism_tasks_v1").fetchone()[0] >= self.capacity:
                raise OverflowError
            key, now = secrets.token_urlsafe(32), self.now()
            expires = min(now + ttl_ms, until) if until is not None else now + ttl_ms
            require(expires > now)
            con.execute("INSERT INTO prism_tasks_v1 VALUES (?,?,?,?,?,0,'queued',?,NULL,0)",
                        (key, owner, now, expires, now, data))
            return self.describe(self.row(con, owner, key))

    def get(self, owner, key):
        with self.transaction() as con:
            return self.describe(self.row(con, owner, key))

    def pending(self, owner):
        """For trusted recovery only. No public tasks/list method."""
        with self.transaction() as con:
            return [(row["id"], row["stage"], row["generation"]) for row in con.execute(
                "SELECT id,stage,generation FROM prism_tasks_v1 WHERE owner=? AND stage IN ('queued','running')",
                (owner,))]

    def claim(self, owner, key):
        with self.transaction() as con:
            row = self.row(con, owner, key)
            if row["stage"] != "queued":
                raise Conflict
            self.change(con, row, "running", approved=row["approved"])
            return Claim(owner, key, row["generation"] + 1, decode(row["operation"]), bool(row["approved"]))

    def active(self, claim):
        try:
            with self.transaction() as con:
                row = self.row(con, claim.owner, claim.task_id)
                return row["stage"] == "running" and row["generation"] == claim.generation
        except Missing:
            return False

    def _transition(self, claim, stage, data):
        with self.transaction() as con:
            row = self.row(con, claim.owner, claim.task_id)
            if row["stage"] != "running" or row["generation"] != claim.generation:
                raise Conflict
            self.change(con, row, stage, data)

    def complete(self, claim, result):
        require(isinstance(result, dict) and result.get("resultType") == "complete"
                and isinstance(result.get("content"), list) and type(result.get("isError", False)) is bool)
        self._transition(claim, "completed", result)

    def fail(self, claim, error):
        require(isinstance(error, dict) and type(error.get("code")) is int and isinstance(error.get("message"), str))
        self._transition(claim, "failed", error)

    def confirm(self, claim, message):
        require(not claim.approved and isinstance(message, str) and 0 < len(message) <= 1024)
        schema = {"type": "object", "properties": {"confirm": {"type": "boolean"}}, "required": ["confirm"]}
        question = {"method": "elicitation/create", "params": {"mode": "form", "message": message,
                                                              "requestedSchema": schema}}
        self._transition(claim, "input_required", {secrets.token_urlsafe(24): question})

    def update(self, owner, key, answers):
        require(isinstance(answers, dict) and 1 <= len(answers) <= 8)
        with self.transaction() as con:
            row = self.row(con, owner, key)
            if row["stage"] != "input_required":
                return
            field, = decode(row["payload"])
            if field not in answers:
                return
            answer = answers[field]
            require(isinstance(answer, dict))
            if answer.get("action") in ("decline", "cancel") and set(answer) == {"action"}:
                self.change(con, row, "cancelled")
                return
            content = answer.get("content")
            require(answer.get("action") == "accept" and set(answer) == {"action", "content"}
                    and isinstance(content, dict) and set(content) == {"confirm"}
                    and type(content["confirm"]) is bool)
            self.change(con, row, "queued" if content["confirm"] else "cancelled", approved=content["confirm"])

    def cancel(self, owner, key):
        with self.transaction() as con:
            row = self.row(con, owner, key)
            if row["stage"] not in ("completed", "cancelled", "failed"):
                self.change(con, row, "cancelled")

    def reconcile(self, owner, key, generation, *, result=None, error=None):
        """Only after independently establishing disposition. Never retry a running claim."""
        require((result is None) != (error is None))
        claim = Claim(owner, key, generation, {}, False)
        if error is not None:
            self.fail(claim, error)
        else:
            self.complete(claim, result)
