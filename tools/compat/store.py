"""Single-host durable task transitions. Only the authenticated host supplies owner."""
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager, closing
from dataclasses import dataclass, field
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
    wait_ms: int = 0


@dataclass(frozen=True)
class RecoveryEntry:
    """One observed generation. Contains no tool arguments, answers or results."""
    task_id: str = field(repr=False)
    stage: str
    generation: int
    expires_ms: int


def stamp(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def bounded(data):
    raw = encode(data)
    require(len(raw) <= 65536)
    decode(raw)
    return raw


def install_queue(con):
    """Persist eligibility order without changing the v1 task row format."""
    con.execute("""CREATE TABLE IF NOT EXISTS prism_ready_v1(
        ticket INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, generation INTEGER NOT NULL)""")
    # Keep queue membership in the task transaction, including writes made by
    # older hosts. Re-entering queued after approval always receives a new place.
    con.execute("""CREATE TRIGGER IF NOT EXISTS prism_ready_create AFTER INSERT ON prism_tasks_v1
        WHEN NEW.stage='queued' BEGIN
        INSERT INTO prism_ready_v1(id,generation) VALUES(NEW.id,NEW.generation);
        END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS prism_ready_change AFTER UPDATE OF stage,generation ON prism_tasks_v1
        BEGIN
        DELETE FROM prism_ready_v1 WHERE id=OLD.id;
        INSERT INTO prism_ready_v1(id,generation) SELECT NEW.id,NEW.generation WHERE NEW.stage='queued';
        END""")
    con.execute("""CREATE TRIGGER IF NOT EXISTS prism_ready_expire AFTER DELETE ON prism_tasks_v1
        BEGIN DELETE FROM prism_ready_v1 WHERE id=OLD.id; END""")
    # Pre-ticket stores only record wall times. Preserve existing tickets on reopen.
    con.execute("""INSERT OR IGNORE INTO prism_ready_v1(id,generation)
        SELECT id,generation FROM prism_tasks_v1 WHERE stage='queued' ORDER BY updated,rowid""")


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
        with self.transaction(initial=True):
            pass  # Create the table and expire old rows before returning the store.

    @contextmanager
    def transaction(self, *, initial=False):
        with closing(sqlite3.connect(self.path, timeout=0.25, isolation_level=None)) as con:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA synchronous=FULL")
            con.execute("BEGIN IMMEDIATE")
            if initial:
                con.execute("""CREATE TABLE IF NOT EXISTS prism_tasks_v1(
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, created INTEGER NOT NULL,
                    expires INTEGER NOT NULL, updated INTEGER NOT NULL, generation INTEGER NOT NULL,
                    stage TEXT NOT NULL, operation BLOB, payload BLOB, approved INTEGER NOT NULL)""")
                install_queue(con)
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

    def recovery(self, owner):
        """Trusted host snapshot only. Never expose this as a wire method."""
        with self.transaction() as con:
            return tuple(RecoveryEntry(*row) for row in con.execute(
                """SELECT id,stage,generation,expires FROM prism_tasks_v1
                   WHERE owner=? AND expires>? ORDER BY created,id""", (owner, self.now())))

    def pending(self, owner):
        """Preserve the original queued/running view for existing schedulers."""
        return [(e.task_id, e.stage, e.generation) for e in self.recovery(owner)
                if e.stage in ("queued", "running")]

    def claim(self, owner, key, *, generation=None):
        if generation is not None:
            require(type(generation) is int and generation >= 0)
        with self.transaction() as con:
            row = self.row(con, owner, key)
            if row["stage"] != "queued" or (generation is not None and row["generation"] != generation):
                raise Conflict
            return self._claim(con, row)

    def claim_next(self, owner):
        """Select and claim the oldest live, eligible generation under one write lock."""
        with self.transaction() as con:
            row = con.execute("""SELECT t.* FROM prism_ready_v1 q
                JOIN prism_tasks_v1 t ON t.id=q.id AND t.generation=q.generation
                WHERE t.owner=? AND t.stage='queued' AND t.expires>?
                ORDER BY q.ticket LIMIT 1""", (owner, self.now())).fetchone()
            return self._claim(con, row) if row is not None else None

    def _claim(self, con, row):
        wait = max(0, self.now() - row["updated"])
        self.change(con, row, "running", approved=row["approved"])
        return Claim(row["owner"], row["id"], row["generation"] + 1,
                     decode(row["operation"]), bool(row["approved"]), wait)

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

    def confirm(self, claim, message, *, count=1):
        require(not claim.approved and isinstance(message, str) and 0 < len(message) <= 1024)
        require(type(count) is int and 1 <= count <= 8)
        fields = {"confirm": {"type": "boolean"}}
        if count > 1:
            fields["name"] = {"type": "string"}
        schema = {"type": "object", "properties": fields, "required": ["confirm"]}
        questions = {}
        for index in range(count):
            prompt = message if count == 1 else f"{message} ({index + 1}/{count})"
            questions[secrets.token_urlsafe(24)] = {
                "method": "elicitation/create",
                "params": {"mode": "form", "message": prompt, "requestedSchema": schema}}
        self._transition(claim, "input_required", questions)

    def update(self, owner, key, answers):
        require(isinstance(answers, dict) and 1 <= len(answers) <= 8)
        with self.transaction() as con:
            row = self.row(con, owner, key)
            if row["stage"] != "input_required":
                return
            pending = decode(row["payload"])
            known = pending.keys() & answers.keys()
            if not known:
                return
            # Validate the entire batch before committing. A replay of an
            # answered key cannot approve or veto another pending request.
            approved = True
            for field in known:
                schema = pending.pop(field)["params"]["requestedSchema"]
                answer = answers[field]
                require(isinstance(answer, dict))
                if answer.get("action") in ("decline", "cancel") and set(answer) == {"action"}:
                    approved = False
                    continue
                content = answer.get("content")
                require(answer.get("action") == "accept" and set(answer) == {"action", "content"}
                        and isinstance(content, dict) and content.keys() <= schema["properties"].keys()
                        and type(content.get("confirm")) is bool and isinstance(content.get("name", ""), str))
                approved &= content["confirm"]
            if not approved:
                self.change(con, row, "cancelled")
            elif pending:
                self.change(con, row, "input_required", pending)
            else:
                self.change(con, row, "queued", approved=True)

    def cancel(self, owner, key):
        with self.transaction() as con:
            row = self.row(con, owner, key)
            if row["stage"] not in ("completed", "cancelled", "failed"):
                self.change(con, row, "cancelled")

    def reconcile(self, owner, key, generation, *, result=None, error=None):
        """Only after independently establishing disposition. Never retry a running claim."""
        require(type(generation) is int and generation > 0 and (result is None) != (error is None))
        claim = Claim(owner, key, generation, {}, False)
        if error is not None:
            self.fail(claim, error)
        else:
            self.complete(claim, result)
